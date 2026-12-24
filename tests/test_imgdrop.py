"""Offline tests for packet images (IMGDROP, MARINA). FILE-ONLY: the synthetic 9,600 baud signal
exists as arrays and a temporary WAV; it is never played or transmitted. No SDR, network or SMTP
server is used. The MARINA team's decoder is not in this repository, so a stand-in with the same
interface is used; set MARINA_DECODER=/path/sm-ham-image-reconstruct.py to test with theirs.
    PYTHONPATH=src:vendor/sstv python tests/test_imgdrop.py
"""
import base64,datetime as dt,hashlib,io,json,os,socket,sqlite3,sys,tempfile,threading,time,unittest,wave
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d
from scipy.signal import lfilter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import station,receive,workers,imgdrop,g3ruh,features,reliability,discovery
import platform_support as ps

IQ_RATE=240000
REPORT="https://marina.druzica.sk/?tx=winter-holidays-2026"
STAND_IN='''
import base64,re,sys
PACKET=re.compile(r"IMG,\\d+,([\\dA-F]+),(\\d+),(\\d+),([A-Za-z0-9+/]+={0,2})")
def parse_packets(lines,uid_filter):
    found={}
    for line in lines:
        m=PACKET.search(line)
        if m:found.setdefault((m[1],int(m[3])),{"total":int(m[3]),"chunks":{}})["chunks"].setdefault(int(m[2]),m[4])
    return found
def reconstruct(tx):
    size=max(len(base64.b64decode(c)) for c in tx["chunks"].values())
    return b"".join(base64.b64decode(tx["chunks"][n]) if n in tx["chunks"] else bytes(size) for n in range(1,tx["total"]+1))
def detect_format(data):return "jpeg" if data.startswith(b"\\xff\\xd8\\xff") else None
def trim_image(data,kind):return data
RECOVERY={"jpeg":lambda data,missing:data+b"\\xff\\xd9"}
'''

