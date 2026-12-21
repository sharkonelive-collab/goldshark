"""
GoldShark Agent — เครื่องรัน EA ให้สมาชิก (รันบน Windows VPS ของร้าน)

ทำงานวนทุก 1 นาที:
  1. ถามเว็บ GoldShark ว่ามีพอร์ตไหนต้องรัน / ต้องปิด (agent_jobs)
  2. พอร์ตที่ต้องรัน → สร้าง MT5 แยกโฟลเดอร์ (คัดลอกจากต้นแบบของโบรกนั้น) ล็อกอิน + ใส่ EA + ใส่โค้ดให้เอง
  3. พอร์ตที่ต้องปิด → ปิด MT5 (หลังบ้านสั่งปิดเฉพาะตอนไม่มีไม้ค้างแล้ว)
  4. ตรวจ MT5 ที่หลุด / ล็อกอินไม่ผ่าน แล้วรายงานสถานะกลับ (agent_report)

รหัสผ่านสมาชิกถูกเข้ารหัสในเบราว์เซอร์ด้วยกุญแจสาธารณะของเครื่องนี้
กุญแจส่วนตัวอยู่ที่ keys/private.pem บนเครื่องนี้เท่านั้น — ห้ามคัดลอกออกไปที่อื่น
"""
import base64
import glob
import hashlib
import json
import logging
import logging.handlers
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import psutil
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

VERSION = "1.16"
HERE = os.path.dirname(os.path.abspath(__file__))
IS_WIN = os.name == "nt"

DEFAULTS = {
    "api_url": "https://goldshark.vercel.app/api",
    "site_url": "https://goldshark.vercel.app",
    "agent_key": "",
    "agent_name": socket.gethostname(),
    "templates_dir": "templates",       # templates/<รหัสโบรก>/terminal64.exe (MT5 แบบ portable ต่อโบรก)
    "instances_dir": "instances",       # instances/<โค้ด>/ (MT5 ของแต่ละพอร์ต)
    "terminal_exe": "terminal64.exe",
    "loop_seconds": 60,
    "max_instances": 30,
    "start_grace_seconds": 120,         # เวลาที่ให้ MT5 ล็อกอินให้เสร็จ
    "restart_backoff_seconds": 60,
    "max_restarts_per_hour": 5,
    "ea_refresh_minutes": 30,           # (เลิกใช้ตั้งแต่ 1.11 — ใช้ ea_check_minutes แทน)
    "ea_check_minutes": 2,              # 1.11: เช็กไฟล์ EA บนเว็บทุก 2 นาที → ลงเวอร์ชันใหม่แล้วติดตั้งครบทุกพอร์ตภายใน ~5 นาที
    "ea_update_batch": 2,               # 1.11: อัปเดต EA รอบละกี่พอร์ต
    "ea_update_gap_sec": 30,            # 1.11: เว้นระหว่างปิดเปิด MT5 แต่ละพอร์ตตอนอัปเดต EA (กัน VPS กระตุก)
    # 1.6: ทางสำรองดาวน์โหลด EA (เว็บ Vercel บางครั้งบล็อกโปรแกรมบน VPS ด้วย 403) — ไฟล์เดียวกันจาก GitHub
    "ea_mirror_url": "https://raw.githubusercontent.com/sharkonelive-collab/goldshark/main",
    "ea_silent_minutes": 10,
    "start_minimized": True,            # 1.4: เปิด MT5 แบบย่อหน้าต่าง (ไม่วาดกราฟ) → VPS ไม่หน่วงเมื่อรันหลายพอร์ต
    "max_bars": 5000,
    "ea_auto_update": True,             # 1.10: มีไฟล์ EA เวอร์ชันใหม่ → ปิดเปิด MT5 ให้เองทีละพอร์ต                   # 1.4: จำนวนแท่งสูงสุดต่อกราฟ (ค่าเดิมของ MT5 สูงมาก กิน RAM)            # 1.3: MT5 เปิดอยู่แต่ EA เงียบเกินนี้ → ปิดแล้วเปิด MT5 ใหม่ให้เอง (0 = ปิดระบบนี้)
}


# ----------------------------------------------------------------------------- ค่าตั้ง / log
def load_config(path=None):
    path = path or os.path.join(HERE, "config.json")
    with open(path, encoding="utf-8") as f:
        cfg = dict(DEFAULTS, **json.load(f))
    if not cfg["agent_key"]:
        raise SystemExit("ใส่ agent_key ใน config.json ก่อน (คัดลอกจากหน้าแอดมิน → ตั้งค่าร้าน → รหัสเครื่องรัน)")
    for k in ("templates_dir", "instances_dir"):
        if not os.path.isabs(cfg[k]):
            cfg[k] = os.path.join(HERE, cfg[k])
    cfg["base"] = HERE if "base" not in cfg else cfg["base"]
    return cfg


def setup_log(base):
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    h = logging.handlers.RotatingFileHandler(os.path.join(base, "logs", "agent.log"), maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[h, logging.StreamHandler(sys.stdout)],
                        format="%(asctime)s %(levelname)s %(message)s")


log = logging.getLogger("agent")


