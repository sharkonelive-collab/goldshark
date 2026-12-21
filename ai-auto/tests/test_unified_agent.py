"""Offline tests: fake MT5, fake HTTP, no legacy process or order operations."""
import importlib.util
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch
try:
    import requests
except ImportError:
    sys.modules["requests"] = types.SimpleNamespace(Session=lambda: object())
path = Path(__file__).resolve().parents[1] / "vps" / "GoldShark_Unified_Agent_V1.16.py"
spec = importlib.util.spec_from_file_location("unified", path)
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        for d in ("legacy","templates","demo"):
            (self.root/d).mkdir()
        terminal=self.root/"demo"/"terminal64.exe"
        terminal.touch()
        (self.root/"legacy"/"terminal64.exe").touch()
        self.cfg={"base":str(self.root),"instances_dir":str(self.root/"legacy"),"templates_dir":str(self.root/"templates"),"ai_demo":{"enabled":True,"terminal":str(terminal)}}
        self.worker=agent.AIShadow(self.cfg)
        self.account={"login":"123456","server":"Broker-Demo","symbol":"XAUUSD"}
        self.stamp=int(time.time())//900*900-900
        self.mt=types.SimpleNamespace(ACCOUNT_TRADE_MODE_DEMO=0,TIMEFRAME_M15=15,
            initialize=lambda *a,**k:True,shutdown=lambda:None,
            account_info=lambda:types.SimpleNamespace(login=123456,server="Broker-Demo",trade_mode=0),
            symbol_select=lambda *a: True,
            copy_rates_from_pos=lambda *a:self.bars())
    def tearDown(self):self.tmp.cleanup()
    def bars(self):
        return [dict(time=self.stamp-(49-i)*900,open=2000+i,high=2002+i,low=1999+i,close=2001+i) for i in range(50)]
    def test_real_account_is_rejected_before_market_read(self):
        self.mt.account_info=lambda:types.SimpleNamespace(login=123456,server="Broker-Demo",trade_mode=2)
        self.mt.copy_rates_from_pos=lambda *a:self.fail("read rates on Real")
        with patch.dict(sys.modules,{"MetaTrader5":self.mt}):
            with self.assertRaisesRegex(RuntimeError,"not_demo"):self.worker.analyze(self.account)
    def test_wrong_demo_account_rejected(self):
        with patch.dict(sys.modules,{"MetaTrader5":self.mt}):
            with self.assertRaisesRegex(RuntimeError,"wrong_account"):self.worker.analyze(dict(self.account,login="99999"))
    def test_legacy_path_rejected(self):
        self.cfg["ai_demo"]["terminal"]=str(self.root/"legacy"/"terminal64.exe")
        with self.assertRaisesRegex(RuntimeError,"not_configured"):self.worker.terminal()
    def test_success_persists_once_per_bar(self):
        calls=[]
        self.worker.request=lambda path,b:(calls.append((path,b)) or {"signal":"BUY","reason":"mock","executionAllowed":False})
        with patch.dict(sys.modules,{"MetaTrader5":self.mt}):
            a=self.worker.analyze(self.account);b=self.worker.analyze(self.account)
        self.assertEqual(a["total"],1);self.assertEqual(b["total"],1);self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][0],"/api/ai-auto");self.assertTrue(calls[0][1]["demo"])
    def test_stop_does_not_connect_to_mt5(self):
        calls=[]
        def req(path,b):
            calls.append(b)
            if b["action"]=="agent_pull":return {"ok":True,"command":{"revision":"r","desired":"stop","account":self.account}}
            return {"ok":True}
        self.worker.request=req;self.worker.analyze=lambda a:self.fail("analyzed while stopped")
        self.worker.cycle();self.assertEqual(calls[1]["report"]["state"],"stopped")
if __name__=="__main__": unittest.main()
