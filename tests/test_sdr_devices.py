"""Offline tests: SDR receiver detection and the receive-only SoapySDR bridge.

FILE-ONLY: USB enumeration reads a fake sysfs tree and SoapySDR is replaced by an in-memory
fake device that generates a test tone; no SDR is opened and nothing is transmitted.
    PYTHONPATH=src:vendor/sstv python tests/test_sdr_devices.py
"""
import io,math,os,socket,struct,sys,tempfile,threading,types,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
TMP=tempfile.TemporaryDirectory();os.environ["SATMACHINE_HOME"]=TMP.name
REPO=Path(__file__).resolve().parents[1];sys.path[:0]=[str(REPO),str(REPO/"src")]
import sdr_devices as sdr,soapy_bridge as bridge

def fake_usb(root,devices):
    for i,(vid,pid,serial) in enumerate(devices):
        d=root/f"1-{i}";d.mkdir(parents=True)
        (d/"idVendor").write_text(vid+"\n",encoding="utf-8");(d/"idProduct").write_text(pid+"\n",encoding="utf-8")
        if serial:(d/"serial").write_text(serial+"\n",encoding="utf-8")
    return root

class FakeSoapy(types.SimpleNamespace):
    """Just enough of the SoapySDR API. Raises on anything that would transmit."""
    SOAPY_SDR_RX=1;SOAPY_SDR_TX=0;SOAPY_SDR_CF32="CF32";SOAPY_SDR_TIMEOUT=-1;SOAPY_SDR_OVERFLOW=-4
    def __init__(self,rates=(2.5e6,10e6),tone=30000.0,fm_dev=None):
        super().__init__();owner=self;self.devices=[];self.tone=tone;self.fm_dev=fm_dev
        class Device:
            @staticmethod
            def enumerate():return [{"driver":"airspy","label":"AirSpy One [123]","serial":"123"},{"driver":"audio","label":"sound card"}]
            def __init__(dev,args):
                dev.args=args;dev.calls=[];dev.rate=None;dev.freq=0;dev.t=0;owner.devices.append(dev)
            def listSampleRates(dev,d,c):return list(rates)
            def getSampleRateRange(dev,d,c):return []
            def setSampleRate(dev,d,c,r):assert d==owner.SOAPY_SDR_RX;dev.rate=r;dev.calls.append(("rate",r))
            def setFrequency(dev,d,c,f):assert d==owner.SOAPY_SDR_RX;dev.freq=f;dev.calls.append(("freq",f))
            def hasGainMode(dev,d,c):return True
            def setGainMode(dev,d,c,on):dev.calls.append(("agc",on))
            def setGain(dev,d,c,g):assert d==owner.SOAPY_SDR_RX;dev.calls.append(("gain",g))
            def hasFrequencyCorrection(dev,d,c):return True
            def setFrequencyCorrection(dev,d,c,v):dev.calls.append(("ppm",v))
            def setupStream(dev,d,fmt,ch):
                if d!=owner.SOAPY_SDR_RX:raise AssertionError("transmit stream requested")
                return "rx"
            def activateStream(dev,s):dev.calls.append(("on",))
            def deactivateStream(dev,s):dev.calls.append(("off",))
            def closeStream(dev,s):dev.calls.append(("close",))
            def readStream(dev,s,bufs,n,timeoutUs=0):
                # Signal 'tone' Hz above the wanted frequency, the device being tuned offset above it.
                t=(dev.t+np.arange(n))/dev.rate;dev.t+=n
                f=owner.tone-(dev.freq-dev.wanted())
                if owner.fm_dev:x=np.exp(1j*(2*math.pi*f*t+owner.fm_dev/1000*np.sin(2*math.pi*1000*t)))
                else:x=np.exp(2j*math.pi*f*t)
                bufs[0][:n]=(.5*x).astype(np.complex64);return types.SimpleNamespace(ret=n)
            def wanted(dev):return dev.wanted_freq
            def writeStream(dev,*a,**k):raise AssertionError("transmit")
        self.Device=Device

