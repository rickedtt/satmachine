"""Terrestrial reception through existing rtl_fm. No transmit interface."""
import datetime as dt,fcntl,json,os,select,shutil,signal,subprocess,time,wave,sys
from pathlib import Path
import numpy as np
from station import DB_PATH,ROOT,config,db,iso,utcnow,parse_time
from receive import LOCK,atomic_json,write_live
from decoder_registry import resolve
from ham_monitor import due,publish,ring_path
import secrets
from ham_record import Recorder,wanted
cfg=config();c=db();row=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
if not row:raise RuntimeError("Choose a ham-band preset first")
preset=json.loads(row["payload"])
if preset["kind"]!="terrestrial":raise RuntimeError("Use satellite tracking for a satellite preset")
resolve(preset["mode"])
c.close()
if due(DB_PATH,utcnow()):raise RuntimeError("Satellite reception due")
identity=secrets.token_hex(12)
lock=LOCK.open("a");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
name="HAM-"+str(preset["frequency_hz"])+"-"+preset["modulation"]
modulation={"USB":"usb","LSB":"lsb","NFM":"fm"}[preset["modulation"]]
rate=48000 if modulation=="fm" else 24000
m=dict(satellite="Ham-band %.3f MHz %s"%(preset["frequency_hz"]/1e6,preset["modulation"]),
       norad_id=None,nominal_frequency_hz=preset["frequency_hz"],sstv_mode=preset["mode"],
       receive_only=True,terrestrial=True,test=False,station=cfg["station"],
       receiver=dict(software="rtl_fm",modulation=preset["modulation"],audio_sample_rate=rate))
recorder=Recorder(Path(cfg["archive"]["root"]),name,m,rate,atomic_json)
gain="0" if cfg["receiver"].get("gain_mode")=="auto" else str(cfg["receiver"]["gain_db"])
args=["rtl_fm","-d",cfg["receiver"]["device_serial"],"-f",str(preset["frequency_hz"]),"-M",modulation,"-s",str(rate),"-r",str(rate),"-g",gain,"-p",str(cfg["receiver"]["ppm"]),"-F","9","-"]
proc=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=None);stopped=False
def stop(*_):
 global stopped
 stopped=True
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
data=b"";frames=0;tail=b"";last=last_publish=last_check=0;last_audio=time.monotonic()
try:
 deadline=time.monotonic()+15 if os.environ.get("SSTV_VALIDATION")=="1" else float("inf")
 while not stopped and time.monotonic()<deadline:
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
  last_audio=clock;raw=tail+raw;n=len(raw)//2*2;tail=raw[n:];raw=raw[:n]
  frames+=n//2;data=(data+raw)[-4*rate:]
  if clock-last_publish>=.2:
   publish(ring_path(),identity,rate,frames,data)
   recorder.switch(wanted(identity),utcnow())
   last_publish=clock
  recorder.write(raw)
  if clock-last>=1 and len(data)>=4096:
   audio=np.frombuffer(data[-4096:],dtype="<i2").astype(float)/32768
   spectrum=20*np.log10(np.maximum(np.abs(np.fft.rfft(audio*np.hanning(2048)))/2048,1e-9))
   recorder.heartbeat(utcnow())
   live=dict(state="recording" if recorder.wav else "monitoring",ham_session=identity,
             terrestrial=True,satellite=m["satellite"],norad_id=None,updated_utc=iso(utcnow()),
             nominal_frequency_hz=preset["frequency_hz"],tuned_frequency_hz=preset["frequency_hz"],
             doppler_hz=0,spectrum_dbfs=spectrum[::4].tolist(),spectrum_span_hz=rate/2,
             spectrum_kind="Terrestrial audio spectrum",spectrum_audio=True,
             gain_control_mode=cfg["receiver"].get("gain_mode"),record_error=recorder.error,
             signal_rms_dbfs=float(20*np.log10(max(np.sqrt(np.mean(audio*audio)),1e-9))))
   if recorder.wav:live["archive"]=str(recorder.folder)
   write_live(live);last=clock
finally:
 if proc.poll() is None:
  proc.send_signal(signal.SIGINT)
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.wait()
 proc.stdout.close()
 recorder.finish(utcnow())
 write_live(dict(state="idle",updated_utc=iso(utcnow())))
 lock.close()
