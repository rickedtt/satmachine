"""Terrestrial reception through existing rtl_fm. No transmit interface.

Selecting another ham preset while listening retunes in place: rtl_fm restarts on the
new frequency while this process keeps the receiver lock, so the tracker is not bounced.
"""
import fcntl,json,os,select,signal,sqlite3,subprocess,time
from pathlib import Path
import numpy as np
from station import DB_PATH,config,db,iso,utcnow
from receive import LOCK,atomic_json,write_live
from decoder_registry import resolve
from ham_monitor import due,publish,ring_path
import secrets
from ham_record import Recorder,wanted

MODULATION={"USB":"usb","LSB":"lsb","NFM":"fm"}

def selected():
    """Current terrestrial preset, or None if missing/satellite/unreadable."""
    try:
        c=db()
        try:row=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
        finally:c.close()
        preset=json.loads(row["payload"]) if row else None
    except (sqlite3.Error,ValueError,TypeError,KeyError):
        return None
    if not preset or preset.get("kind")!="terrestrial" or preset.get("modulation") not in MODULATION:return None
    return preset

def tuning_key(preset):
    return (preset["frequency_hz"],preset["modulation"],preset["mode"])

class Session:
    """One rtl_fm run on one preset. A retune ends this session and starts a new one."""
    def __init__(self,cfg,preset):
        resolve(preset["mode"])
        self.preset=preset;self.identity=secrets.token_hex(12)
        modulation=MODULATION[preset["modulation"]]
        self.rate=48000 if modulation=="fm" else 24000
        name="HAM-"+str(preset["frequency_hz"])+"-"+preset["modulation"]
        self.meta=dict(satellite="Ham-band %.3f MHz %s"%(preset["frequency_hz"]/1e6,preset["modulation"]),
            norad_id=None,nominal_frequency_hz=preset["frequency_hz"],sstv_mode=preset["mode"],
            receive_only=True,terrestrial=True,test=False,station=cfg["station"],
            receiver=dict(software="rtl_fm",modulation=preset["modulation"],audio_sample_rate=self.rate))
        self.recorder=Recorder(Path(cfg["archive"]["root"]),name,self.meta,self.rate,atomic_json)
        gain="0" if cfg["receiver"].get("gain_mode")=="auto" else str(cfg["receiver"]["gain_db"])
        args=["rtl_fm","-d",cfg["receiver"]["device_serial"],"-f",str(preset["frequency_hz"]),"-M",modulation,
              "-s",str(self.rate),"-r",str(self.rate),"-g",gain,"-p",str(cfg["receiver"]["ppm"]),"-F","9","-"]
        self.proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=None)
        self.data=b"";self.frames=0;self.tail=b"";self.last_audio=time.monotonic()
    def close(self):
        proc=self.proc
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        proc.stdout.close()
        self.recorder.finish(utcnow())

def main():
    cfg=config()
    preset=selected()
    if not preset:raise RuntimeError("Choose a ham-band preset first")
    resolve(preset["mode"])
    if due(DB_PATH,utcnow()):raise RuntimeError("Satellite reception due")
    lock=LOCK.open("a");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    stopped=[False]
    def stop(*_):stopped[0]=True
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    s=Session(cfg,preset);last=last_publish=last_check=0
    try:
        deadline=time.monotonic()+15 if os.environ.get("SSTV_VALIDATION")=="1" else float("inf")
        while not stopped[0] and time.monotonic()<deadline:
            clock=time.monotonic()
            if clock-last_check>=2:
                if due(DB_PATH,utcnow()):break
                last_check=clock
                wanted_preset=selected()
                if wanted_preset and tuning_key(wanted_preset)!=tuning_key(s.preset):
                    s.close();s=Session(cfg,wanted_preset);last=last_publish=0
                    continue
            ready,_,_=select.select([s.proc.stdout],[],[],1)
            if not ready:
                if clock-s.last_audio>5:raise RuntimeError("Monitor stalled")
                continue
            raw=s.proc.stdout.read1(65536)
            if not raw:raise RuntimeError("Monitor ended")
            s.last_audio=clock;raw=s.tail+raw;n=len(raw)//2*2;s.tail=raw[n:];raw=raw[:n]
            s.frames+=n//2;s.data=(s.data+raw)[-4*s.rate:]
            if clock-last_publish>=.2:
                publish(ring_path(),s.identity,s.rate,s.frames,s.data)
                s.recorder.switch(wanted(s.identity),utcnow())
                last_publish=clock
            s.recorder.write(raw)
            if clock-last>=1 and len(s.data)>=4096:
                audio=np.frombuffer(s.data[-4096:],dtype="<i2").astype(float)/32768
                spectrum=20*np.log10(np.maximum(np.abs(np.fft.rfft(audio*np.hanning(2048)))/2048,1e-9))
                s.recorder.heartbeat(utcnow())
                p=s.preset
                live=dict(state="recording" if s.recorder.wav else "monitoring",ham_session=s.identity,
                    terrestrial=True,satellite=s.meta["satellite"],norad_id=None,updated_utc=iso(utcnow()),
                    nominal_frequency_hz=p["frequency_hz"],tuned_frequency_hz=p["frequency_hz"],
                    doppler_hz=0,spectrum_dbfs=spectrum[::4].tolist(),spectrum_span_hz=s.rate/2,
                    spectrum_kind="Terrestrial audio spectrum",spectrum_audio=True,
                    gain_control_mode=cfg["receiver"].get("gain_mode"),record_error=s.recorder.error,
                    signal_rms_dbfs=float(20*np.log10(max(np.sqrt(np.mean(audio*audio)),1e-9))))
                if s.recorder.wav:live["archive"]=str(s.recorder.folder)
                write_live(live);last=clock
    finally:
        s.close()
        write_live(dict(state="idle",updated_utc=iso(utcnow())))
        lock.close()

if __name__=="__main__":main()
