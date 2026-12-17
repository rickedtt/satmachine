#!/usr/bin/env python3
"""Receive-only SoapySDR bridge for receivers other than RTL-SDR (Airspy, HackRF, SDRplay,
LimeSDR, ...). It stands in for the two RTL-SDR tools the station already drives:

  tcp   an rtl_tcp-compatible server: "RTL0" header, unsigned 8-bit IQ, the same 5-byte
        commands (frequency, sample rate, gain mode, gain, ppm), so receive.py and
        continuous.py work unchanged;
  audio an rtl_fm-compatible demodulator: signed 16-bit mono audio on stdout (fm, am, usb, lsb);
  list  JSON list of the devices SoapySDR can see (enumeration only, nothing is opened);
  bias  switch the receiver's Bias-T (antenna power) on or off and exit.

--bias-tee powers an LNA over the antenna coax while receiving, through the driver's own
setting (see BIAS_KEYS); the bridge always switches it off again when it closes the device.

RECEIVE ONLY. Only SOAPY_SDR_RX streams are ever created; no transmit API is called.
Standalone on purpose: it needs only SoapySDR's Python bindings and numpy, so it can run under
the system Python that ships the distribution's SoapySDR bindings (see sdr_devices.py).
"""
import argparse,json,math,os,socket,struct,sys,threading
from fractions import Fraction
from pathlib import Path
import numpy as np

def _bundled_soapy():
    """Windows build: SoapySDR, its modules and DLLs are bundled in <program>/soapy."""
    if not getattr(sys,"frozen",False):return
    base=Path(sys.executable).parent/"soapy"
    if not base.is_dir():return
    sys.path.insert(0,str(base))
    # The SDRplay module needs the user's sdrplay_api.dll: load it only when the API is installed.
    plugins=[str(base/"modules")]+([str(base/"modules-sdrplay")] if _sdrplay_dirs() and (base/"modules-sdrplay").is_dir() else [])
    os.environ.setdefault("SOAPY_SDR_PLUGIN_PATH",os.pathsep.join(plugins))
    # SoapySDR loads its modules with plain LoadLibrary, which ignores add_dll_directory and
    # searches PATH for the modules' own DLLs (airspy.dll, hackrf.dll, libusb, ...).
    os.environ["PATH"]=os.pathsep.join([str(base/"bin"),str(base),*_sdrplay_dirs(),os.environ.get("PATH","")])
    if hasattr(os,"add_dll_directory"):
        for d in (base,base/"bin"):
            if d.is_dir():os.add_dll_directory(str(d))

def _sdrplay_dirs():
    """The SDRplay API's x64 folder, so the SDRplay module finds sdrplay_api.dll (not bundled)."""
    base=None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\SDRplay\Service\API") as k:base=winreg.QueryValueEx(k,"Install_Dir")[0]
    except (ImportError,OSError):pass
    d=Path(base or Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"SDRplay"/"API")/"x64"
    return [str(d)] if d.is_dir() else []

def open_device(sdr,args):
    try:return sdr.Device(args)
    except Exception as exc:
        if "sdrplay" in str(args):
            raise RuntimeError(f"{exc}. SDRplay receivers need the SDRplay API 3.x from sdrplay.com with its service "
                               "running (sdrplay_apiService), and SoapySDRPlay3; `satmachine sdr` shows what is missing") from exc
        raise

def soapy():
    _bundled_soapy()
    import SoapySDR
    return SoapySDR

# ---- device enumeration -------------------------------------------------------
def list_devices(sdr=None):
    sdr=sdr or soapy();out=[]
    for kw in sdr.Device.enumerate():
        d={k:kw[k] for k in kw.keys()} if hasattr(kw,"keys") else dict(kw)
        out.append({k:str(v) for k,v in d.items()})
    return out

# ---- streaming resampler ------------------------------------------------------
def lowpass(ntaps,cutoff):
    """Windowed-sinc low-pass, cutoff as a fraction of the sample rate (0..0.5)."""
    n=np.arange(ntaps)-(ntaps-1)/2
    return (2*cutoff*np.sinc(2*cutoff*n)*np.blackman(ntaps)).astype(np.float32)

