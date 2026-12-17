#!/usr/bin/env python3
"""Bounded receive-only 14.230 MHz USB test using existing rtl_fm."""
import sys,fcntl,subprocess,time,select,wave,signal,datetime as dt,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from station import ROOT,config,iso,utcnow
from receive import LOCK,atomic_json,write_live
cfg=config();seconds=int(sys.argv[1]) if len(sys.argv)>1 else 600
lock=LOCK.open("a",encoding="utf-8");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
stamp=utcnow();p=Path(cfg["archive"]["root"])/stamp.strftime("%Y-%m-%d")/("HF-14230-USB_"+stamp.strftime("%Y%m%dT%H%M%SZ"));p.mkdir(parents=True);(p/"images").mkdir()
assert shutil.disk_usage(p).free>2*1024**3+seconds*48000
m={"state":"starting","satellite":"HF 14.230 MHz USB","norad_id":None,"nominal_frequency_hz":14230000,"sstv_mode":"Auto-detect","receive_only":True,"test":False,"station":cfg["station"],"errors":[],"archive":str(p),"recording_requested_end_utc":iso(stamp+dt.timedelta(seconds=seconds)),"receiver":{"software":"rtl_fm","modulation":"USB","device_serial":cfg["receiver"]["device_serial"],"audio_sample_rate":24000},"note":"Temporary terrestrial SSTV reception attempt; no satellite identity or orbital elevation applies"}
atomic_json(p/"manifest.json",m);log=(p/"reception.log").open("w",encoding="utf-8")
proc=subprocess.Popen(["rtl_fm","-d",cfg["receiver"]["device_serial"],"-f","14230000","-M","usb","-s","24000","-r","24000","-g",str(cfg["receiver"]["gain_db"]),"-p",str(cfg["receiver"]["ppm"]),"-F","9","-"],stdout=subprocess.PIPE,stderr=log)
stopped=False
def stop(sig,frame):
 global stopped
 stopped=True
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
frames=0;tail=b"";last=0;deadline=time.monotonic()+seconds;last_audio=time.monotonic()
try:
 with wave.open(str(p/"original.wav"),"wb") as w:
  w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000)
  while time.monotonic()<deadline and not stopped:
   if proc.poll() is not None:raise RuntimeError("rtl_fm exited; inspect reception.log")
   ready,_,_=select.select([proc.stdout],[],[],1)
   if not ready:
    if time.monotonic()-last_audio>5:raise RuntimeError("no receiver audio for five seconds")
    continue
   raw=proc.stdout.read1(65536)
   if not raw:raise RuntimeError("receiver stream closed")
   last_audio=time.monotonic()
   raw=tail+raw;n=len(raw)//2*2;tail=raw[n:];w.writeframes(raw[:n]);frames+=n//2
   if "actual_start_utc" not in m:m["actual_start_utc"]=iso(utcnow())
   if time.monotonic()-last>1:
    m.update(state="recording",audio_frames=frames,heartbeat_utc=iso(utcnow()));atomic_json(p/"manifest.json",m);write_live({"state":"recording","satellite":m["satellite"],"updated_utc":iso(utcnow()),"archive":str(p),"nominal_frequency_hz":14230000,"tuned_frequency_hz":14230000});last=time.monotonic()
 if stopped:raise RuntimeError("temporary reception stopped")
except Exception as e:m["errors"].append(str(e))
finally:
 if proc.poll() is None:
  proc.send_signal(signal.SIGINT)
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.wait()
 proc.stdout.close();log.close()
 m.update(state="partial" if m["errors"] else "recorded",actual_end_utc=iso(utcnow()),audio_duration_seconds=frames/24000,audio_frames=frames);atomic_json(p/"manifest.json",m);write_live({"state":m["state"],"satellite":m["satellite"],"updated_utc":iso(utcnow()),"archive":str(p)})
 fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
print(p,flush=True)
