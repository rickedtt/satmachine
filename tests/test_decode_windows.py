"""Offline regression tests for decode-window edges (H1) and SMTP reply classification (H2).

FILE-ONLY: synthetic audio is written to a temporary WAV and never played or transmitted.
External decoder binaries (slowrx bridge, QSSTV) are replaced by fakes; no SDR, network,
SMTP server or systemd unit is used. Run from the package root:
    PYTHONPATH=src:vendor/sstv python tests/test_decode_windows.py
"""
import json,smtplib,sqlite3,subprocess,sys,tempfile,unittest,wave
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import station,workers,pd_decoder,general_decoder

def write_wav(path,audio,rate):
    with wave.open(str(path),"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate)
        w.writeframes((np.clip(audio,-1,1)*32767).astype("<i2").tobytes())

def make_archive(root,name,mode):
    a=root/"archive"/name;(a/"images").mkdir(parents=True)
    (a/"manifest.json").write_text(json.dumps({"state":"recorded","actual_start_utc":"2026-12-16T00:00:00Z","sstv_mode":mode,"satellite":"WINDOW-EDGE","norad_id":57172,"nominal_frequency_hz":437625000,"station":{"latitude":0.0,"longitude":0.0,"elevation_m":0.0},"test":True}),encoding="utf-8")
    return a

def marker_audio(lead,length,tail,rate):
    """Low noise with a constant 'image' block; the fake decoders key on the block."""
    rng=np.random.default_rng(7)
    return np.concatenate([rng.normal(0,.01,int(lead*rate)),np.full(int(length*rate),.5),rng.normal(0,.01,int(tail*rate))])

def onset(samples,rate):
    hits=np.flatnonzero(np.abs(samples)>.4)
    return None if not len(hits) else float(hits[0]/rate)

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/"latest").mkdir()
        cfg=dict(station.config());cfg["archive"]={"root":str(self.root/"archive"),"latest":str(self.root/"latest")}
        self.patches=[patch.object(m,"config",return_value=cfg) for m in (workers,pd_decoder,general_decoder)]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def names(self,a):return sorted(p.name for p in (a/"images").glob("*.png"))

class SlowrxWindowEdge(Base):
    DURATION=126.10304  # PD120
    def fake_bridge(self,args,input=None,**_):
        work=Path(args[1]);rate=int(args[2]);samples=np.frombuffer(input,dtype="<f4");start=onset(samples,rate)
        lines=[]
        if start is not None:
            Image.new("RGB",(64,48)).save(work/"img.ppm")
            if start+self.DURATION>len(samples)/rate:
                lines.append({"file":"img.ppm","mode":"PD120","offset":start,"complete":False,"best_effort":False,"progress":50.0})
            else:
                lines.append({"file":"img.ppm","mode":"PD120","offset":start,"complete":True,"best_effort":False,"sync_quality":0.9,"next_offset":start+self.DURATION-.2})
        return subprocess.CompletedProcess(args,0,"\n".join(json.dumps(x) for x in lines).encode(),b"")
    def run_case(self,lead):
        a=make_archive(self.root,f"pd-{lead}","PD120");write_wav(a/"original.wav",marker_audio(lead,self.DURATION+1,20,12000),12000)
        with patch.object(pd_decoder.subprocess,"run",side_effect=self.fake_bridge):pd_decoder.scan_pd(a,final=True)
        return self.names(a)
    def test_image_crossing_300s_window_is_complete(self):
        names=self.run_case(250)
        self.assertEqual(len(names),1,names);self.assertNotIn("partial",names[0])
    def test_image_inside_first_window_unchanged(self):
        names=self.run_case(20)
        self.assertEqual(len(names),1,names);self.assertNotIn("partial",names[0])
    def test_truly_truncated_recording_still_partial(self):
        a=make_archive(self.root,"pd-cut","PD120");write_wav(a/"original.wav",marker_audio(250,60,0,12000),12000)
        with patch.object(pd_decoder.subprocess,"run",side_effect=self.fake_bridge):pd_decoder.scan_pd(a,final=True)
        names=self.names(a);self.assertEqual(len(names),1,names);self.assertIn("partial",names[0])

class QsstvWindowEdge(Base):
    def fake_headers(self,samples,rate):
        start=onset(samples,rate)
        return [] if start is None else [{"offset":max(0,start-.91),"mode":"PD120"}]
    def fake_qsstv(self,args,**_):
        out=Path(args[args.index("--out-dir")+1]);out.mkdir(parents=True,exist_ok=True)
        Image.new("RGB",(64,48)).save(out/"rx_1_PD120.png")
        return subprocess.CompletedProcess(args,0,"","")
    def test_image_crossing_480s_window_is_complete(self):
        a=make_archive(self.root,"qsstv-420","PD120");write_wav(a/"original.wav",marker_audio(420,127.5,20,12000),12000)
        with patch.object(general_decoder,"headers",side_effect=self.fake_headers),patch.object(general_decoder.subprocess,"run",side_effect=self.fake_qsstv),\
             patch.object(general_decoder,"qsstv_available",return_value=True),patch.object(general_decoder,"sandbox_prefix",return_value=[]):
            general_decoder.scan_general(a,final=True)
        names=self.names(a);self.assertEqual(len(names),1,names);self.assertNotIn("partial",names[0])

