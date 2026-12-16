"""Offline test: choosing another ham preset while listening retunes rtl_fm in place.

FILE-ONLY: rtl_fm is replaced by a fake process fed from an in-memory pipe; no SDR,
audio device, systemd unit or dashboard is used. Run from the package root:
    PYTHONPATH=src:vendor/sstv python tests/test_manual_retune.py
"""
import os,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import manual_receive as mr

A=dict(kind="terrestrial",frequency_hz=14230000,modulation="USB",mode="Auto",id="a")
B=dict(kind="terrestrial",frequency_hz=7171000,modulation="LSB",mode="Auto",id="b")
SAT=dict(kind="satellite",frequency_hz=145800000,modulation="NFM",mode="Auto",id="s")

class FakeRtl:
    def __init__(self,args,**_):
        self.args=args;r,w=os.pipe();self.stdout=os.fdopen(r,"rb");self._w=w;self.done=threading.Event()
        threading.Thread(target=self._feed,daemon=True).start()
    def _feed(self):
        while not self.done.wait(.02):
            try:os.write(self._w,bytes(4800))
            except OSError:break
        os.close(self._w)
    def poll(self):return 0 if self.done.is_set() else None
    def send_signal(self,_):self.done.set()
    def wait(self,timeout=None):return 0
    def kill(self):self.done.set()

class Retune(unittest.TestCase):
    def run_main(self,choices):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)
        procs=[];lives=[];calls={"n":0}
        def fake_popen(args,**k):procs.append(FakeRtl(args,**k));return procs[-1]
        def fake_selected():
            calls["n"]+=1
            return choices[min(calls["n"]-1,len(choices)-1)]
        def fake_due(*_):return calls["n"]>=len(choices)+2
        cfg={"station":{},"archive":{"root":str(root/"archive")},"receiver":{"gain_mode":"auto","device_serial":"0","ppm":0}}
        with patch.dict(os.environ,XDG_RUNTIME_DIR=str(root)),\
             patch.object(mr,"config",return_value=cfg),patch.object(mr,"selected",side_effect=fake_selected),\
             patch.object(mr,"due",side_effect=fake_due),patch.object(mr,"LOCK",root/"lock"),\
             patch.object(mr,"write_live",side_effect=lives.append),patch.object(mr.subprocess,"Popen",side_effect=fake_popen),\
             patch.object(mr.signal,"signal"),patch.object(mr.ps,"tool_path",return_value="rtl_fm"),\
             patch.object(mr.sdr,"choose",return_value=dict(backend="rtl",label="RTL-SDR",driver="rtlsdr",args="",reason="test")):
            mr.main()
        return procs,lives
    def freq(self,proc):return int(proc.args[proc.args.index("-f")+1])
    def test_new_preset_retunes_without_releasing_receiver(self):
        procs,lives=self.run_main([A,A,B,B])
        self.assertEqual([self.freq(p) for p in procs],[14230000,7171000])
        self.assertEqual(procs[1].args[procs[1].args.index("-M")+1],"lsb")
        self.assertTrue(procs[0].done.is_set())                 # old rtl_fm stopped first
        sessions=[l["ham_session"] for l in lives if "ham_session" in l]
        self.assertGreater(len(set(sessions)),1)                # speaker sees a new session
        self.assertEqual(lives[-1]["state"],"idle")
    def test_same_preset_does_not_restart(self):
        procs,_=self.run_main([A,A,A])
        self.assertEqual(len(procs),1)
    def test_satellite_selection_keeps_listening(self):
        procs,_=self.run_main([A,None,None])   # selected() returns None for satellite presets
        self.assertEqual(len(procs),1)

class Selected(unittest.TestCase):
    def test_satellite_preset_is_ignored(self):
        import json
        class Row(dict):pass
        class C:
            def __init__(self,p):self.p=p
            def execute(self,*a):return self
            def fetchone(self):return {"payload":json.dumps(self.p)}
            def close(self):pass
        with patch.object(mr,"db",return_value=C(SAT)):self.assertIsNone(mr.selected())
        with patch.object(mr,"db",return_value=C(B)):self.assertEqual(mr.selected()["frequency_hz"],7171000)

if __name__=="__main__":unittest.main(verbosity=2)
