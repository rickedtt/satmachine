#!/usr/bin/env python3
"""Receive-only SDR capture (RTL-SDR via rtl_tcp, other receivers via SoapySDR). Decoder and mail run in separate services."""
import argparse,csv,datetime as dt,json,os,queue,shutil,signal,socket,struct,subprocess,sys,threading,time,wave
from pathlib import Path
import numpy as np
from scipy.signal import butter,firwin,lfilter,sosfilt,sosfilt_zi
from skyfield.api import EarthSatellite,load,wgs84
from station import ROOT,HOME,DB_PATH,config,iso,parse_time,utcnow
from reliability import fresh
import platform_support as ps
import sdr_devices as sdr
import sqlite3
C_KM_S=299792.458
LOCK=HOME/"data/receiver.lock"

def command(sock,code,value): sock.sendall(struct.pack(">BI",code,value & 0xffffffff))
def configure_gain(sock,receiver):
    mode=receiver.get("gain_mode","manual")
    if mode not in ("auto","manual"):raise ValueError("unknown receiver gain mode")
    # Tuner hardware AGC is distinct from RTL digital AGC. Keep digital AGC off.
    command(sock,8,0)
    command(sock,3,0 if mode=="auto" else 1)
    if mode=="manual":command(sock,4,round(receiver["gain_db"]*10))
    return mode

def range_rate_km_s(sat,observer,ts,when):
    p=(sat-observer).at(ts.from_datetime(when));return float(np.dot(p.position.km,p.velocity.km_per_s)/np.linalg.norm(p.position.km))
def safe_name(s): return "".join(c if c.isalnum() or c in "-_" else "_" for c in s).strip("_")
def atomic_json(path,value):
    tmp=path.with_name(path.name+f".{os.getpid()}.tmp");tmp.write_text(json.dumps(value,indent=2)+"\n",encoding="utf-8");tmp.replace(path)
def write_live(p): atomic_json(HOME/"data/live-status.json",p)
def recv_exact(sock,n):
    out=b""
    while len(out)<n:
        part=sock.recv(n-len(out))
        if not part: raise RuntimeError("RTL stream ended in header")
        out+=part
    return out

class IQPairs:
    """Retain a dangling byte between TCP reads: TCP has no sample boundaries."""
    def __init__(self): self.tail=b""
    def feed(self,raw):
        raw=self.tail+raw; n=len(raw)//2*2;self.tail=raw[n:]
        v=np.frombuffer(raw[:n],dtype=np.uint8).astype(np.float32)
        return (v[0::2]-127.5)+1j*(v[1::2]-127.5)

class FMDemodulator:
    """Stateful channel filtering, FM discrimination, and audio decimation."""
    def __init__(self,sr,arate,bandwidth):
        if sr%arate:raise ValueError("nonintegral decimation")
        self.ratio=sr//arate
        self.channel=butter(5,min(bandwidth/2,sr*.4),fs=sr,output="sos")
        self.cz=np.zeros((len(self.channel),2),dtype=np.complex128)
        self.band=butter(5,[250,3500],btype="bandpass",fs=sr,output="sos")
        self.bz=sosfilt_zi(self.band)*0
        self.previous=np.complex64(1);self.phase_count=0
    def feed(self,iq):
        iq,self.cz=sosfilt(self.channel,iq,zi=self.cz)
        extended=np.concatenate(([self.previous],iq));self.previous=iq[-1]
        phase=np.angle(extended[1:]*np.conj(extended[:-1]))
        filtered,self.bz=sosfilt(self.band,phase,zi=self.bz)
        audio=filtered[(-self.phase_count)%self.ratio::self.ratio]
        self.phase_count=(self.phase_count+len(filtered))%self.ratio
        return np.clip(audio*100000,-32767,32767).astype("<i2")