# ----------------------------------------------------------------------------- กุญแจเข้ารหัส
def load_or_create_keys(base):
    kdir = os.path.join(base, "keys")
    os.makedirs(kdir, exist_ok=True)
    priv_path = os.path.join(kdir, "private.pem")
    created = False
    if not os.path.exists(priv_path):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with open(priv_path, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        created = True
    with open(priv_path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return key, pub, created


def decrypt_pass(key, enc_b64):
    ct = base64.b64decode(enc_b64)
    return key.decrypt(ct, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)).decode("utf-8")


# ----------------------------------------------------------------------------- คุยกับเว็บ
class Api:
    def __init__(self, cfg):
        self.url, self.key = cfg["api_url"], cfg["agent_key"]
        self.s = requests.Session()

    def call(self, action, **data):
        body = dict(data, action=action, agentKey=self.key)
        r = self.s.post(self.url, data=json.dumps(body), headers={"Content-Type": "text/plain;charset=utf-8"}, timeout=40)
        try:
            j = r.json()
        except ValueError:
            raise RuntimeError("API ตอบผิดรูปแบบ (HTTP %s)" % r.status_code)
        if not j.get("ok"):
            raise RuntimeError(j.get("error") or "API error")
        return j


# ----------------------------------------------------------------------------- ไฟล์ EA (ดาวน์โหลดจากเว็บ)
class EaStore:
    def __init__(self, cfg):
        self.site = cfg["site_url"].rstrip("/")
        self.mirror = str(cfg.get("ea_mirror_url") or "").rstrip("/")
        self.dir = os.path.join(cfg["base"], "ea_cache")
        self.refresh = max(1, float(cfg.get("ea_check_minutes", 2))) * 60
        self.checked = {}
        os.makedirs(self.dir, exist_ok=True)

    def path(self, name):
        p = os.path.join(self.dir, name + ".ex5")
        if time.time() - self.checked.get(name, 0) > self.refresh or not os.path.exists(p):
            self.checked[name] = time.time()
            errs = []
            for src in [x for x in (self.site, self.mirror) if x]:      # เว็บก่อน ไม่ได้ → GitHub
                try:
                    r = requests.get("%s/%s.ex5" % (src, name), timeout=60)
                    if r.status_code == 200 and len(r.content) > 1000:
                        if not os.path.exists(p) or sha(p) != hashlib.sha256(r.content).hexdigest():
                            with open(p + ".tmp", "wb") as f:
                                f.write(r.content)
                            os.replace(p + ".tmp", p)
                            log.info("อัปเดตไฟล์ EA %s (%s)", name, "เว็บ" if src == self.site else "GitHub")
                        errs = []
                        break
                    errs.append("HTTP %s" % r.status_code)
                except Exception as e:
                    errs.append(str(e)[:80])
            if errs:
                log.warning("ดาวน์โหลด %s.ex5 ไม่ได้ (%s) ใช้ไฟล์เดิมในเครื่องไปก่อน", name, " / ".join(errs))
        return p if os.path.exists(p) else None


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_utf16(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-16", newline="\r\n") as f:   # มี BOM — MT5 อ่านได้
        f.write(text)


# ----------------------------------------------------------------------------- จัดการ MT5 ต่อพอร์ต
SAFE_CODE = re.compile(r"^[A-Z0-9-]{4,30}$")


class Manager:
    def __init__(self, cfg, api, key, ea):
        self.cfg, self.api, self.key, self.ea = cfg, api, key, ea
        self.last_upd = 0           # 1.10: เวลาที่ปิดเปิด MT5 เพื่ออัปเดต EA ล่าสุด (ทำทีละพอร์ต)
        self.state_path = os.path.join(cfg["base"], "state.json")
        try:
            with open(self.state_path, encoding="utf-8") as f:
                self.st = json.load(f)
            for _s in self.st.values():                    # 1.8: ล้าง "ล็อกอินไม่ผ่าน" ที่เกิดจาก MQL5.community (1.7 เข้าใจผิด)
                if isinstance(_s, dict) and "mql5" in str(_s.get("failNote", "")).lower():
                    _s.pop("failVer", None); _s.pop("failNote", None)
        except Exception:
            self.st = {}

    def save(self):
        with open(self.state_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.st, f, ensure_ascii=False, indent=1)
        os.replace(self.state_path + ".tmp", self.state_path)

    # ---- ตำแหน่งไฟล์
    def inst_dir(self, code):
        return os.path.join(self.cfg["instances_dir"], code)

    def exe(self, code):
        return os.path.join(self.inst_dir(code), self.cfg["terminal_exe"])

    def ini(self, code):
        return os.path.join(self.inst_dir(code), "gs_start.ini")

    # ---- โปรเซส
    def procs(self, code):
        target = os.path.normcase(os.path.abspath(self.exe(code)))
        out = []
        for p in psutil.process_iter(["pid", "exe", "cmdline"]):
            try:
                exe = p.info.get("exe") or ""
                cmd = p.info.get("cmdline") or []
                cands = [exe] + list(cmd[:2])
                if any(c and os.path.normcase(os.path.abspath(c)) == target for c in cands):
                    out.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
                continue
        return out

    def running(self, code):
        return bool(self.procs(code))

    def kill(self, code):
        ps = self.procs(code)
        for p in ps:
            try:
                p.terminate()
            except psutil.NoSuchProcess:
                pass
        gone, alive = psutil.wait_procs(ps, timeout=20)
        for p in alive:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        self.scrub_ini(code)

    # ---- เตรียมโฟลเดอร์ MT5 ของพอร์ต
    def prepare(self, job, password):
        code = job["code"]
        tpl = os.path.join(self.cfg["templates_dir"], job["broker"])
        inst = self.inst_dir(code)
        if not os.path.exists(os.path.join(inst, self.cfg["terminal_exe"])):
            if not os.path.exists(os.path.join(tpl, self.cfg["terminal_exe"])):
                raise RuntimeError("ยังไม่มีต้นแบบ MT5 ของโบรก '%s' บนเครื่องรัน" % job["broker"])
            log.info("[%s] สร้าง MT5 จากต้นแบบ %s", code, job["broker"])
            # ไม่คัดลอก log ของต้นแบบ (มีบรรทัดล็อกอินเก่าค้าง ทำให้เข้าใจผิดว่าล็อกอินไม่ผ่าน)
            shutil.copytree(tpl, inst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("logs", "Logs", "*.log"))
        ea_src = self.ea.path(job["ea"])
        if not ea_src:
            raise RuntimeError("ไม่มีไฟล์ %s.ex5 (ดาวน์โหลดจากเว็บไม่ได้)" % job["ea"])
        ea_dst = os.path.join(inst, "MQL5", "Experts", job["ea"] + ".ex5")
        os.makedirs(os.path.dirname(ea_dst), exist_ok=True)
        if not os.path.exists(ea_dst) or sha(ea_dst) != sha(ea_src):
            shutil.copyfile(ea_src, ea_dst)
        # 1.5: ล้างกราฟที่ MT5 จำไว้จากรอบก่อน — ไม่งั้นทุกครั้งที่เปิดใหม่จะได้กราฟ EA เพิ่มอีก 1 หน้าต่าง (EA ซ้อนในบัญชีเดียวกัน)
        #      เหลือแค่กราฟเดียวจาก [StartUp] ด้านล่าง
        for chr_file in glob.glob(os.path.join(inst, "MQL5", "Profiles", "Charts", "*", "*.chr")) + \
                        glob.glob(os.path.join(inst, "Profiles", "Charts", "*", "*.chr")):
            try:
                os.remove(chr_file)
            except OSError:
                pass
        write_utf16(os.path.join(inst, "MQL5", "Presets", "gs_%s.set" % code), "InpLicenseCode=%s\r\n" % code)
        write_utf16(self.ini(code), "\r\n".join([
            "[Common]",
            "Login=%s" % job["login"],
            "Password=%s" % password,
            "Server=%s" % job["server"],
            "KeepPrivate=1",
            "NewsEnable=0",
            "CertInstall=0",
            "[Experts]",
            "AllowLiveTrading=1",
            "AllowDllImport=0",
            "Enabled=1",
            "Account=0",
            "Profile=0",
            "[Charts]",
            "MaxBars=%d" % int(self.cfg.get("max_bars") or 5000),
            # 1.2: ไม่ส่งค่า WebRequest ในไฟล์เริ่มต้นแล้ว — เดิมทับรายการ URL ที่ตั้งไว้ใน MT5 ทุกครั้งที่เปิดใหม่ (ขึ้น -1/4014)
            #      ใช้รายการ URL จากต้นแบบ (templates/<โบรก>) แทน
            "[StartUp]",
            "Expert=%s" % job["ea"],
            "ExpertParameters=gs_%s.set" % code,
            "Symbol=%s" % job["symbol"],
            "Period=M1",
            ""]))

    def scrub_ini(self, code):
        """ลบรหัสผ่านออกจากไฟล์เริ่มต้น (MT5 จำการล็อกอินไว้เองแล้ว)"""
        p = self.ini(code)
        if not os.path.exists(p):
            return
        try:
            with open(p, encoding="utf-16") as f:
                txt = f.read()
            if "Password=" in txt:
                write_utf16(p, re.sub(r"(?m)^Password=.*$", "Password=", txt))
        except Exception as e:
            log.warning("[%s] ล้างรหัสผ่านในไฟล์เริ่มต้นไม่ได้: %s", code, e)

    def launch(self, code):
        args = [self.exe(code), "/portable", "/config:" + self.ini(code)]
        kw = {"cwd": self.inst_dir(code), "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if IS_WIN:
            kw["creationflags"] = 0x00000008 | 0x00000200     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            if self.cfg.get("start_minimized", True):
                si = subprocess.STARTUPINFO()
                si.dwFlags |= 0x00000001                         # STARTF_USESHOWWINDOW
                si.wShowWindow = 7                               # SW_SHOWMINNOACTIVE: ย่อไว้ที่ taskbar ไม่แย่งโฟกัส (EA ยังทำงานปกติ)
                kw["startupinfo"] = si
        else:
            kw["start_new_session"] = True
        subprocess.Popen(args, **kw)

    # ---- ตรวจล็อกอินไม่ผ่านจาก log ของ MT5 (อ่านเฉพาะส่วนที่เขียนหลังเปิดรอบนี้)
    def log_marks(self, code):
        out = {}
        for path in glob.glob(os.path.join(self.inst_dir(code), "logs", "*.log")):
            try:
                out[os.path.basename(path)] = os.path.getsize(path)
            except OSError:
                pass
        return out

    def login_failed(self, code, since, marks=None):
        marks = marks or {}
        logs = sorted(glob.glob(os.path.join(self.inst_dir(code), "logs", "*.log")), key=os.path.getmtime)
        for path in logs[-2:]:
            if os.path.getmtime(path) < since - 5:
                continue
            try:
                with open(path, "rb") as f:
                    off = marks.get(os.path.basename(path), 0)
                    f.seek(off - (off % 2))               # log ของ MT5 เป็น UTF-16 → เริ่มอ่านที่ไบต์คู่
                    raw = f.read()[-200_000:]
                head = raw[:200]
                txt = raw.decode("utf-16-le", errors="ignore") if head[:2] == b"\xff\xfe" or b"\x00" in head else raw.decode("utf-8", errors="ignore")
            except Exception:
                continue
            for line in txt.splitlines()[::-1]:
                low = line.lower()
                if "mql5" in low:                           # 1.8: ล็อกอินบัญชี MQL5.community (ไม่เกี่ยวกับบัญชีเทรด) → ข้าม
                    continue
                if "authorization on" in low and ("failed" in low or "invalid" in low):
                    return line.replace("\ufeff", "").strip()[-160:]
                if "authorized on" in low:                  # ล็อกอินผ่านแล้ว (บรรทัดล่าสุด)
                    return None
        return None

    # ---- รอบการทำงานหลัก
    def tick(self, jobs):
        now = time.time()
        reports = []
        want = [j for j in jobs if j["desired"] == "run" and SAFE_CODE.match(j["code"])]
        # ลำดับความสำคัญ: พอร์ตที่รอไม้ปิด (drain) และที่รันอยู่แล้ว ได้ที่ก่อน
        want.sort(key=lambda j: (not j.get("drain"), not self.running(j["code"]), j["code"]))
        allowed = set(j["code"] for j in want[: self.cfg["max_instances"]])
        # เฝ้า EA: ถ้า EA "ทุกตัว" เงียบพร้อมกัน แปลว่าเน็ต/หลังบ้านมีปัญหา ไม่ใช่ EA ค้าง → ไม่ต้องเปิด MT5 ใหม่
        silent = int(self.cfg.get("ea_silent_minutes") or 0) * 60
        run_now = [j for j in want if self.running(j["code"])]
        all_silent = silent > 0 and len(run_now) >= 2 and all(int(j.get("eaAgo", -1) or -1) > silent for j in run_now)
        if silent > 0 and all_silent:
            log.warning("EA ทุกพอร์ตเงียบพร้อมกัน น่าจะเป็นที่เน็ตหรือเว็บ (ไม่เปิด MT5 ใหม่)")
        # 1.10 อัปเดต EA: ทำทีละพอร์ต รอพอร์ตก่อนหน้าเปิดเสร็จก่อน (ไม่ให้ไม้ขาดคนดูแลพร้อมกันหลายพอร์ต)
        upd_grace = 60          # 1.11: พอร์ตที่เพิ่งเปิดไม่ถึง 1 นาที ยังไม่แตะ
        # 1.11: อัปเดตรอบละ 2 พอร์ต (วนทุก 1 นาที) → VPS 5 พอร์ตครบใน ~3 นาที รวมเวลาเช็กไฟล์ไม่เกิน ~5 นาที (เดิมทีละพอร์ต ห่าง 2–3 นาที)
        upd_left = 0 if now - self.last_upd < max(10, float(self.cfg.get("ea_update_gap_sec", 30))) else max(1, min(int(self.cfg.get("ea_update_batch", 2)), len(run_now) // 2))   # ไม่ปิดเกินครึ่งของพอร์ตที่รันอยู่พร้อมกัน

        for j in jobs:
            code = j["code"]
            if not SAFE_CODE.match(code):
                continue
            s = self.st.setdefault(code, {})
            try:
                if j["desired"] != "run":
                    if self.running(code):
                        log.info("[%s] ปิด MT5 (หลังบ้านสั่งปิด ไม่มีไม้ค้างแล้ว)", code)
                        self.kill(code)
                    s.pop("startedAt", None)
                    reports.append({"code": code, "state": "stopped", "note": ""})
                    continue
                if code not in allowed:
                    reports.append({"code": code, "state": "capacity", "note": "เครื่องรันเต็ม"})
                    continue
                if s.get("failVer") == j["credVer"]:
                    reports.append({"code": code, "state": "login_failed", "note": s.get("failNote", "")})
                    continue
                cred_changed = s.get("credVer") != j["credVer"]
                if cred_changed and self.running(code):
                    log.info("[%s] ข้อมูลบัญชีเปลี่ยน ปิดแล้วเปิดใหม่", code)
                    self.kill(code)
                if self.running(code):
                    started = s.setdefault("startedAt", now)
                    if now - started < self.cfg["start_grace_seconds"]:
                        why = self.login_failed(code, started, s.get("logMarks"))
                        if why:
                            log.warning("[%s] ล็อกอินไม่ผ่าน: %s", code, why)
                            self.kill(code)
                            s.update(failVer=j["credVer"], failNote=why)
                            reports.append({"code": code, "state": "login_failed", "note": why})
                            continue
                        reports.append({"code": code, "state": "starting", "note": ""})
                    else:
                        self.scrub_ini(code)
                        # 1.3 เฝ้า EA: MT5 ยังเปิดอยู่แต่ EA ไม่ส่งสัญญาณถึงหลังบ้านนานเกินกำหนด (EA ค้าง/หลุด) → เปิด MT5 ใหม่
                        ago = int(j.get("eaAgo", -1) or -1)
                        if silent > 0 and not all_silent and ago > silent and now - started > silent and now - s.get("wdAt", 0) > max(silent, 1800):
                            log.warning("[%s] EA เงียบ %d นาที (MT5 ยังเปิดอยู่) → ปิดแล้วเปิดใหม่", code, ago // 60)
                            self.kill(code)
                            s["wdAt"] = now
                            s.pop("startedAt", None)
                            reports.append({"code": code, "state": "starting", "note": "EA เงียบ %d นาที เปิด MT5 ใหม่" % (ago // 60)})
                            continue
                        # 1.12 เปลี่ยน EA ของพอร์ต (SG GM ↔ SG KM): ไฟล์ EA ที่งานต้องการยังไม่อยู่ใน MT5 พอร์ตนี้ → ปิดแล้วเปิดใหม่พร้อม EA ที่เลือก
                        want = os.path.join(self.inst_dir(code), "MQL5", "Experts", j["ea"] + ".ex5")
                        if not os.path.exists(want) and now - started > 60:
                            log.info("[%s] เปลี่ยน EA เป็น %s → ปิดแล้วเปิด MT5 ใหม่", code, j["ea"])
                            self.kill(code)
                            s.pop("startedAt", None)
                            reports.append({"code": code, "state": "starting", "note": "เปลี่ยน EA เป็น %s" % j["ea"]})
                            continue
                        # 1.10 อัปเดต EA อัตโนมัติ: ไฟล์ EA บนเว็บเปลี่ยน → ปิด MT5 พอร์ตนี้ แล้วรอบหน้าเปิดใหม่พร้อม EA ใหม่ (ไม้เดิม EA ดูแลต่อ)
                        if self.cfg.get("ea_auto_update", True) and upd_left > 0 and not all_silent and now - started > upd_grace:
                            src = self.ea.path(j["ea"])
                            dst = os.path.join(self.inst_dir(code), "MQL5", "Experts", j["ea"] + ".ex5")
                            if src and os.path.exists(dst) and sha(src) != sha(dst):
                                log.info("[%s] มี EA เวอร์ชันใหม่ → ปิดแล้วเปิด MT5 ใหม่เพื่ออัปเดต (ทีละพอร์ต)", code)
                                self.kill(code)
                                s.pop("startedAt", None)
                                self.last_upd = now
                                upd_left -= 1
                                reports.append({"code": code, "state": "starting", "note": "อัปเดต EA เวอร์ชันใหม่"})
                                continue
                        reports.append({"code": code, "state": "draining" if j.get("drain") else "running", "note": ""})
                    continue
                # ไม่ได้รันอยู่ → เปิด (มี backoff กันเปิดรัว)
                hist = [t for t in s.get("starts", []) if now - t < 3600]
                if hist and now - hist[-1] < self.cfg["restart_backoff_seconds"]:
                    reports.append({"code": code, "state": "starting", "note": "รอเปิดใหม่"})
                    continue
                if len(hist) >= self.cfg["max_restarts_per_hour"]:
                    reports.append({"code": code, "state": "error", "note": "MT5 ปิดตัวเองบ่อยเกินไป (%d ครั้งใน 1 ชม.)" % len(hist)})
                    continue
                if not j.get("encPass"):
                    reports.append({"code": code, "state": "error", "note": "ไม่มีรหัสผ่าน ให้สมาชิกกรอกใหม่"})
                    continue
                password = decrypt_pass(self.key, j["encPass"])
                self.prepare(j, password)
                password = None
                marks = self.log_marks(code)
                self.launch(code)
                log.info("[%s] เปิด MT5 บัญชี %s @ %s (%s)", code, j["login"], j["server"], j["ea"])
                hist.append(now)
                s.update(starts=hist, startedAt=now, credVer=j["credVer"], logMarks=marks)
                s.pop("failVer", None)
                reports.append({"code": code, "state": "starting", "note": ""})
            except Exception as e:
                log.exception("[%s] ผิดพลาด", code)
                reports.append({"code": code, "state": "error", "note": str(e)[:180]})
        self.save()
        return reports


# ----------------------------------------------------------------------------- 1.9 ตัวกลางส่งข้อมูลให้ EA
class Relay:
    """EA 2.35 ที่ส่งเว็บเองไม่ได้ (บั๊ก WebRequest ของ MT5 บาง build: 1009/5203 · หรือยังไม่อนุญาต URL)
    จะเขียนคำขอเป็นไฟล์ instances/<โค้ด>/MQL5/Files/gs_relay/*.req → agent ส่งต่อด้วย Python แล้วเขียนคำตอบ *.res กลับ
    ไฟล์ agent.ok (อัปเดตทุก 5 วิ) บอก EA ว่ามี agent คอยส่งให้"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.root = cfg["instances_dir"]
        self.site = urlparse(cfg["site_url"]).hostname or ""
        self.api = cfg["api_url"]
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.last_ok = 0
        self.http = requests.Session()

    def allowed(self, host):
        host = (host or "").lower()
        return host in (self.site, urlparse(self.api).hostname or "") or host.endswith(".firebaseio.com") \
            or host.endswith(".firebasedatabase.app") or host == "script.google.com"

    def dirs(self):
        return glob.glob(os.path.join(self.root, "*", "MQL5", "Files", "gs_relay"))

    def heartbeat(self):
        for code_dir in glob.glob(os.path.join(self.root, "*", "MQL5", "Files")):
            d = os.path.join(code_dir, "gs_relay")
            try:
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "agent.ok"), "w") as f:
                    f.write(str(int(time.time())))
            except OSError:
                pass

    def scan(self):
        now = time.time()
        if now - self.last_ok >= 5:
            self.last_ok = now
            self.heartbeat()
        for d in self.dirs():
            reqs = sorted(glob.glob(os.path.join(d, "*.req")), key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0)
            live = []
            for path in reqs:
                try:
                    with open(path, "rb") as f:
                        head = f.read(300).split(b"\n", 1)[0]
                except OSError:
                    continue
                (live if head == b"PUT" else []).append(path)
            for old in live[:-1]:                     # ราคาสดค้างหลายไฟล์ → ส่งแค่ล่าสุด
                try:
                    os.remove(old)
                except OSError:
                    pass
            for path in reqs:
                if path in live[:-1]:
                    continue
                work = path[:-4] + ".wrk"
                try:
                    os.replace(path, work)            # จองไฟล์ (กันส่งซ้ำ)
                except OSError:
                    continue
                self.pool.submit(self.handle, work)
            for junk in glob.glob(os.path.join(d, "*.res")) + glob.glob(os.path.join(d, "*.tmp")) + glob.glob(os.path.join(d, "*.wrk")):
                try:
                    if now - os.path.getmtime(junk) > 120:
                        os.remove(junk)
                except OSError:
                    pass

    def handle(self, work):
        base = work[:-4]
        try:
            with open(work, "rb") as f:
                raw = f.read()
            os.remove(work)
            parts = raw.split(b"\n", 3)
            if len(parts) < 4:
                return
            method, url, ctype, body = parts[0].decode().strip(), parts[1].decode().strip(), parts[2].decode().strip(), parts[3]
            u = urlparse(url)
            if method not in ("POST", "PUT") or u.scheme != "https" or not self.allowed(u.hostname):
                self.reply(base, 403, b'{"ok":false,"error":"relay: URL not allowed"}', method)
                return
            if u.hostname == self.site and u.path.rstrip("/").endswith("/api"):
                url = self.api                        # API หลังบ้าน: ส่งตรงไป Google (ไม่ผ่าน Vercel ที่บล็อกโปรแกรมบน VPS)
            r = self.http.request(method, url, data=body, headers={"Content-Type": ctype}, timeout=30)
            content, status = r.content, r.status_code
            if method == "POST":
                try:
                    json.loads(content.decode("utf-8"))
                except ValueError:                    # Google ตอบเป็นหน้าเว็บ (ขัดข้องชั่วคราว) → ให้ EA ใช้ช่วงผ่อนผัน
                    status, content = 503, json.dumps({"ok": False, "busy": True, "error": "หลังบ้านขัดข้องชั่วคราว"}).encode()
            self.reply(base, status, content, method)
        except Exception as e:
            log.warning("relay: ส่งต่อให้ EA ไม่สำเร็จ: %s", str(e)[:120])
            self.reply(base, 502, json.dumps({"ok": False, "error": "relay: " + str(e)[:80]}).encode(), "POST")

    def reply(self, base, status, content, method):
        if method == "PUT":                           # ราคาสด: EA ไม่รอคำตอบ
            return
        try:
            with open(base + ".rtmp", "wb") as f:
                f.write(("%d\n" % status).encode() + content)
            os.replace(base + ".rtmp", base + ".res")
        except OSError:
            pass

    def run(self):
        while True:
            try:
                self.scan()
            except Exception as e:
                log.warning("relay: %s", str(e)[:120])
            time.sleep(0.25)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()


# ----------------------------------------------------------------------------- เริ่มทำงาน
def single_instance(port=47321):
    """กันเปิด agent ซ้อน 2 ตัวในเครื่องเดียว (เช่น Startup + Task Scheduler) → ตัวที่ 2 รอเป็นตัวสำรอง"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


# Separate AI control channel: no use of the legacy Manager or its MT5 instances.
# Python MT5 calls exist only in this worker; no order placement is implemented.
class AIShadow:
    URL = "https://goldshark-git-feature-ai-auto-goldshark.vercel.app"
    def __init__(self, cfg):
        self.cfg = cfg
        self.stop_event = threading.Event()
        self.session = requests.Session()
        self.last_attempt = None

    def headers(self):
        token = os.environ.get("GOLDSHARK_AGENT_TOKEN", "").strip()
        bypass = os.environ.get("VERCEL_AUTOMATION_BYPASS_SECRET", "").strip()
        c = self.cfg.get("ai_demo", {})
        filename = c.get("tokens_file", "ai_tokens.txt")
        if not os.path.isabs(filename):
            filename = os.path.join(self.cfg["base"], filename)
        try:
            with open(filename, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
            token = token or (lines[0].strip() if lines else "")
            bypass = bypass or (lines[1].strip() if len(lines) > 1 else "")
        except OSError:
            pass
        if len(token) < 32 or token.startswith("PASTE_"):
            raise RuntimeError("not_configured")
        out = {"Authorization": "Bearer " + token}
        if bypass and not bypass.startswith("PASTE_"):
            out["x-vercel-protection-bypass"] = bypass
        return out

    def request(self, path, data):
        # Fixed Preview host: never send either token to a configured external URL.
        r = self.session.post(self.URL + path, json=data, headers=self.headers(),
                              timeout=35, allow_redirects=False)
        if r.status_code != 200:
            raise RuntimeError("ai_http_error")
        result = r.json()
        if not isinstance(result, dict) or result.get("executionAllowed") is not False:
            raise RuntimeError("analysis_failed")
        return result

    def terminal(self):
        c = self.cfg.get("ai_demo", {})
        raw = c.get("terminal", "")
        if not raw:
            raise RuntimeError("not_configured")
        if not os.path.isabs(raw):
            raw = os.path.join(self.cfg["base"], raw)
        p = os.path.normcase(os.path.realpath(raw))
        if not os.path.isfile(p) or os.path.basename(p).lower() != "terminal64.exe":
            raise RuntimeError("not_configured")
        # A separate manually logged-in portable terminal is mandatory.
        for name in ("instances_dir", "templates_dir"):
            root = os.path.normcase(os.path.realpath(self.cfg[name]))
            try:
                overlap = os.path.commonpath([p, root]) == root
            except ValueError:  # separate Windows drives
                overlap = False
            if overlap:
                raise RuntimeError("not_configured")
        return p

    def analyze(self, account):
        import sqlite3
        import MetaTrader5 as mt5
        p = self.terminal()
        if not mt5.initialize(p, portable=True, timeout=10000):
            raise RuntimeError("terminal_unavailable")
        try:
            a = mt5.account_info()
            if a is None:
                raise RuntimeError("terminal_unavailable")
            if a.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
                raise RuntimeError("not_demo")
            if str(a.login) != account["login"] or str(a.server).casefold() != account["server"].casefold():
                raise RuntimeError("wrong_account")
            # Only read rates from the dedicated demo terminal. Never use an EA portfolio.
            symbol = account["symbol"]
            if not mt5.symbol_select(symbol, True):
                raise RuntimeError("symbol_unavailable")
            rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M15, 1, 100)
            if rates is None or len(rates) < 20:
                raise RuntimeError("no_fresh_bars")
            rates = sorted(rates, key=lambda row: int(row["time"]))
            stamp = int(rates[-1]["time"])
            if not 900 <= time.time() - stamp <= 3600:
                raise RuntimeError("no_fresh_bars")
            # Re-check account after reading, before analysis.
            a = mt5.account_info()
            if a is None or a.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
                raise RuntimeError("not_demo")
            if str(a.login) != account["login"] or str(a.server).casefold() != account["server"].casefold():
                raise RuntimeError("wrong_account")
        finally:
            mt5.shutdown()
        ident = hashlib.sha256((account["login"]+"|"+account["server"].casefold()+"|"+symbol).encode()).hexdigest()
        bars = [{k:float(r[k]) for k in ("open","high","low","close")} for r in rates[-50:]]
        closes = {int(r["time"]):float(r["close"]) for r in rates}
        db_path = os.path.join(self.cfg["base"], "ai_member_learning.db")
        with sqlite3.connect(db_path,timeout=5) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS signals (
                account TEXT, bar INTEGER, signal TEXT, reason TEXT, close REAL,
                correct INTEGER, PRIMARY KEY(account,bar))""")
            # Only an exactly consecutive closed M15 bar can evaluate a signal.
            for prev, direction, entry in db.execute(
                    "SELECT bar,signal,close FROM signals WHERE account=? AND correct IS NULL AND signal IN ('BUY','SELL')",
                    (ident,)).fetchall():
                after = closes.get(prev + 900)
                if after is not None:
                    correct = int((after > entry and direction == "BUY") or (after < entry and direction == "SELL"))
                    db.execute("UPDATE signals SET correct=? WHERE account=? AND bar=?", (correct,ident,prev))
            row = db.execute("SELECT signal,reason FROM signals WHERE account=? AND bar=?", (ident,stamp)).fetchone()
            if row is None:
                # Throttle failures and persist only actual AI output, not invented WAIT signals.
                if self.last_attempt and self.last_attempt[:2] == (ident,stamp) and time.monotonic()-self.last_attempt[2] < 300:
                    raise RuntimeError("ai_http_error")
                self.last_attempt = (ident,stamp,time.monotonic())
                result = self.request("/api/ai-auto", {"demo":True,"symbol":"XAUUSD","bars":bars})
                if result.get("signal") not in ("BUY","SELL","WAIT") or not isinstance(result.get("reason"), str):
                    raise RuntimeError("analysis_failed")
                row = (result["signal"], result["reason"][:800])
                db.execute("INSERT INTO signals(account,bar,signal,reason,close) VALUES(?,?,?,?,?)",
                           (ident,stamp,*row,closes[stamp]))
            total, evaluated, correct = db.execute(
                "SELECT COUNT(*),COUNT(correct),COALESCE(SUM(correct),0) FROM signals WHERE account=?", (ident,)).fetchone()
        return dict(state="ready",error="none",signal=row[0],reason=row[1],bar=stamp,
                    total=total,evaluated=evaluated,correct=correct)

    def cycle(self):
        response = self.request("/api/ai-member", {"action":"agent_pull"})
        if response.get("ok") is not True:
            raise RuntimeError("analysis_failed")
        command = response.get("command")
        if not command:
            return
        revision = command.get("revision")
        if command.get("desired") == "stop":
            report = dict(state="stopped",error="none")
        elif command.get("desired") == "run":
            try:
                report = self.analyze(command["account"])
            except Exception as e:
                error = str(e) if type(e) is RuntimeError and str(e) in {
                    "not_configured","terminal_unavailable","wrong_account","not_demo",
                    "symbol_unavailable","no_fresh_bars","ai_http_error","storage_error","analysis_failed"
                } else "analysis_failed"
                report = dict(state="blocked" if error in {"wrong_account","not_demo","not_configured"} else "error",error=error)
                log.warning("AI Demo: %s", error)
        else:
            return
        report["revision"] = revision
        self.request("/api/ai-member", {"action":"agent_report","report":report})

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.cycle()
            except Exception as e:
                # Do not log remote payloads, URLs containing secrets, or credentials.
                log.warning("AI Demo control unavailable (%s)", type(e).__name__)
            self.stop_event.wait(30)

    def start(self):
        if self.cfg.get("ai_demo", {}).get("enabled") is True:
            threading.Thread(target=self.run, name="AI-demo-readonly", daemon=True).start()
            log.info("AI Demo worker enabled (no orders)")
        else:
            log.info("AI Demo worker disabled; legacy SG GM/KM unchanged")

def main():
    cfg = load_config(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].endswith(".json") else None)
    setup_log(cfg["base"])
    if "--check-ai" in sys.argv:
        # No legacy registration, no MT5 initialization and no trading in this preflight.
        ai = AIShadow(cfg)
        try:
            if cfg.get("ai_demo", {}).get("enabled") is not True:
                raise RuntimeError("not_configured")
            ai.terminal()
            ai.headers()
            r = ai.request("/api/ai-member", {"action": "agent_pull"})
            if r.get("ok") is not True:
                raise RuntimeError("analysis_failed")
            print("AI Preview control reachable. Dedicated terminal path and token OK.")
            print("Account type checked when you connect in member dashboard. No orders.")
            return
        except Exception as e:
            print("AI preflight failed:", str(e) if type(e) is RuntimeError else type(e).__name__)
            raise SystemExit(1)
    guard = single_instance()
    while guard is None:
        log.warning("มี GoldShark Agent เปิดอยู่แล้วในเครื่องนี้ หน้าต่างนี้เป็นตัวสำรอง (ปิดทิ้งได้)")
        time.sleep(120)
        guard = single_instance()
    key, pub, created = load_or_create_keys(cfg["base"])
    api = Api(cfg)
    log.info("GoldShark Agent %s เริ่มทำงาน (%s)", VERSION, cfg["agent_name"])
    while True:
        try:
            api.call("agent_register", pubKey=pub, name=cfg["agent_name"], ver=VERSION, max=cfg["max_instances"])
            break
        except Exception as e:
            log.error("ลงทะเบียนกับเว็บไม่ได้: %s · ลองใหม่ใน 30 วินาที", e)
            time.sleep(30)
    mgr = Manager(cfg, api, key, EaStore(cfg))
    ai = AIShadow(cfg)
    Relay(cfg).start()                                # 1.9: ตัวกลางส่งข้อมูลให้ EA ที่ WebRequest ใช้ไม่ได้
    once = "--once" in sys.argv
    if not once:
        ai.start()
    while True:
        t0 = time.time()
        try:
            # 1.7: บอกชื่อเครื่อง + จำนวนพอร์ตสูงสุด → หลังบ้านแบ่งพอร์ตให้แต่ละ VPS (เกินแล้วย้ายไปเครื่องที่ว่าง)
            jobs = api.call("agent_jobs", name=cfg["agent_name"], max=cfg["max_instances"], ver=VERSION)["jobs"]
            # Keep existing GAS job routing intact; only the explicit obsolete AI job is excluded.
            legacy = [j for j in jobs if j.get("ea") != "GoldShark_AI_Auto_V1"]
            reports = mgr.tick(legacy)
            if reports:
                api.call("agent_report", reports=reports, name=cfg["agent_name"])
        except Exception as e:
            log.error("รอบนี้ผิดพลาด: %s", e)
        if once:
            break
        time.sleep(max(5, cfg["loop_seconds"] - (time.time() - t0)))


if __name__ == "__main__":
    main()