def address(call,last=False):return bytes(ord(c)<<1 for c in call.ljust(6))+bytes([0xE0|last])
def ui_frame(info):return address("CQ")+address("OM9MAR",True)+b"\x03\xf0"+info
def picture():
    x,y=np.meshgrid(np.arange(160),np.arange(120));out=io.BytesIO()
    Image.fromarray(np.stack([x*255//160,y*255//120,(x+y)%256],-1).astype(np.uint8)).save(out,"JPEG",quality=60)
    return out.getvalue()
def image_frames(data,uid="23385",drop=()):
    parts=[data[i:i+128] for i in range(0,len(data),128)]
    return [ui_frame(b"IMG,261224051200,%s,%d,%d,%s"%(uid.encode(),n,len(parts),base64.b64encode(p))) for n,p in enumerate(parts,1) if n not in drop]
def line_bits(frames):
    flag=[0,1,1,1,1,1,1,0];bits=flag*40
    for frame in frames:
        crc=g3ruh.crc16(frame);ones=0
        for bit in np.unpackbits(np.frombuffer(frame+bytes([crc&255,crc>>8]),np.uint8),bitorder="little").tolist():
            bits.append(bit);ones=ones+1 if bit else 0
            if ones==5:bits.append(0);ones=0
        bits+=flag*4
    level=0;history=[0]*17;out=[]
    for bit in bits+flag*20:                      # NRZI, then the x^17+x^12+1 scrambler
        level^=1-bit;sent=level^history[11]^history[16];history=[sent]+history[:-1];out.append(sent)
    return np.array(out)
def iq_signal(frames,deviation=2800,offset=300,noise=.25,lead=.5,tail=.5,seed=1):
    """Interleaved unsigned 8-bit IQ as rtl_tcp delivers it: noise, one GFSK burst, noise."""
    rng=np.random.default_rng(seed);shape=gaussian_filter1d(np.repeat(line_bits(frames)*2.-1,IQ_RATE//9600),6.6)
    burst=np.exp(2j*np.pi*np.cumsum(shape*deviation+offset)/IQ_RATE)
    clean=np.concatenate([np.zeros(int(lead*IQ_RATE)),burst,np.zeros(int(tail*IQ_RATE))])
    iq=40*(clean+noise*(rng.normal(size=len(clean))+1j*rng.normal(size=len(clean))))
    out=np.empty(2*len(iq),np.uint8);out[0::2]=np.clip(np.round(iq.real+127.5),0,255);out[1::2]=np.clip(np.round(iq.imag+127.5),0,255)
    return out.tobytes()
def audio(raw,step=65536):
    pairs=receive.IQPairs();demod=receive.GFSKDemodulator(IQ_RATE,48000,16000)
    return np.concatenate([demod.feed(pairs.feed(raw[i:i+step])) for i in range(0,len(raw),step)])

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        cfg=dict(station.config());cfg["archive"]={"root":str(self.root/"archive"),"latest":str(self.root/"latest")};self.cfg=cfg
        theirs=os.environ.get("MARINA_DECODER");tool=self.root/"decoder.py"
        tool.write_text(Path(theirs).read_text(encoding="utf-8") if theirs else STAND_IN,encoding="utf-8")
        self.patches=[patch.object(m,"config",return_value=cfg) for m in (workers,imgdrop,receive)]+[patch.object(imgdrop,"ensure_tool",return_value=tool)]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def archive(self,frames,state="recorded",**signal):
        a=self.root/"archive/2026-12-24/MARINA_69920_20261224T051130Z";(a/"images").mkdir(parents=True)
        pcm=audio(iq_signal(frames,**signal))
        with wave.open(str(a/"original.wav"),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(pcm.tobytes())
        self.manifest(a,state);return a
    def manifest(self,a,state):
        (a/"manifest.json").write_text(json.dumps({"state":state,"actual_start_utc":"2026-12-24T05:11:30Z","sstv_mode":"IMGDROP","modulation":"GFSK9600","report_url":REPORT,"satellite":"MARINA","norad_id":69920,
            "nominal_frequency_hz":436680000,"station":{"latitude":0.,"longitude":0.,"elevation_m":0.},"archive":str(a),"errors":[]}),encoding="utf-8")
    def state(self,a):return json.loads((a/"decode-state.json").read_text(encoding="utf-8"))
    def alerts(self):
        """Run the real outbox with a fake SMTP server; returns the messages it would have sent."""
        sent=[];secret=self.root/"secret";secret.write_text("x",encoding="utf-8");secret.chmod(0o600)
        class FakeSMTP:
            def __init__(self,*a,**k):pass
            def login(self,*a):pass
            def send_message(self,msg):sent.append(msg)
            def close(self):pass
        (self.root/"data").mkdir(exist_ok=True)
        mail={"enabled":True,"sender":"a@example.invalid","recipient":"b@example.invalid","host":"example.invalid","password_file":str(secret)}
        with patch.object(workers,"HOME",self.root),patch.object(workers,"mail_config",return_value=mail),patch.object(workers.smtplib,"SMTP_SSL",FakeSMTP):
            c=workers.outbox();workers.collect_notifications(c);workers.mail_tick(c);c.close()
        return sent

class Modem(unittest.TestCase):
    def test_frames_survive_noise_offset_and_polarity(self):
        frames=image_frames(picture())[:8]
        for name,options in {"tuned":{},"1 kHz off":{"offset":1000},"negative":{"offset":-800},"narrow":{"deviation":2400},"wide":{"deviation":3500}}.items():
            with self.subTest(name):
                pcm=audio(iq_signal(frames,**options))
                self.assertEqual([f for _,f in g3ruh.decode(pcm,48000)],frames);self.assertEqual([f for _,f in g3ruh.decode(-pcm,48000)],frames)
    def test_block_boundaries_do_not_change_the_audio(self):
        raw=iq_signal(image_frames(picture())[:2]);whole=audio(raw,len(raw));np.testing.assert_array_equal(whole,audio(raw,4099))
    def test_noise_gives_no_frames(self):
        self.assertEqual(g3ruh.decode(np.random.default_rng(3).normal(0,3000,48000*20),48000),[])
    def test_low_audio_rate_is_refused(self):
        with self.assertRaises(ValueError):g3ruh.decode(np.zeros(24000),24000)
        with self.assertRaises(ValueError):receive.GFSKDemodulator(IQ_RATE,24000,20000)

class Decode(Base):
    def test_complete_image_and_alert(self):
        data=picture();a=self.archive(image_frames(data));workers.scan_archive(a)
        state=self.state(a);self.assertNotIn("last_error",state);self.assertEqual(len(state["images"]),1);self.assertTrue(state["images"][0]["complete"])
        self.assertEqual(next((a/"imgdrop").glob("*.jpg")).read_bytes(),data)
        self.assertEqual(len(list((self.root/"latest").iterdir())),1)
        workers.scan_archive(a,final=True);self.assertEqual(len(self.state(a)["images"]),1)
        message=next(m for m in self.alerts() if "image" in m["Subject"]);body=message.get_body().get_content()
        self.assertIn("IMGDROP: image — MARINA",message["Subject"]);self.assertIn(REPORT,body);self.assertIn("Image mode: IMGDROP",body);self.assertNotIn("SSTV mode",body)
        attached=next(message.iter_attachments());self.assertEqual(attached.get_content_type(),"image/png")
        with Image.open(io.BytesIO(attached.get_content())) as got,Image.open(io.BytesIO(data)) as want:np.testing.assert_array_equal(np.asarray(got),np.asarray(want))
    def test_missing_packets_give_one_partial_after_the_pass(self):
        a=self.archive(image_frames(picture(),drop=(9,10)),state="recording",tail=4);workers.scan_archive(a)
        self.assertEqual(self.state(a)["images"],[]);self.manifest(a,"recorded")
        workers.scan_archive(a);workers.scan_archive(a,final=True)
        images=self.state(a)["images"];self.assertEqual(len(images),1);self.assertFalse(images[0]["complete"]);self.assertIn("partial",images[0]["path"])
    def test_repeat_fills_the_gaps(self):
        data=picture();a=self.archive(image_frames(data,drop=(3,4))+image_frames(data,drop=(11,)));workers.scan_archive(a)
        images=self.state(a)["images"];self.assertEqual([i["complete"] for i in images],[True])
    def test_earlier_pass_fills_the_gaps(self):
        data=picture();log=self.root/"archive/2026-12-23/MARINA_69920_earlier/packets.log";log.parent.mkdir(parents=True)
        def heard(source,numbers):log.write_text("".join(imgdrop.packet_line(station.utcnow(),f)+"\n" for n,f in enumerate(image_frames(source),1) if n in numbers),encoding="utf-8")
        a=self.archive(image_frames(data,drop=(5,6)));heard(data,(4,5,6));workers.scan_archive(a)
        images=self.state(a)["images"];self.assertEqual([i["complete"] for i in images],[True]);self.assertEqual(next((a/"imgdrop").glob("*.jpg")).read_bytes(),data)
        message=next(m for m in self.alerts() if "image" in m["Subject"]);self.assertIn("gaps filled from 1 earlier pass",message.get_body().get_content())
        # A different image under the same ID must not be mixed in.
        own=[imgdrop.packet_line(station.utcnow(),f) for f in image_frames(data,drop=(5,6))];total=len(image_frames(data));other=bytearray(data);other[3*128+5]^=1
        heard(bytes(other),(4,5,6));self.assertEqual(imgdrop.other_passes(a,own,"23385",total),([],0))
    def test_partial_png_keeps_the_rows_before_the_gap(self):
        if not os.environ.get("MARINA_DECODER"):self.skipTest("needs the MARINA decoder")
        out=io.BytesIO();Image.effect_noise((120,120),90).save(out,"PNG");lines=[imgdrop.packet_line(station.utcnow(),f) for f in image_frames(out.getvalue(),drop=(60,))]
        item,=imgdrop.reconstruct(lines);got=np.asarray(imgdrop.open_image(item["data"]))[:,:,0];want=np.asarray(Image.open(out))
        np.testing.assert_array_equal(got[:40],want[:40]);self.assertFalse(item["complete"])
        self.assertIsNone(imgdrop.open_image(out.getvalue()[:60]))
    def test_live_scans_match_one_scan(self):
        frames=image_frames(picture());a=self.archive(frames,state="recording",tail=4)
        with wave.open(str(a/"original.wav")) as w:pcm=w.readframes(w.getnframes())
        for seconds in (5.5,11,16.5,99):
            with wave.open(str(a/"original.wav"),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(pcm[:int(seconds*96000)])
            workers.scan_archive(a)
        self.manifest(a,"recorded");workers.scan_archive(a)
        self.assertEqual([p["hex"] for p in self.state(a)["packets"]],[f.hex() for f in frames])
    def test_pass_without_packets_finishes_quietly(self):
        a=self.archive([]);workers.scan_archive(a);state=self.state(a)
        self.assertEqual(state["images"],[]);self.assertIn("finished_duration_seconds",state)
    def test_decoder_download_failure_keeps_packets_and_retries(self):
        a=self.archive(image_frames(picture()))
        with patch.object(imgdrop,"ensure_tool",side_effect=RuntimeError("offline")):workers.scan_archive(a)
        state=self.state(a);self.assertIn("offline",state["last_error"]);self.assertNotIn("finished_duration_seconds",state);self.assertTrue((a/"packets.log").exists())
        workers.scan_archive(a);state=self.state(a);self.assertNotIn("last_error",state);self.assertEqual(len(state["images"]),1)
    def test_imported_satnogs_files(self):
        folder=self.root/"satnogs";folder.mkdir();data=picture();frames=image_frames(data)
        for i,f in enumerate(frames):(folder/f"data_1_{i:04}").write_bytes(f)
        (self.root/"joined.bin").write_bytes(b"".join(frames))
        for source in (folder,self.root/"joined.bin"):
            with self.subTest(source.name):
                archive,state=imgdrop.import_files([source],alert=True);self.assertEqual([i["complete"] for i in state["images"]],[True])
        self.assertTrue(any("(imported)" in m["Subject"] and "image" in m["Subject"] for m in self.alerts()))

class Tool(unittest.TestCase):
    def test_only_the_pinned_decoder_is_accepted(self):
        with tempfile.TemporaryDirectory() as t,patch.object(imgdrop,"HOME",Path(t)),patch.object(imgdrop,"_failed",[-1e9,""]):
            with patch.object(imgdrop,"_download",return_value=b"changed") as get:
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError,"SHA-256"):imgdrop.ensure_tool()
                self.assertEqual(get.call_count,len(imgdrop.URLS))       # waits before asking again
            self.assertFalse(imgdrop.tool_file().exists());imgdrop._failed[0]=-1e9
            with patch.object(imgdrop,"SHA256",hashlib.sha256(b"good").hexdigest()),patch.object(imgdrop,"_download",side_effect=[OSError("busy"),b"good"]) as get:
                imgdrop.ensure_tool();imgdrop.ensure_tool();self.assertEqual(get.call_count,2)

class Station(Base):
    """MARINA in the catalog, the scheduler and the recorder."""
    L1="1 69920U 26156BD  26357.18783005  .00000800  00000-0  83287-4 0  9991"
    L2="2 69920  97.7422 254.8268 0006565 324.9320  35.1467 14.92528662 25186"
    def setUp(self):
        super().setUp();path=self.root/"station.sqlite3"
        source=sqlite3.connect(station.DB_PATH);dest=sqlite3.connect(path);source.backup(dest);source.close();dest.close()
        for m in (station,receive,workers):p=patch.object(m,"DB_PATH",path);p.start();self.patches.append(p)
        self.c=features.connection();self.c.execute("DELETE FROM passes");self.c.execute("DELETE FROM events")
        self.c.execute("INSERT OR REPLACE INTO tle VALUES(69920,'MARINA',?,?,?,'test')",(self.L1,self.L2,station.iso(station.utcnow())));self.c.commit()
    def tearDown(self):self.c.close();super().tearDown()
    def test_quick_select_arms_packet_reception(self):
        with patch.object(features,"fresh",return_value=True):result=features.track(69920,mode="R36")
        row=self.c.execute("SELECT * FROM events").fetchone();self.assertTrue(result["pass_id"])
        self.assertEqual((row["frequency_hz"],row["modulation"],row["sstv_mode"]),(436680000,"GFSK9600","IMGDROP"))
        with self.assertRaises(ValueError):features.reception(25544,"IMGDROP")
        self.assertEqual(features.reception(25544,"PD120"),("PD120","NFM",20000))
    def test_marina_does_not_hide_sstv_announcements(self):
        found=discovery.extract("ISS SSTV 2027-01-01T12:00:00Z to 2027-01-02T12:00:00Z 145.800 MHz PD120, reported by Marina","https://example.org","Test",dt.datetime(2026,12,24,tzinfo=dt.timezone.utc))
        self.assertEqual([f["satellite"] for f in found],["ISS"])
    def test_carthage_passes(self):
        """The five passes listed for 23-25 December (10 degrees and up, Central time)."""
        cfg={"station":{"latitude":36.25107,"longitude":-85.9521,"elevation_m":0.,"radio_horizon_degrees":10.}}
        event={"start_utc":"2026-12-24T04:00:00Z","end_utc":"2026-12-25T17:00:00Z"};tle={"line1":self.L1,"line2":self.L2,"name":"MARINA"}
        central=dt.timezone(dt.timedelta(hours=-6))
        got=[(station.parse_time(p[0]).astimezone(central).strftime("%d %H:%M"),round(p[3])) for p in reliability.predictions(event,tle,cfg)]
        want=[("23 23:12",54),("24 10:00",69),("24 21:47",13),("24 23:21",42),("25 10:08",84)]
        self.assertEqual(len(got),len(want),got)
        for (when,top),(expected,maximum) in zip(got,want):
            minutes=lambda s:int(s[:2])*1440+int(s[3:5])*60+int(s[6:])
            self.assertLessEqual(abs(minutes(when)-minutes(expected)),1,got);self.assertLessEqual(abs(top-maximum),4,got)
    def test_recorder_to_alert(self):
        """IQ on the shared receiver feed -> recorder -> WAV -> packets -> image -> email."""
        data=picture();raw=iq_signal(image_frames(data),lead=1,tail=1);now=station.utcnow();iso=station.iso;s=dt.timedelta(seconds=1)
        event=self.c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,bandwidth_hz,modulation,sstv_mode,source_url,source_checked_utc) VALUES('MARINA',69920,?,?,436680000,16000,'GFSK9600','IMGDROP','test',?)",(iso(now),iso(now+60*s),iso(now))).lastrowid
        length=len(raw)/2/IQ_RATE
        pass_id=self.c.execute("INSERT INTO passes(event_id,aos_utc,tca_utc,los_utc,max_elevation_deg,record_start_utc,record_end_utc,status) VALUES(?,?,?,?,50,?,?,'running')",(event,iso(now),iso(now),iso(now),iso(now),iso(now+(length+1)*s))).lastrowid;self.c.commit()
        ours,theirs=socket.socketpair()
        def feed():
            with theirs:
                hello=theirs.recv(1024);theirs.sendall(b"RTL0"+bytes(8));began=time.monotonic();sent=0;stream=raw+bytes([127,128])*IQ_RATE*4
                self.hello=json.loads(hello)
                try:
                    while sent<len(stream):
                        time.sleep(max(0,began+sent/2/IQ_RATE-time.monotonic()));theirs.sendall(stream[sent:sent+32768]);sent+=32768
                except OSError:pass
        self.cfg["receiver"]=dict(self.cfg["receiver"],shared_stream=True,minimum_free_gib=0.)
        (self.root/"data").mkdir(exist_ok=True);threading.Thread(target=feed,daemon=True).start()
        with patch.object(receive,"HOME",self.root),patch.object(receive,"fresh",return_value=True),patch.object(ps,"stream_connect",return_value=(ours,None)),patch("signal.signal"):
            receive.main(pass_id)
        self.assertEqual(self.hello["frequency_hz"],436680000)
        a=Path(self.c.execute("SELECT archive_path FROM passes WHERE id=?",(pass_id,)).fetchone()[0])
        self.assertEqual(json.loads((a/"manifest.json").read_text(encoding="utf-8"))["report_url"],REPORT)
        workers.scan_archive(a);self.assertEqual(next((a/"imgdrop").glob("*.jpg")).read_bytes(),data)
        self.assertTrue(any("IMGDROP: image — MARINA" in m["Subject"] and REPORT in m.get_body().get_content() for m in self.alerts()))

if __name__=="__main__":unittest.main()