class Resampler:
    """Stateful rational (L/M) polyphase resampler for complex blocks of any length."""
    def __init__(self,rate_in,rate_out,bandwidth=None):
        ratio=Fraction(rate_out/rate_in).limit_denominator(2000)
        self.L,self.M=ratio.numerator,ratio.denominator
        cutoff=min(.5/self.L,.5/self.M)*.9
        if bandwidth:cutoff=min(cutoff,bandwidth/2/(rate_in*self.L))
        per=max(8,math.ceil(8/(cutoff*2)/self.L))
        h=lowpass(per*self.L,cutoff)*self.L
        self.taps=per;self.bank=h.reshape(per,self.L).T[:,::-1].copy()   # bank[phase] dots oldest..newest
        self.hist=np.zeros(per-1,np.complex64);self.pos=0                 # pos: next output in upsampled units
    def feed(self,x):
        x=np.concatenate((self.hist,np.asarray(x,np.complex64)))
        avail=len(x)-(self.taps-1)
        if avail<=0:self.hist=x;return np.zeros(0,np.complex64)
        k=np.arange(self.pos,avail*self.L,self.M)
        idx=k//self.L;ph=k%self.L
        win=np.lib.stride_tricks.sliding_window_view(x,self.taps)[idx]
        y=np.einsum("ij,ij->i",win,self.bank[ph]).astype(np.complex64)
        self.pos=(k[-1]+self.M-avail*self.L) if len(k) else self.pos-avail*self.L
        self.hist=x[avail:]
        return y

class Mixer:
    """Shift a block up by `offset` Hz (the device is tuned `offset` above the wanted
    frequency, so the wanted signal sits at -offset), phase-continuous across blocks."""
    def __init__(self,rate,offset):self.step=2*math.pi*offset/rate;self.phase=0.0
    def feed(self,x):
        if not self.step:return x
        n=np.arange(len(x));y=x*np.exp(1j*(self.phase+self.step*n)).astype(np.complex64)
        self.phase=(self.phase+self.step*len(x))%(2*math.pi);return y

def device_rate(dev,sdr,want):
    """A hardware rate well above `want` (room for offset tuning), else the nearest above it."""
    RX=sdr.SOAPY_SDR_RX;cands=set()
    try:cands.update(float(r) for r in dev.listSampleRates(RX,0))
    except Exception:pass
    try:
        for r in dev.getSampleRateRange(RX,0):
            lo,hi=r.minimum(),r.maximum()
            for target in (4*want,want):
                v=min(max(lo,math.ceil(target/want)*want),hi)
                if lo<=v<=hi:cands.add(float(v))
    except Exception:pass
    cands=sorted(c for c in cands if c>=want)
    if not cands:raise RuntimeError(f"receiver has no sample rate at or above {want} S/s")
    good=[c for c in cands if c>=4*want]
    return (good or cands)[0]

# ---- Bias-T (antenna port power) ----------------------------------------------
# SoapySDR setting keys, in order of preference: SoapyRTLSDR and SoapyAirspy "biastee",
# SoapySDRPlay3 "biasT_ctrl", SoapyHackRF "bias_tx" (antenna port power, the same port that
# receives), SoapyBladeRF "biastee_rx". bladeRF's "biastee_tx" powers the TX port: never used.
BIAS_KEYS=("biastee","biasT_ctrl","bias_tx","biastee_rx")

def bias_key(dev):
    """The device's Bias-T setting key, or None when the receiver has none."""
    try:keys=[a.key for a in dev.getSettingInfo()]
    except Exception:return None
    for k in BIAS_KEYS:
        if k in keys:return k
    return None

def set_bias(dev,on,key=None):
    """Write the Bias-T setting; returns the key used, or None when there is none."""
    key=key or bias_key(dev)
    if key:dev.writeSetting(key,"true" if on else "false")
    return key