class GFSKDemodulator:
    """Flat FM discriminator for 9,600 baud packets: linear phase, no voice band-pass or de-emphasis.

    The audio keeps the bits (and the tuning offset) for g3ruh.decode; +/-12 kHz is full scale."""
    def __init__(self,sr,arate,bandwidth):
        if sr%arate:raise ValueError("nonintegral decimation")
        if arate<38400:raise ValueError("9,600 baud needs audio_sample_rate of 38400 or more (48000 is the default)")
        self.ratio=sr//arate;taps=int(sr/2500)|1
        self.channel=firwin(taps,min(bandwidth/2,sr*.4),fs=sr);self.cz=np.zeros(taps-1,dtype=np.complex128)
        self.low=firwin(taps,9000,fs=sr);self.lz=np.zeros(taps-1)
        self.previous=np.complex64(1);self.phase_count=0;self.gain=sr/(2*np.pi)/12000*32767
    def feed(self,iq):
        iq,self.cz=lfilter(self.channel,1,iq,zi=self.cz)
        extended=np.concatenate(([self.previous],iq));self.previous=iq[-1]
        flat,self.lz=lfilter(self.low,1,np.angle(extended[1:]*np.conj(extended[:-1])),zi=self.lz)
        audio=flat[(-self.phase_count)%self.ratio::self.ratio]
        self.phase_count=(self.phase_count+len(flat))%self.ratio
        return np.clip(audio*self.gain,-32767,32767).astype("<i2")

DEMODULATORS={"NFM":FMDemodulator,"GFSK9600":GFSKDemodulator}

