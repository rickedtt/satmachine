"""Terrestrial reception through existing rtl_fm. No transmit interface."""
import datetime as dt,fcntl,json,os,select,shutil,signal,subprocess,time,wave,sys
from pathlib import Path
import numpy as np
from station import DB_PATH,ROOT,config,db,iso,utcnow,parse_time
from receive import LOCK,atomic_json,write_live
from decoder_registry import resolve
from ham_monitor import due,publish,ring_path
import hashlib
cfg=config();c=db();row=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
if not row:raise RuntimeError("Choose a ham-band preset first")
preset=json.loads(row["payload"])
if preset["kind"]!="terrestrial":raise RuntimeError("Use satellite tracking for a satellite preset")
resolve(preset["mode"])
now=utcnow();end=now+dt.timedelta(seconds=15 if os.environ.get("SSTV_VALIDATION")=="1" else 300)
reserved=c.execute("SELECT min(p.record_start_utc) FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status IN ('scheduled','retry','running') AND p.record_end_utc>?",(iso(now),)).fetchone()[0]
if reserved:end=min(end,parse_time(reserved)-dt.timedelta(seconds=20))
c.close()
if (end-now).total_seconds()<(10 if os.environ.get("SSTV_VALIDATION")=="1" else 30):raise RuntimeError("Satellite reception is due; terrestrial listening refused")
seconds=(end-now).total_seconds()
if shutil.disk_usage(cfg["archive"]["root"]).free<(2*1024**3+seconds*96000):raise RuntimeError("Insufficient recording reserve")
lock=LOCK.open("a");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
name="HAM-"+str(preset["frequency_hz"])+"-"+preset["modulation"]
p=Path(cfg["archive"]["root"])/now.strftime("%Y-%m-%d")/(name+"_"+now.strftime("%Y%m%dT%H%M%SZ"));p.mkdir(parents=True);(p/"images").mkdir()
m={"state":"starting","satellite":"Ham-band "+str(preset["frequency_hz"]/1e6)+" MHz "+preset["modulation"],"norad_id":None,"nominal_frequency_hz":preset["frequency_hz"],"sstv_mode":preset["mode"],"receive_only":True,"terrestrial":True,"test":os.environ.get("SSTV_VALIDATION")=="1","station":cfg["station"],"errors":[],"archive":str(p),"recording_requested_end_utc":iso(end),"receiver":{"software":"rtl_fm","modulation":preset["modulation"],"device_serial":cfg["receiver"]["device_serial"]},"note":"Manual receive-only listening; satellite tracking resumes automatically. No satellite identity/elevation applies."}
atomic_json(p/"manifest.json",m);log=(p/"reception.log").open("a")
modulation={"USB":"usb","LSB":"lsb","NFM":"fm"}[preset["modulation"]];rate=48000 if modulation=="fm" else 24000
gain="0" if cfg["receiver"].get("gain_mode")=="auto" else str(cfg["receiver"]["gain_db"])
args=["rtl_fm","-d",cfg["receiver"]["device_serial"],"-f",str(preset["frequency_hz"]),"-M",modulation,"-s",str(rate),"-r",str(rate),"-g",gain,"-p",str(cfg["receiver"]["ppm"]),"-F","9","-"]
proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=log);stopped=False
def stop(*_):
 global stopped
 stopped=True
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
frames=0;tail=b"";last=0;last_audio=time.monotonic();limit=time.monotonic()+seconds
finalized=False
try:
 with wave.open(str(p/"original.wav"),"wb") as w:
  w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate)
  while not stopped and time.monotonic()<limit:
   if proc.poll() is not None:raise RuntimeError("rtl_fm stopped; inspect reception.log")
   ready,_,_=select.select([proc.stdout],[],[],1)
   if not ready:
    if time.monotonic()-last_audio>5:raise RuntimeError("No receive audio for five seconds")
    continue
   raw=proc.stdout.read1(65536)
   if not raw:raise RuntimeError("Receive stream ended")
   last_audio=time.monotonic();raw=tail+raw;n=len(raw)//2*2;tail=raw[n:];raw=raw[:n];w.writeframes(raw);frames+=n//2
   m.setdefault("actual_start_utc",iso(utcnow()))
   if time.monotonic()-last>=1:
    if shutil.disk_usage(p).free<128*1024**2:raise RuntimeError("Storage emergency reserve reached; partial audio preserved")
    audio=np.frombuffer(raw,dtype="<i2").astype(float)/32768;nfft=min(2048,len(audio));segment=audio[-nfft:];spectrum=20*np.log10(np.maximum(np.abs(np.fft.rfft(segment*np.hanning(nfft)))/nfft,1e-9))
    level=float(20*np.log10(max(float(np.sqrt(np.mean(audio*audio))),1e-9)))
    m.update(state="recording",heartbeat_utc=iso(utcnow()),audio_frames=frames,signal_rms_dbfs=level);atomic_json(p/"manifest.json",m)
    telemetry={"state":"recording","satellite":m["satellite"],"norad_id":None,"updated_utc":iso(utcnow()),"archive":str(p),"nominal_frequency_hz":preset["frequency_hz"],"tuned_frequency_hz":preset["frequency_hz"],"doppler_hz":0,"signal_rms_dbfs":level,"spectrum_dbfs":[float(x) for x in spectrum[::4]],"spectrum_span_hz":rate/2,"spectrum_kind":"Terrestrial audio spectrum","spectrum_audio":True,"terrestrial":True,"gain_control_mode":cfg["receiver"].get("gain_mode"),"automatic_return_utc":None}
    write_live(telemetry)
    last=time.monotonic()
 if not stopped and frames and os.environ.get("SSTV_VALIDATION")!="1":
  m.update(state="recorded",actual_end_utc=iso(utcnow()),audio_duration_seconds=frames/rate,audio_frames=frames)
  atomic_json(p/"manifest.json",m)
  finalized=True
  identity=hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:24]
  data=b"";last_publish=0;last_check=0
  while not stopped:
   clock=time.monotonic()
   if clock-last_check>=2:
    if due(DB_PATH,utcnow()):break
    last_check=clock
   ready,_,_=select.select([proc.stdout],[],[],1)
   if not ready:
    if clock-last_audio>5:raise RuntimeError("Monitor stalled")
    continue
   raw=proc.stdout.read1(65536)
   if not raw:raise RuntimeError("Monitor ended")
   last_audio=clock;raw=tail+raw;n=len(raw)//2*2;tail=raw[n:]
   frames+=n//2;data=(data+raw[:n])[-4*rate:]
   if clock-last_publish>=.2:
    publish(ring_path(),identity,rate,frames,data)
    last_publish=clock
   if clock-last>=1 and len(data)>=4096:
    audio=np.frombuffer(data[-4096:],dtype="<i2").astype(float)/32768
    spectrum=20*np.log10(np.maximum(np.abs(np.fft.rfft(audio*np.hanning(2048)))/2048,1e-9))
    telemetry.update(state="monitoring",updated_utc=iso(utcnow()),spectrum_dbfs=spectrum[::4].tolist(),signal_rms_dbfs=float(20*np.log10(max(np.sqrt(np.mean(audio*audio)),1e-9))))
    write_live(telemetry);last=clock
except Exception as exc:m["errors"].append(str(exc))
finally:
 if proc.poll() is None:
  proc.send_signal(signal.SIGINT)
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.wait()
 proc.stdout.close();log.close()
 if not finalized:m.update(state="partial" if m["errors"] else "recorded",actual_end_utc=iso(utcnow()),audio_duration_seconds=frames/rate,audio_frames=frames,stopped_by_operator=stopped);atomic_json(p/"manifest.json",m)
 write_live({"state":m["state"],"satellite":m["satellite"],"updated_utc":iso(utcnow()),"archive":str(p),"terrestrial":True})
 fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
print(p,flush=True)
