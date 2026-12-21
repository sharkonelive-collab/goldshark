"""Independent demo-only shadow agent. Never submits orders."""
import os, time, json, sqlite3, getpass
from pathlib import Path
import MetaTrader5 as mt5
import requests

ROOT=Path(__file__).resolve().parent
URL="https://goldshark-git-feature-ai-auto-goldshark.vercel.app/api/ai-auto"
def main():
    cfg=json.loads((ROOT/"config.json").read_text(encoding="utf-8-sig"))
    terminal=Path(cfg["terminal"]).resolve()
    if not terminal.is_file() or terminal.name.lower()!="terminal64.exe":
        raise SystemExit("Dedicated demo terminal required")
    token=os.environ.get("GOLDSHARK_AGENT_TOKEN") or getpass.getpass("Agent token: ")
    if len(token)<32: raise SystemExit("Invalid token")
    bypass=os.environ.get("VERCEL_AUTOMATION_BYPASS_SECRET")
    headers={"Authorization":"Bearer "+token}
    if bypass: headers["x-vercel-protection-bypass"]=bypass
    db=sqlite3.connect(ROOT/"ai_learning.db")
    db.execute("CREATE TABLE IF NOT EXISTS signals (bar INTEGER PRIMARY KEY, created INTEGER, bars TEXT, signal TEXT, reason TEXT)")
    db.commit()
    if not mt5.initialize(str(terminal),portable=True): raise SystemExit("MT5 initialization failed")
    try:
        while not (ROOT/"STOP").exists():
            account=mt5.account_info()
            if account is None or account.trade_mode!=mt5.ACCOUNT_TRADE_MODE_DEMO or account.login!=int(cfg["demo_login"]):
                raise SystemExit("Demo account mismatch; stopped")
            rates=mt5.copy_rates_from_pos(cfg["symbol"],mt5.TIMEFRAME_M15,1,50)
            if rates is not None and len(rates)==50:
                stamp=int(rates[-1]["time"])
                if not db.execute("SELECT 1 FROM signals WHERE bar=?",(stamp,)).fetchone():
                    bars=[{k:float(row[k]) for k in ("open","high","low","close")} for row in rates]
                    signal,reason="WAIT","request_failed"
                    try:
                        r=requests.post(URL,json={"demo":True,"symbol":"XAUUSD","bars":bars},headers=headers,timeout=30,allow_redirects=False)
                        if r.status_code==200:
                            j=r.json()
                            if j.get("signal") in ("BUY","SELL","WAIT") and j.get("executionAllowed") is False:
                                signal,reason=j["signal"],str(j.get("reason",""))[:1000]
                        else: reason="HTTP "+str(r.status_code)
                    except (requests.RequestException,ValueError): pass
                    db.execute("INSERT INTO signals VALUES(?,?,?,?,?)",(stamp,int(time.time()),json.dumps(bars),signal,reason))
                    db.commit()
                    print(stamp,signal,reason,flush=True)
            time.sleep(15)
    finally:
        mt5.shutdown()
        db.close()
if __name__=="__main__": main()