def peak_hz(iq,rate):
    spec=np.abs(np.fft.fftshift(np.fft.fft(iq*np.hanning(len(iq)))))
    return (np.argmax(spec)-len(iq)//2)*rate/len(iq)

class Detection(unittest.TestCase):
    def test_usb_scan_names_receivers(self):
        with tempfile.TemporaryDirectory() as d:
            root=fake_usb(Path(d),[("0bda","2838","00000001"),("1d50","6089","abc"),("1d6b","0002","")])
            found=sdr.usb_devices(root)
        self.assertEqual([(x["driver"],x["serial"]) for x in found],[("rtlsdr","00000001"),("hackrf","abc")])
    def test_auto_keeps_rtlsdr_when_a_dongle_is_present(self):
        cfg={"receiver":{"device_serial":"0"}}
        c=sdr.choose(cfg,[dict(driver="hackrf",label="HackRF One",serial="x",source="usb"),dict(driver="rtlsdr",label="RTL-SDR",serial="",source="usb")])
        self.assertEqual(c["backend"],"rtl")
    def test_auto_with_nothing_found_is_the_old_rtl_default(self):
        c=sdr.choose({"receiver":{"device_serial":"0"}},[])
        self.assertEqual((c["backend"],c["driver"]),("rtl","rtlsdr"))
    def test_auto_picks_other_receiver_via_soapysdr(self):
        c=sdr.choose({"receiver":{"device_serial":"0","sdr_driver":"auto"}},[dict(driver="airspy",label="Airspy R2 / Mini",serial="77",source="usb")])
        self.assertEqual((c["backend"],c["args"]),("soapy","driver=airspy,serial=77"))
    def test_explicit_driver_and_args(self):
        c=sdr.choose({"receiver":{"device_serial":"ABC","sdr_driver":"sdrplay","sdr_args":"antenna=Antenna B"}},[])
        self.assertEqual(c["args"],"driver=sdrplay,serial=ABC,antenna=Antenna B")
        self.assertEqual(sdr.choose({"receiver":{"device_serial":"0","sdr_driver":"rtlsdr"}},[dict(driver="hackrf",label="h",serial="",source="usb")])["backend"],"rtl")
    def test_soapy_listing_merges_without_duplicates_and_drops_sound_cards(self):
        fake=FakeSoapy()
        with patch.object(sdr,"bridge_command",return_value=["x"]),patch.object(sdr.subprocess,"run") as run:
            run.return_value=types.SimpleNamespace(returncode=0,stdout=__import__("json").dumps(bridge.list_devices(fake)))
            found=sdr.detect(usb=lambda:[dict(driver="airspy",label="Airspy R2 / Mini",serial="123",source="usb")])
        self.assertEqual(len(found),1);self.assertEqual(found[0]["source"],"usb+soapysdr")
    def test_rtl_command_is_unchanged(self):
        cfg={"receiver":{"device_serial":"0","gain_mode":"manual","gain_db":28.0,"ppm":1,"iq_sample_rate":240000}}
        with patch.object(sdr.ps,"tool_path",return_value="rtl_tcp"),patch.object(sdr.subprocess,"Popen") as popen:
            sdr.start_iq_server(cfg,437800000,None,choice=dict(backend="rtl"))
        self.assertEqual(popen.call_args[0][0],["rtl_tcp","-a","127.0.0.1","-p","12345","-d","0","-f","437800000","-s","240000","-g","28.0","-P","1"])
        with patch.object(sdr.ps,"tool_path",return_value="rtl_fm"):
            cmd=sdr.audio_command(dict(cfg,receiver=dict(cfg["receiver"],gain_mode="auto")),14230000,"usb",24000,choice=dict(backend="rtl"))
        self.assertEqual(cmd,["rtl_fm","-d","0","-f","14230000","-M","usb","-s","24000","-r","24000","-g","0","-p","1","-F","9","-"])
    def test_soapy_without_bindings_explains(self):
        cfg={"receiver":{"device_serial":"0","gain_mode":"auto","gain_db":0,"ppm":0,"iq_sample_rate":240000}}
        with patch.object(sdr,"bridge_command",return_value=None):
            with self.assertRaisesRegex(RuntimeError,"SoapySDR"):sdr.start_iq_server(cfg,1,None,choice=dict(backend="soapy",label="HackRF",driver="hackrf",args="driver=hackrf"))

class Bridge(unittest.TestCase):
    def receiver(self,fake,rate,freq,**kw):
        rx=bridge.Receiver("driver=airspy",rate,fake,**kw);dev=fake.devices[-1]
        dev.wanted_freq=freq;rx.tune(freq);return rx,dev
    def test_resampler_rational_ratio_keeps_tone_and_rate(self):
        r=bridge.Resampler(2.5e6,240000);t=np.arange(250000)/2.5e6
        x=np.exp(2j*math.pi*20000*t).astype(np.complex64)
        y=np.concatenate([r.feed(x[i:i+7919]) for i in range(0,len(x),7919)])
        self.assertLessEqual(abs(len(y)-24000),2)
        self.assertAlmostEqual(peak_hz(y[2000:],240000),20000,delta=100)
    def test_offset_tuning_returns_signal_to_baseband(self):
        fake=FakeSoapy(tone=30000);rx,dev=self.receiver(fake,240000,437800000)
        self.assertEqual(dev.rate,2.5e6);self.assertEqual(dev.freq,437800000+240000)
        rx.start();iq=np.concatenate([rx.read() for _ in range(6)])
        self.assertAlmostEqual(peak_hz(iq[1000:],240000),30000,delta=150)
        self.assertGreater(np.sqrt(np.mean(np.abs(iq[1000:])**2)),.4)         # in band, not a filtered alias
    def test_rtl_tcp_protocol(self):
        fake=FakeSoapy(tone=10000);rx,dev=self.receiver(fake,240000,100000000)
        a,b=socket.socketpair();stop=threading.Event()
        t=threading.Thread(target=bridge.serve_client,args=(b,rx,stop),daemon=True);t.start()
        self.assertEqual(a.recv(12)[:4],b"RTL0")
        a.sendall(struct.pack(">BI",1,145800000)+struct.pack(">BI",3,1)+struct.pack(">BI",4,280)+struct.pack(">BI",5,(-3)&0xffffffff))
        data=b""
        while len(data)<200000:data+=a.recv(65536)
        stop.set();a.close();t.join(3);b.close()
        self.assertIn(("freq",145800000+240000),dev.calls);self.assertIn(("gain",28.0),dev.calls);self.assertIn(("ppm",-3.0),dev.calls)
        v=np.frombuffer(data[:len(data)//2*2],np.uint8).astype(float)
        self.assertTrue(100<v.mean()<155 and v.max()<=255)
    def test_fm_audio_demodulates_test_tone(self):
        fake=FakeSoapy(tone=0,fm_dev=3000);out=io.BytesIO()
        a=bridge.parser().parse_args(["audio","--device","driver=airspy","-f","145800000","-M","fm","-s","48000","--blocks","40"])
        orig=fake.Device.__init__
        def init(dev,args):orig(dev,args);dev.wanted_freq=145800000
        fake.Device.__init__=init
        bridge.run_audio(a,fake,out)
        pcm=np.frombuffer(out.getvalue(),"<i2").astype(float)
        self.assertGreater(len(pcm),30000)
        self.assertAlmostEqual(abs(peak_hz(pcm[5000:].astype(complex),48000)),1000,delta=50)
    def test_ssb_demodulator_passes_upper_sideband_only(self):
        rate=24000;t=np.arange(rate)/rate
        for mode,f,expect in (("usb",1200,True),("usb",-1200,False),("lsb",-1200,True)):
            d=bridge.Demodulator(mode,rate);d.feed(np.exp(2j*math.pi*f*t[:2000]).astype(np.complex64))
            ref=bridge.Demodulator(mode,rate);ref.level=1.0;d.level=1.0
            pcm=ref.feed((.5*np.exp(2j*math.pi*f*t)).astype(np.complex64)).astype(float)
            self.assertEqual(np.std(pcm[2000:])>500,expect,(mode,f))

if __name__=="__main__":unittest.main(verbosity=1)