def main(pass_id,simulate_seconds=None):
    cfg=config();shared=cfg["receiver"].get("shared_stream",False);c=sqlite3.connect(DB_PATH,timeout=15);c.row_factory=sqlite3.Row
    row=c.execute("SELECT p.*,e.satellite,e.norad_id,e.frequency_hz,e.modulation,e.bandwidth_hz,e.sstv_mode,e.cadence_seconds,e.source_url,e.source_title,e.notes,e.start_utc event_start_utc,e.end_utc event_end_utc FROM passes p JOIN events e ON e.id=p.event_id WHERE p.id=?",(pass_id,)).fetchone()
    if not row: raise RuntimeError("unknown pass")
    tle=c.execute("SELECT * FROM tle WHERE norad_id=?",(row["norad_id"],)).fetchone()
    if not fresh(tle): raise RuntimeError("missing or stale orbital epoch/download")
    if row["modulation"] not in DEMODULATORS: raise RuntimeError("unsupported modulation; refusing wrong demodulator")
    start=utcnow() if simulate_seconds else parse_time(row["record_start_utc"])
    end=start+dt.timedelta(seconds=simulate_seconds) if simulate_seconds else parse_time(row["record_end_utc"])
    if end<=utcnow(): raise RuntimeError("recording window ended")
    ar=Path(cfg["archive"]["root"]); ar.mkdir(parents=True,exist_ok=True)
    needed=(end-utcnow()).total_seconds()*cfg["receiver"]["audio_sample_rate"]*2
    from pass_audio import saving,source,check_capacity
    save=saving(ROOT)
    check_capacity(ar,needed,cfg["receiver"]["minimum_free_gib"]*1024**3,save)
    lock=(HOME/"data/recording.lock" if shared else LOCK).open("a",encoding="utf-8");ps.lock(lock,blocking=False)
    archive=ar/start.strftime("%Y-%m-%d")/f"{safe_name(row['satellite'])}_{row['norad_id']}_{start.strftime('%Y%m%dT%H%M%SZ')}"
    if archive.exists(): archive=archive.with_name(archive.name+"_"+utcnow().strftime("%H%M%S%f"))
    archive.mkdir(parents=True,exist_ok=False);(archive/"images").mkdir()
    m={"state":"starting","archive":str(archive),"receive_only":True,"pass_id":pass_id,"satellite":row["satellite"],"norad_id":row["norad_id"],"nominal_frequency_hz":row["frequency_hz"],"sstv_mode":row["sstv_mode"],"image_interval_seconds":row["cadence_seconds"],"predicted_aos_utc":row["aos_utc"],"predicted_los_utc":row["los_utc"],"max_elevation_degrees":row["max_elevation_deg"],"recording_requested_start_utc":iso(start),"recording_requested_end_utc":iso(end),"receiver":cfg["receiver"],"station":cfg["station"],"event_notes":row["notes"],"event_sources":[{"url":row["source_url"],"title":row["source_title"]}],"errors":[],"test":bool(simulate_seconds or "TEST" in row["satellite"]),"audio_frames":0}
    m["save_pass_audio"]=save
    if row["modulation"]!="NFM":
        m["modulation"]=row["modulation"]
        m["report_url"]=next((s.get("report_url") for s in cfg["satellites"] if int(s["norad_id"])==row["norad_id"]),None)
    if not save:
        m.update(original_audio_available=False,recording_status="Audio saving off · live decoding only")
    wavpath=source(archive,m)
    atomic_json(archive/"manifest.json",m)
    (archive/"orbital-elements.txt").write_text(f"{tle['name']}\n{tle['line1']}\n{tle['line2']}\n",encoding="utf-8")
    atomic_json(archive/"event-sources.json",m["event_sources"]);atomic_json(archive/"receiver-settings.json",cfg["receiver"])
    c.execute("UPDATE passes SET archive_path=? WHERE id=?",(str(archive),pass_id));c.commit()
    ts=load.timescale(builtin=True);site=cfg["station"];observer=wgs84.latlon(site["latitude"],site["longitude"],elevation_m=site["elevation_m"]);sat=EarthSatellite(tle["line1"],tle["line2"],tle["name"],ts);nominal=int(row["frequency_hz"])
    rtl=sock=log=tuning_file=choice=None;stop=threading.Event();last_live={};error=None
    def interrupted(signum,frame): stop.set()
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        initial=round(nominal*(1-range_rate_km_s(sat,observer,ts,utcnow())/C_KM_S))
        if shared:
            log=(archive/"reception.log").open("a",encoding="utf-8")
            log.write("Recording continuous tracker feed; hardware/Doppler remain owned by satellite-sstv-tracker.service\n");log.flush()
            sock,token=ps.stream_connect(HOME/"data/receiver-stream.sock")
            hello={"pass_id":pass_id,"norad_id":row["norad_id"],"frequency_hz":nominal}
            if token:hello["token"]=token
            sock.sendall((json.dumps(hello)+"\n").encode())
            if not recv_exact(sock,12).startswith(b"RTL0"):raise RuntimeError("shared receiver header invalid")
            gain_mode=cfg["receiver"].get("gain_mode","manual");m["gain_control_mode"]=gain_mode;m["rtl_digital_agc"]=False;m["continuous_receiver_feed"]=True
        else:
            # An occupied port must not attach this pass to someone else's stream.
            probe=socket.socket()
            try:
                probe.bind(("127.0.0.1",12345))
            finally: probe.close()
            initial=round(nominal*(1-range_rate_km_s(sat,observer,ts,utcnow())/C_KM_S))
            log=(archive/"reception.log").open("a",encoding="utf-8")
            choice=sdr.choose(cfg);m["receiver_device"]=choice["label"];m["receiver_backend"]=choice["backend"]
            rtl=sdr.start_iq_server(cfg,initial,log,choice=choice)
            deadline=time.monotonic()+8
            while True:
                if rtl.poll() is not None: raise RuntimeError("receiver (rtl_tcp or SoapySDR bridge) exited during startup")
                try: sock=socket.create_connection(("127.0.0.1",12345),timeout=2);break
                except OSError:
                    if time.monotonic()>deadline: raise RuntimeError("RTL connection timeout")
                    time.sleep(.1)
            if not recv_exact(sock,12).startswith(b"RTL0"): raise RuntimeError("invalid RTL header")
            command(sock,1,initial);command(sock,2,cfg["receiver"]["iq_sample_rate"]);gain_mode=configure_gain(sock,cfg["receiver"]);command(sock,5,cfg["receiver"]["ppm"]);m["gain_control_mode"]=gain_mode;m["rtl_digital_agc"]=False
        sock.settimeout(2);q=queue.Queue(maxsize=128)
        def reader():
            try:
                while not stop.is_set():
                    b=sock.recv(65536)
                    if not b: raise RuntimeError("RTL stream ended")
                    try: q.put(b,timeout=.5)
                    except queue.Full: raise RuntimeError("IQ processing overrun")
            except Exception as exc:
                try:q.put(exc,timeout=2)
                except queue.Full: stop.set()
        thread=threading.Thread(target=reader,daemon=True);thread.start()
        sr=cfg["receiver"]["iq_sample_rate"];arate=cfg["receiver"]["audio_sample_rate"]
        demod=DEMODULATORS[row["modulation"]](sr,arate,row["bandwidth_hz"])
        pairs=IQPairs();last_tune=last_check=0;frames=0;started_mono=time.monotonic()
        tuning_file=(archive/"tuning.csv").open("w",newline="",encoding="utf-8");tuning=csv.writer(tuning_file);tuning.writerow(["utc","range_rate_km_s","doppler_hz","tuned_frequency_hz","elevation_deg","signal_rms_dbfs","gain_control_mode"])
        m.update(state="recording",actual_start_utc=iso(utcnow()));atomic_json(archive/"manifest.json",m)
        with wave.open(str(wavpath),"wb") as wav:
            wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(arate)
            while utcnow()<end and not stop.is_set():
                try: raw=q.get(timeout=3)
                except queue.Empty: raise RuntimeError("no IQ data for 3 seconds")
                if isinstance(raw,Exception): raise raw
                iq=pairs.feed(raw)
                if not len(iq): continue
                level=float(20*np.log10(max(float(np.sqrt(np.mean(np.abs(iq)**2)))/127.5,1e-9)))
                pcm=demod.feed(iq);wav.writeframes(pcm.tobytes());frames+=len(pcm)
                mono=time.monotonic()
                if mono-last_tune>=1:
                    now=utcnow();rr=range_rate_km_s(sat,observer,ts,now);tuned=round(nominal*(1-rr/C_KM_S));
                    if not shared:command(sock,1,tuned)
                    elevation=float((sat-observer).at(ts.from_datetime(now)).altaz()[0].degrees)
                    tuning.writerow([iso(now),rr,tuned-nominal,tuned,elevation,level,gain_mode]);tuning_file.flush()
                    m.update(audio_frames=frames,signal_rms_dbfs=level,current_elevation_degrees=elevation,heartbeat_utc=iso(now));atomic_json(archive/"manifest.json",m)
                    spectrum=20*np.log10(np.maximum(np.abs(np.fft.fftshift(np.fft.fft(iq[-2048:],n=512)))/(127.5*512),1e-9))
                    last_live={"save_pass_audio":save,"state":"recording","updated_utc":iso(now),"satellite":row["satellite"],"pass_id":pass_id,"archive":str(archive),"nominal_frequency_hz":nominal,"tuned_frequency_hz":tuned,"doppler_hz":tuned-nominal,"elevation_degrees":elevation,"signal_rms_dbfs":level,"gain_control_mode":gain_mode,"spectrum_dbfs":[float(v) for v in spectrum[::4]]}
                    write_live(last_live);last_tune=mono
                if mono-last_check>=5:
                    if shutil.disk_usage(archive).free < 128*1024**2: raise RuntimeError("emergency low disk reserve; partial recording preserved")
                    last_check=mono
            if stop.is_set(): raise RuntimeError("recording interrupted")
        m["audio_frames"]=frames;m["audio_duration_seconds"]=frames/arate;m["capture_wall_seconds"]=time.monotonic()-started_mono
        if abs(m["audio_duration_seconds"]-m["capture_wall_seconds"])>2: raise RuntimeError("audio duration differs from capture clock by more than 2 seconds")
    except Exception as exc:
        error=exc;m["errors"].append(str(exc))
    finally:
        capture_end=iso(utcnow())
        stop.set()
        if sock:
            try: sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            sock.close()
        ps.stop_child(rtl)
        if choice is not None:sdr.release(cfg,choice,log)     # Bias-T off once the receiver has stopped
        if log:log.close()
        if tuning_file:tuning_file.close()
        if wavpath.exists():
            try:
                with wave.open(str(wavpath)) as w:m["audio_frames"]=w.getnframes();m["audio_duration_seconds"]=w.getnframes()/w.getframerate()
            except Exception as exc:m["errors"].append("WAV validation: "+str(exc))
        m.update(actual_end_utc=capture_end,finalized_utc=iso(utcnow()),state="partial" if error else "recorded");atomic_json(archive/"manifest.json",m)
        last_live.update(state=m["state"],updated_utc=iso(utcnow()),satellite=row["satellite"],pass_id=pass_id,archive=str(archive));write_live(last_live)
        c.execute("UPDATE passes SET status=?,archive_path=? WHERE id=?",("retry" if error and utcnow()<end else "failed" if error else "recorded",str(archive),pass_id));c.commit();c.close()
        ps.unlock(lock);lock.close()
    print(archive,flush=True)
    if error: raise error

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--pass-id",type=int,required=True);p.add_argument("--simulate-seconds",type=int);a=p.parse_args();main(a.pass_id,a.simulate_seconds)