# ---- the receiver (one RX channel) --------------------------------------------
class Receiver:
    """Opens one device for RX only, tuned `offset` Hz away to keep the DC spike out of band."""
    def __init__(self,args,rate,sdr=None,bandwidth=None,bias_tee=False):
        self.sdr=sdr or soapy();RX=self.sdr.SOAPY_SDR_RX
        self.dev=open_device(self.sdr,args);self.lock=threading.Lock()
        # Set Bias-T either way, so a port left powered by an earlier crash is switched off.
        self.bias_key=bias_key(self.dev)
        if bias_tee and not self.bias_key:raise RuntimeError(f"Bias-T is on, but {args} has no Bias-T setting; turn Bias-T off")
        if self.bias_key:set_bias(self.dev,bias_tee,self.bias_key)
        if bias_tee:print(f"soapy_bridge: Bias-T on ({self.bias_key})",file=sys.stderr,flush=True)
        self.out_rate=int(rate);self.bandwidth=bandwidth;self.freq=None;self.stream=None
        self._configure(self.out_rate)
        self.stream=self.dev.setupStream(RX,self.sdr.SOAPY_SDR_CF32,[0])
        self.buf=np.zeros(max(16384,int(self.hw_rate//50)),np.complex64)
    def _configure(self,rate):
        RX=self.sdr.SOAPY_SDR_RX
        self.hw_rate=device_rate(self.dev,self.sdr,rate);self.dev.setSampleRate(RX,0,self.hw_rate)
        self.offset=rate if self.hw_rate>=3*rate else 0
        self.mixer=Mixer(self.hw_rate,self.offset);self.resampler=Resampler(self.hw_rate,rate,self.bandwidth)
        self.out_rate=rate
        if self.freq is not None:self.tune(self.freq)
    def tune(self,hz):
        self.freq=int(hz);self.dev.setFrequency(self.sdr.SOAPY_SDR_RX,0,float(self.freq+self.offset))
    def set_rate(self,rate):
        with self.lock:
            if int(rate)==self.out_rate:return
            active=self.stream is not None
            if active:self.dev.deactivateStream(self.stream)
            self._configure(int(rate))
            if active:self.dev.activateStream(self.stream)
    def gain_mode(self,auto):
        try:
            if self.dev.hasGainMode(self.sdr.SOAPY_SDR_RX,0):self.dev.setGainMode(self.sdr.SOAPY_SDR_RX,0,bool(auto))
        except Exception:pass
    def gain(self,db):self.dev.setGain(self.sdr.SOAPY_SDR_RX,0,float(db))
    def ppm(self,value):
        try:
            if self.dev.hasFrequencyCorrection(self.sdr.SOAPY_SDR_RX,0):self.dev.setFrequencyCorrection(self.sdr.SOAPY_SDR_RX,0,float(value))
        except Exception:pass
    def start(self):self.dev.activateStream(self.stream)
    def read(self):
        """Next block of complex baseband at the requested rate (may be empty)."""
        with self.lock:
            r=self.dev.readStream(self.stream,[self.buf],len(self.buf),timeoutUs=500000)
            n=r.ret if hasattr(r,"ret") else r[0]
            if n<0:
                if n==getattr(self.sdr,"SOAPY_SDR_TIMEOUT",-1):return np.zeros(0,np.complex64)
                if n==getattr(self.sdr,"SOAPY_SDR_OVERFLOW",-4):return np.zeros(0,np.complex64)
                raise RuntimeError(f"SoapySDR readStream error {n}")
            return self.resampler.feed(self.mixer.feed(self.buf[:n].copy()))
    def bias(self,on):
        if self.bias_key:set_bias(self.dev,on,self.bias_key)
    def close(self):
        try:
            if self.stream is not None:self.dev.deactivateStream(self.stream);self.dev.closeStream(self.stream)
        finally:
            self.stream=None
            try:self.bias(False)
            except Exception:pass

def apply_gain(rx,gain_tenths):
    """rtl_tcp semantics: -g 0 means automatic gain."""
    if gain_tenths<=0:rx.gain_mode(True)
    else:rx.gain_mode(False);rx.gain(gain_tenths/10)

def to_u8(iq):
    out=np.empty(2*len(iq),np.float32);out[0::2]=iq.real;out[1::2]=iq.imag
    return np.clip(np.rint(out*127.5+127.5),0,255).astype(np.uint8).tobytes()

# ---- rtl_tcp-compatible server ------------------------------------------------
def serve_client(conn,rx,stop):
    conn.sendall(b"RTL0"+struct.pack(">II",0,0))
    def commands():
        buf=b""
        try:
            while not stop.is_set():
                part=conn.recv(5-len(buf))
                if not part:break
                buf+=part
                if len(buf)<5:continue
                code,value=struct.unpack(">BI",buf);buf=b""
                handle_command(rx,code,value)
        except OSError:pass
        stop.set()
    t=threading.Thread(target=commands,daemon=True);t.start()
    rx.start()
    try:
        while not stop.is_set():
            iq=rx.read()
            if len(iq):conn.sendall(to_u8(iq))
    except OSError:pass
    finally:
        stop.set()
        try:rx.dev.deactivateStream(rx.stream)
        except Exception:pass

def handle_command(rx,code,value):
    if value&0x80000000:value-=1<<32          # signed, as rtl_tcp sends ppm and gain
    if code==1:rx.tune(value)
    elif code==2:rx.set_rate(value)
    elif code==3:rx.gain_mode(value==0)
    elif code==4:rx.gain(value/10)
    elif code==5:rx.ppm(value)
    elif code==14:rx.bias(bool(value))     # rtl_tcp's SET_BIAS_TEE
    # 8 (RTL digital AGC) and the other RTL2832-specific commands have no SoapySDR meaning.

def run_tcp(a,sdr=None):
    rx=Receiver(a.device,a.s,sdr,bias_tee=a.bias_tee);rx.tune(a.f);rx.ppm(a.P);apply_gain(rx,int(round(a.g*10)))
    srv=socket.socket();srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);srv.bind((a.a,a.p));srv.listen(1)
    print(f"soapy_bridge: {a.device} at {rx.hw_rate:.0f} S/s, serving rtl_tcp protocol on {a.a}:{a.p}",flush=True)
    try:
        while True:
            conn,_=srv.accept()
            with conn:serve_client(conn,rx,threading.Event())
            if a.once:break
    finally:rx.close();srv.close()

# ---- rtl_fm-compatible demodulator -------------------------------------------
class Demodulator:
    def __init__(self,mode,rate):
        self.mode=mode;self.rate=rate;self.prev=np.complex64(1);self.level=1e-3
        if mode in ("usb","lsb"):
            sign=1 if mode=="usb" else -1
            n=np.arange(129)-64
            self.ssb=(lowpass(129,1400/rate)*np.exp(2j*math.pi*sign*1700/rate*n)).astype(np.complex64)
            self.tail=np.zeros(128,np.complex64)
    def feed(self,iq):
        if not len(iq):return np.zeros(0,np.int16)
        if self.mode=="fm":
            ext=np.concatenate(([self.prev],iq));self.prev=iq[-1]
            audio=np.angle(ext[1:]*np.conj(ext[:-1]))/math.pi*16384
        else:
            if self.mode=="am":audio=np.abs(iq);audio=audio-audio.mean()
            else:
                x=np.concatenate((self.tail,iq));self.tail=x[-128:]
                audio=np.convolve(x,self.ssb,mode="valid").real
            peak=float(np.percentile(np.abs(audio),99)) if len(audio) else 0
            self.level=max(self.level*.9+peak*.1,1e-6)        # slow AGC, as rtl_fm's output is unscaled
            audio=audio/self.level*8000
        return np.clip(audio,-32767,32767).astype("<i2")

def run_audio(a,sdr=None,out=None):
    out=out or sys.stdout.buffer
    bandwidth={"fm":a.s*.8,"am":10000,"usb":6000,"lsb":6000}[a.M]
    rx=Receiver(a.device,a.s,sdr,bandwidth,bias_tee=a.bias_tee);rx.tune(a.f);rx.ppm(a.p);apply_gain(rx,int(round(a.g*10)))
    demod=Demodulator(a.M,a.s);rx.start();blocks=0
    try:
        while a.blocks is None or blocks<a.blocks:
            pcm=demod.feed(rx.read())
            if len(pcm):out.write(pcm.tobytes());out.flush()
            blocks+=1
    except (BrokenPipeError,KeyboardInterrupt):pass
    finally:rx.close()

def parser():
    p=argparse.ArgumentParser(prog="soapy_bridge",description=__doc__.split("\n")[0])
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("list")
    t=sub.add_parser("tcp");t.add_argument("--device",required=True);t.add_argument("-a",default="127.0.0.1");t.add_argument("-p",type=int,default=12345)
    t.add_argument("-f",type=int,required=True);t.add_argument("-s",type=int,default=240000);t.add_argument("-g",type=float,default=0);t.add_argument("-P",type=int,default=0)
    t.add_argument("--once",action="store_true")
    u=sub.add_parser("audio");u.add_argument("--device",required=True);u.add_argument("-f",type=int,required=True);u.add_argument("-M",choices=["fm","am","usb","lsb"],default="fm")
    u.add_argument("-s",type=int,default=48000);u.add_argument("-g",type=float,default=0);u.add_argument("-p",type=int,default=0);u.add_argument("--blocks",type=int)
    for x in (t,u):x.add_argument("--bias-tee",action="store_true",help="power the antenna port (LNA) while receiving")
    b=sub.add_parser("bias");b.add_argument("--device",required=True);b.add_argument("state",choices=["on","off"])
    return p

def run_bias(a,sdr=None):
    """Open the device (no stream), set Bias-T, close. 0 = done, 2 = the receiver has none."""
    sdr=sdr or soapy();dev=open_device(sdr,a.device)
    key=set_bias(dev,a.state=="on")
    print(f"soapy_bridge: Bias-T {a.state}" if key else "soapy_bridge: this receiver has no Bias-T setting",flush=True)
    return 0 if key else 2

def main(argv=None):
    a=parser().parse_args(argv)
    if a.cmd=="list":print(json.dumps(list_devices()));return 0
    if a.cmd=="bias":return run_bias(a)
    if a.cmd=="tcp":return run_tcp(a)
    return run_audio(a)

if __name__=="__main__":
    try:sys.exit(main())
    except KeyboardInterrupt:sys.exit(0)
