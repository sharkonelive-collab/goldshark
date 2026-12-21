# GoldShark Unified Agent V1.16 — Member AI Preview

## สิ่งที่เพิ่ม
- เมนู AI เทรด ในหน้าสมาชิกเดิม และปุ่มระบบที่ 3 ในหน้าติดตั้ง EA
- SG GM / SG KM ใช้คำสั่ง GAS และไฟล์ EX5 เดิม; AI มีช่องสั่งงานแยกใน /api/ai-member
- Agent Python ไฟล์เดียว, AI worker ทำงานแบบ thread แยก; ไม่ต้องเปิด CMD Agent อีกตัว
- AI เป็น Shadow/วิเคราะห์ Demo เท่านั้น: ไม่มี order_send หรือการส่งคำสั่งเทรด ไม่ส่งรหัสผ่าน MT5 ไปยัง Vercel
- ตรวจ account_info.trade_mode จริง รวมทั้งเลขบัญชีและเซิร์ฟเวอร์ก่อนอ่านกราฟ/วิเคราะห์ทุกครั้ง
- เก็บสัญญาณ V1.16 ใน ai_member_learning.db แยกจาก V1.15; ยังไม่ได้นำเข้าประวัติเดิม
- วัดทิศทางราคาปิดแท่ง M15 ถัดไป (เฉพาะ BUY/SELL ที่มีแท่งต่อเนื่อง), ไม่ใช่กำไร/Win Rate การเทรดจริง

## 1. Vercel (Preview เท่านั้น)
ทำที่โปรเจกต์เดิมและสาขา feature/ai-auto; ห้าม merge main
- ใช้ OPENAI_API_KEY และ GOLDSHARK_AGENT_TOKEN เดิมที่ตั้งใน Preview (Agent Token ขั้นต่ำ 32 ตัว)
- เพิ่ม GOLDSHARK_AI_OWNER_CODE = โค้ดพอร์ตเดิมหนึ่งโค้ดที่อยู่ในบัญชีสมาชิกของเจ้าของร้าน ไม่ใช่รหัสผ่านหรือ Agent Token
  ระบบใช้ token สมาชิกตรวจสิทธิ์ผ่านคำสั่ง me เดิมบน GAS (อ่านอย่างเดียว) และตรวจว่าได้โค้ดนี้กลับมาจริง
- สร้างฐาน Redis แยกสำหรับ AI Preview (เช่น Upstash Redis) และเพิ่ม GOLDSHARK_AI_REDIS_URL = HTTPS REST URL กับ GOLDSHARK_AI_REDIS_TOKEN = REST token ที่เขียนได้
  ไม่ใช้ Firebase/GAS เดิมเป็นที่เขียนคำสั่ง AI เพื่อไม่ให้กระทบระบบจริง
  คู่มือ REST: https://upstash.com/docs/redis/features/restapi
- Redeploy Preview หลังเพิ่ม environment variables
- ห้ามใส่ secrets ใน GitHub/หน้าเว็บ/แชต; อย่าใช้ token ที่ส่งให้คนอื่นทราบแล้ว

## 2. VPS (เตรียมไว้ก่อน ยังไม่ปิด Agent เดิม)
- สำรอง Python, config.json, state.json และ keys ของ Agent เดิม ไม่ย้าย/ลบ instances
- ดาวน์โหลด GoldShark_Unified_Agent_V1.16.py, CHECK_AI_V116.bat และ RUN_UNIFIED_V116.bat วางโฟลเดอร์เดียวกับ Agent เดิม
- ติดตั้ง MetaTrader5 ใน environment Python เดียวกับ Agent (py -3 -m pip install MetaTrader5) โดย Agent เดิมต้องมี requests, psutil, cryptography อยู่แล้ว
- สร้าง MT5 portable อีกโฟลเดอร์ เช่น C:\GoldShark_AI_Demo แล้วล็อกอินบัญชี Demo ของคุณเอง ไม่ใช้ terminal จาก instances หรือ templates เดิม และไม่ติด EA ที่เทรดได้ใน terminal นี้
- เพิ่มเฉพาะ key ai_demo ใน config.json เดิม (เก็บทุก key เดิม) ตาม ai-demo-config.example.json
  terminal = path ของ terminal64.exe ที่แยกไว้; tokens_file = path ของ ai_tokens.txt เดิม (ถ้าต่างโฟลเดอร์ให้ใส่ absolute path, เขียน backslash แบบ JSON)
  ai_tokens.txt บรรทัด 1 Agent Token, บรรทัด 2 Vercel Automation Bypass Secret (ถ้าจำเป็น)
- ดับเบิลคลิก CHECK_AI_V116.bat — ตรวจ path/token/AI control เท่านั้น ไม่ลงทะเบียน Agent ไม่เปิด MT5 ไม่เทรด
- เมื่อผ่านและพร้อมทดสอบการสลับ Agent จึงหยุด **เฉพาะโปรเซส Agent Python เดิม** (ไม่ปิด MT5/ไม่สั่งหยุดพอร์ต) แล้วเปิด RUN_UNIFIED_V116.bat
  ใช้ config, keypair, state, templates, instances เดิม; ห้ามเปิด Agent สองตัวพร้อมกัน (legacy single_instance guard เดิม)
  ตรวจ SG GM/KM และ relay ให้ครบหลังสลับ; หากผิดปกติหยุด Agent V1.16 แล้วเปิด Agent เดิมกลับทันที

## 3. หน้าเว็บ
- เปิด https://goldshark-git-feature-ai-auto-goldshark.vercel.app และเข้าสู่ระบบสมาชิกเจ้าของร้าน
- เลือก AI เทรด, กรอกเลขบัญชี Demo เซิร์ฟเวอร์ และ symbol ที่ล็อกอินไว้ใน MT5 แยก
- กดเชื่อมและเริ่มวิเคราะห์ → รอ Agent ยืนยัน (ไม่ใช่การเปิดออเดอร์)
- กดหยุด AI เพื่อหยุดรอบวิเคราะห์ถัดไป ไม่ปิด MT5 เดิม; หากมีรอบที่เริ่มไปแล้วอาจเสร็จก่อนหยุด แต่ผลเก่าไม่แสดงเป็นสถานะคำสั่งใหม่
- เมื่อเว็บขึ้นสถานะบัญชี Demo ผ่าน จึงเห็นสัญญาณจริงจาก AI และสถิติเมื่อมีข้อมูลเพียงพอ
- คำสั่ง AI ไม่ปรับ user_ea / host_set ของพอร์ตเดิมและไม่เปลี่ยนชื่อ EA หรือไฟล์ EX5

## การทดสอบ
- node --test ai-auto/tests/member-api.test.js (mock GAS/Redis)
- python ai-auto/tests/test_unified_agent.py (mock MetaTrader5/HTTP)
- node --check api/ai-member.js, Python py_compile และตรวจ syntax inline scripts
- node ai-auto/tests/member-ui.test.cjs (ต้องมี Playwright/Chromium ใช้งานได้, CHROMIUM_PATH ถ้าจำเป็น)
- ยังต้องทดสอบจริง: Vercel Deploy/Redis credentials, member session จริง, Windows VPS, MT5 portable Demo, Agent regression SG GM/KM/relay. ห้ามเปิดใช้ Production จนกว่าจะตรวจสอบครบ