class ColaclanthWindowEdge(Base):
    def test_robot36_crossing_300s_window_is_complete(self):
        try:from pysstv.color import Robot36
        except ImportError:self.skipTest("PySSTV (file-only test generator) not installed")
        rate=48000;img=Image.new("RGB",(320,240),(40,120,200))
        signal=np.array(list(Robot36(img,rate,16).gen_samples()),dtype=np.float32)/32768
        rng=np.random.default_rng(1)
        for lead in (20,285):
            a=make_archive(self.root,f"r36-{lead}","Robot 36")
            write_wav(a/"original.wav",np.concatenate([rng.normal(0,.01,lead*rate),signal,rng.normal(0,.01,20*rate)]),rate)
            if lead==285:
                import pass_audio
                mf=a/"manifest.json"
                meta=json.loads(mf.read_text(encoding="utf-8"));meta["save_pass_audio"]=False;mf.write_text(json.dumps(meta),encoding="utf-8")
                with patch.object(pass_audio,"runtime",return_value=self.root):
                    tmp=pass_audio.source(a,meta)
                    (a/"original.wav").rename(tmp)
                    workers.scan_archive(a)
                    self.assertFalse(tmp.exists())
                    self.assertFalse((a/"original.wav").exists())
            else:
                workers.scan_archive(a,final=True)
                self.assertTrue((a/"original.wav").exists())
            names=self.names(a);self.assertEqual(len(names),1,(lead,names));self.assertNotIn("partial",names[0],lead)

class AudioLockRegression(unittest.TestCase):
    def test_scan_holds_shared_audio_lock(self):
        import audio_access
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)
            def scan(*args):
                with self.assertRaises(BlockingIOError):
                    with audio_access.audio_lock(archive,exclusive=True):pass
            with patch.object(workers,"_scan_archive",side_effect=scan):
                workers.scan_archive(archive,True)
            with audio_access.audio_lock(archive,exclusive=True):pass

class SmtpClassification(unittest.TestCase):
    class Conn(sqlite3.Connection):
        def close(self):pass
    def deliver(self,exc):
        c=sqlite3.connect(":memory:",factory=self.Conn);c.row_factory=sqlite3.Row
        c.execute("CREATE TABLE messages(key TEXT PRIMARY KEY,kind TEXT,payload TEXT,attachment TEXT,state TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,next_utc TEXT,last_error TEXT,sent_utc TEXT)")
        with tempfile.TemporaryDirectory() as tmp:
            pw=Path(tmp)/"credential";pw.write_text("fake-test-only",encoding="utf-8");pw.chmod(0o600)
            cfg={"enabled":True,"password_file":str(pw),"sender":"a@example.invalid","recipient":"b@example.invalid","host":"smtp.example.invalid"}
            class FakeSMTP:
                def __init__(self,*a,**k):pass
                def login(self,*a):pass
                def send_message(self,msg):raise exc
                def close(self):pass
            workers.enqueue(c,"k","image",{"satellite":"T"})
            with patch.object(workers,"mail_config",return_value=cfg),patch.object(workers.smtplib,"SMTP_SSL",FakeSMTP):workers.mail_tick(c)
        return c.execute("SELECT state,attempts FROM messages").fetchone()
    def test_permanent_recipient_rejection(self):
        self.assertEqual(self.deliver(smtplib.SMTPRecipientsRefused({"b@example.invalid":(550,b"no such user")}))["state"],"rejected")
    def test_permanent_data_rejection(self):
        self.assertEqual(self.deliver(smtplib.SMTPDataError(552,b"message too large"))["state"],"rejected")
    def test_temporary_replies_are_retried(self):
        for exc in (smtplib.SMTPDataError(451,b"try later"),smtplib.SMTPSenderRefused(452,b"rate limited","a@example.invalid"),smtplib.SMTPRecipientsRefused({"b@example.invalid":(450,b"greylisted")})):
            row=self.deliver(exc);self.assertEqual((row["state"],row["attempts"]),("pending",1),exc)
    def test_lost_connection_is_uncertain(self):
        for exc in (smtplib.SMTPServerDisconnected("gone"),TimeoutError()):
            self.assertEqual(self.deliver(exc)["state"],"uncertain",exc)

if __name__=="__main__":unittest.main(verbosity=2)
