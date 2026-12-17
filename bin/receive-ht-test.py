#!/usr/bin/env python3
"""Bounded receive-only HT diagnostic; uses the production receiver demodulator."""
import sys,datetime as dt,fcntl,json,os,signal,socket,subprocess,time,wave,sqlite3,csv
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from station import ROOT,config,iso,utcnow
from receive import LOCK,IQPairs,FMDemodulator,recv_exact,configure_gain,command,atomic_json,write_live
cfg=config();cfg["receiver"]=dict(cfg["receiver"],gain_mode="manual",gain_db=0.0);frequency=449500000;duration=600
c=sqlite3.connect("file:"+str(ROOT/"data/station.sqlite3")+"?mode=ro",uri=True)
r=c.execute("SELECT min(p.record_start_utc) FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status='scheduled' AND p.record_end_utc>?",(iso(utcnow()),)).fetchone();c.close()
if r and r[0]:
 due=dt.datetime.fromisoformat(r[0].replace("Z","+00:00"));duration=min(duration,int((due-utcnow()).total_seconds())-15)
if duration<30:raise RuntimeError("Upcoming satellite recording takes priority; test not started")
lock=LOCK.open("a",encoding="utf-8");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
now=utcnow();p=Path(cfg["archive"]["root"])/now.strftime("%Y-%m-%d")/("HT-449500-TEST_"+now.strftime("%Y%m%dT%H%M%SZ"));p.mkdir(parents=True);(p/"images").mkdir()
m={"state":"starting","test":True,"display_test_images":True,"receive_only":True,"satellite":"HT TEST 449.500 MHz FM","norad_id":None,"nominal_frequency_hz":frequency,"sstv_mode":"Voice test","modulation":"NFM","receiver":cfg["receiver"],"station":cfg["station"],"archive":str(p),"recording_requested_end_utc":iso(now+dt.timedelta(seconds=duration)),"errors":[]}
atomic_json(p/"manifest.json",m);rtl=sock=log=metrics=None;stopped=False;frames=0
def stop(sig,frame):
 global stopped
 stopped=True
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
try:
 probe=socket.socket()
 try:probe.bind(("127.0.0.1",12345))
 finally:probe.close()
 log=(p/"reception.log").open("w",encoding="utf-8")
 rtl=subprocess.Popen(["rtl_tcp","-a","127.0.0.1","-p","12345","-d",cfg["receiver"]["device_serial"],"-f",str(frequency),"-s","240000","-g","0","-P",str(cfg["receiver"]["ppm"])],stdout=log,stderr=subprocess.STDOUT)
 deadline=time.monotonic()+8
 while True:
  if rtl.poll() is not None:raise RuntimeError("rtl_tcp failed")
  try:sock=socket.create_connection(("127.0.0.1",12345),timeout=2);break
  except OSError:
   if time.monotonic()>deadline:raise RuntimeError("RTL startup timeout")
   time.sleep(.1)
 if not recv_exact(sock,12).startswith(b"RTL0"):raise RuntimeError("invalid RTL header")
 command(sock,1,frequency);command(sock,2,240000);configure_gain(sock,cfg["receiver"]);command(sock,5,cfg["receiver"]["ppm"])
 sock.settimeout(2);pairs=IQPairs();demod=FMDemodulator(240000,48000,20000);last=0;deadline=time.monotonic()+duration
 metrics=(p/"signal.csv").open("w",newline="",encoding="utf-8");writer=csv.writer(metrics);writer.writerow(["utc","iq_rms_dbfs","peak_offset_hz","peak_dbfs","audio_rms_dbfs","iq_clip_fraction","audio_clip_fraction"])
 m.update(state="recording",actual_start_utc=iso(utcnow()),gain_control_mode="manual 0 dB (local HT test only)");atomic_json(p/"manifest.json",m)
 with wave.open(str(p/"original.wav"),"wb") as w:
  w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
  while time.monotonic()<deadline and not stopped:
   raw=sock.recv(65536)
   if not raw:raise RuntimeError("RTL stream ended")
   iq=pairs.feed(raw)
   if not len(iq):continue
   pcm=demod.feed(iq);w.writeframes(pcm.tobytes());frames+=len(pcm)
   if time.monotonic()-last>=1:
    last=time.monotonic();now=utcnow();n=min(4096,len(iq));spec=20*np.log10(np.maximum(np.abs(np.fft.fftshift(np.fft.fft(iq[-n:]*np.hanning(n))))/(127.5*n),1e-9));freqs=np.fft.fftshift(np.fft.fftfreq(n,1/240000))
    # Downsample the spectrum by taking maxima, so narrow carriers remain visible.
    bins=[float(np.max(x)) for x in np.array_split(spec,256)]
    rms=float(20*np.log10(max(float(np.sqrt(np.mean(np.abs(iq)**2)))/127.5,1e-9)));audio_rms=float(20*np.log10(max(float(np.sqrt(np.mean((pcm.astype(float)/32768)**2))),1e-9)));peak=int(np.argmax(spec))
    writer.writerow([iso(now),rms,float(freqs[peak]),float(spec[peak]),audio_rms,float(np.mean((np.abs(iq.real)>126)|(np.abs(iq.imag)>126))),float(np.mean(np.abs(pcm.astype(float))>=32767))]);metrics.flush()
    m.update(audio_frames=frames,heartbeat_utc=iso(now),signal_rms_dbfs=rms);atomic_json(p/"manifest.json",m)
    write_live({"state":"recording","satellite":m["satellite"],"updated_utc":iso(now),"archive":str(p),"nominal_frequency_hz":frequency,"tuned_frequency_hz":frequency,"doppler_hz":0,"signal_rms_dbfs":rms,"gain_control_mode":"manual 0 dB (local HT test only)","spectrum_dbfs":bins,"spectrum_span_hz":240000,"spectrum_kind":"Live RF spectrum — 449.500 MHz FM test"})
except Exception as exc:m["errors"].append(str(exc))
finally:
 if sock:sock.close()
 if rtl and rtl.poll() is None:
  rtl.send_signal(signal.SIGINT)
  try:rtl.wait(timeout=5)
  except subprocess.TimeoutExpired:rtl.kill();rtl.wait()
 if log:log.close()
 if metrics:metrics.close()
 m.update(state="partial" if m["errors"] or stopped else "recorded",actual_end_utc=iso(utcnow()),audio_frames=frames,audio_duration_seconds=frames/48000);atomic_json(p/"manifest.json",m)
 write_live({"state":m["state"],"satellite":m["satellite"],"updated_utc":iso(utcnow()),"archive":str(p)})
 fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
print(p,flush=True)
