#!/usr/bin/env python3
"""Continuous receive-only orbital tracking with a local recording feed."""
import datetime as dt,fcntl,json,os,queue,signal,socket,sqlite3,subprocess,threading,time
from pathlib import Path
import numpy as np
from skyfield.api import load,EarthSatellite,wgs84
from station import ROOT,DB_PATH,config,iso,utcnow,parse_time
from receive import LOCK,IQPairs,command,configure_gain,recv_exact,range_rate_km_s,atomic_json,write_live,C_KM_S
from reliability import fresh

STREAM_PATH=ROOT/"data/receiver-stream.sock"
STOP=threading.Event()

def align_iq_bytes(tail,raw):
    raw=tail+raw;n=len(raw)//2*2
    return raw[:n],raw[n:]

class Client:
    def __init__(self,sock,pass_id):
        self.sock=sock;self.pass_id=pass_id;self.q=queue.Queue(maxsize=32);self.closed=threading.Event()
    def close(self):
        self.closed.set()
        try:self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        self.sock.close()

class Bridge:
    def __init__(self):
        self.guard=threading.Lock();self.clients=[];self.target=None;self.listener=None
    def active(self):
        with self.guard:return [x for x in self.clients if not x.closed.is_set()]
    def fanout(self,raw):
        for client in self.active():
            try:client.q.put_nowait(raw)
            except queue.Full:
                print("recording feed overrun; closing client",client.pass_id,flush=True);client.close()
        with self.guard:self.clients=[x for x in self.clients if not x.closed.is_set()]
    def handle(self,sock):
        client=None
        try:
            sock.settimeout(4);request=b""
            while b"\n" not in request:
                part=sock.recv(1024-len(request))
                if not part or len(request)+len(part)>=1024:raise ValueError("invalid recording handshake")
                request+=part
            req=json.loads(request.split(b"\n",1)[0]);pass_id=int(req["pass_id"])
            c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True);c.row_factory=sqlite3.Row
            row=c.execute("SELECT p.*,e.norad_id,e.frequency_hz,e.status event_status FROM passes p JOIN events e ON e.id=p.event_id WHERE p.id=?",(pass_id,)).fetchone();c.close()
            if not row or row["status"]!="running" or row["event_status"]!="active" or parse_time(row["record_end_utc"])<=utcnow():raise ValueError("pass not armed/running")
            desired=(int(row["norad_id"]),int(row["frequency_hz"]))
            if desired!=(int(req["norad_id"]),int(req["frequency_hz"])):raise ValueError("pass target mismatch")
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and not STOP.is_set():
                with self.guard:ready=self.target==desired
                if ready:break
                time.sleep(.05)
            else:raise RuntimeError("tracker did not select recording target")
            sock.sendall(b"RTL0"+bytes(8));client=Client(sock,pass_id)
            with self.guard:
                if any(not x.closed.is_set() for x in self.clients):raise RuntimeError("another recorder already owns feed")
                self.clients.append(client)
            sock.settimeout(2)
            while not STOP.is_set() and not client.closed.is_set():
                try:raw=client.q.get(timeout=1)
                except queue.Empty:continue
                sock.sendall(raw)
        except Exception as exc:
            print("recording client closed:",type(exc).__name__,str(exc),flush=True)
        finally:
            if client:client.close()
            else:sock.close()
    def serve(self):
        # Safe only while the global receiver lock is held by this process.
        if STREAM_PATH.exists():STREAM_PATH.unlink()
        self.listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.listener.bind(str(STREAM_PATH));os.chmod(STREAM_PATH,0o600);self.listener.listen(2);self.listener.settimeout(1)
        while not STOP.is_set():
            try:sock,_=self.listener.accept()
            except socket.timeout:continue
            except OSError:break
            threading.Thread(target=self.handle,args=(sock,),daemon=True).start()
    def close(self):
        for c in self.active():c.close()
        if self.listener:self.listener.close()
        if STREAM_PATH.exists():STREAM_PATH.unlink()

def select_target(c,cfg,now):
    row=c.execute("SELECT e.norad_id,e.frequency_hz,e.satellite FROM passes p JOIN events e ON e.id=p.event_id WHERE p.status='running' AND e.status='active' AND p.record_end_utc>? ORDER BY p.max_elevation_deg DESC LIMIT 1",(iso(now),)).fetchone()
    if row:return int(row["norad_id"]),int(row["frequency_hz"]),row["satellite"]
    try:
        selected=c.execute("SELECT norad_id,frequency_hz,satellite FROM receiver_control WHERE id=1").fetchone()
    except sqlite3.OperationalError:selected=None
    if selected:return int(selected["norad_id"]),int(selected["frequency_hz"]),selected["satellite"]
    norad=int(cfg["receiver"].get("continuous_norad_id",57172))
    sat=next(s for s in cfg["satellites"] if int(s["norad_id"])==norad)
    return norad,int(sat["frequency_hz"]),sat["name"]

def main():
    cfg=config();lock=LOCK.open("a");fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    lock.write("continuous tracker pid="+str(os.getpid())+"\n");lock.flush()
    bridge=Bridge();rtl=sock=log=None
    signal.signal(signal.SIGTERM,lambda *a:STOP.set());signal.signal(signal.SIGINT,lambda *a:STOP.set())
    c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True,timeout=15);c.row_factory=sqlite3.Row
    ts=load.timescale(builtin=True);site=cfg["station"];observer=wgs84.latlon(site["latitude"],site["longitude"],elevation_m=site["elevation_m"])
    try:
        norad,nominal,name=select_target(c,cfg,utcnow())
        log=(ROOT/"data/radio.log").open("a")
        # Existing rtl_tcp is the sole hardware driver. Never transmit.
        rtl=subprocess.Popen(["rtl_tcp","-a","127.0.0.1","-p","12345","-d",cfg["receiver"]["device_serial"],"-f",str(nominal),"-s",str(cfg["receiver"]["iq_sample_rate"]),"-g","0" if cfg["receiver"].get("gain_mode")=="auto" else str(cfg["receiver"]["gain_db"]),"-P",str(cfg["receiver"]["ppm"])],stdout=log,stderr=subprocess.STDOUT)
        deadline=time.monotonic()+8
        while True:
            if rtl.poll() is not None:raise RuntimeError("rtl_tcp failed at startup")
            try:sock=socket.create_connection(("127.0.0.1",12345),timeout=2);break
            except OSError:
                if time.monotonic()>deadline:raise RuntimeError("RTL startup timeout")
                time.sleep(.1)
        if not recv_exact(sock,12).startswith(b"RTL0"):raise RuntimeError("RTL header invalid")
        command(sock,2,cfg["receiver"]["iq_sample_rate"]);configure_gain(sock,cfg["receiver"]);command(sock,5,cfg["receiver"]["ppm"])
        sock.settimeout(2)
        threading.Thread(target=bridge.serve,daemon=True).start()
        pairs=IQPairs();byte_tail=b"";last=0;identity=None;sat=None;telemetry=None;last_persist=0
        while not STOP.is_set():
            raw=sock.recv(65536)
            if not raw:raise RuntimeError("RTL stream ended")
            raw,byte_tail=align_iq_bytes(byte_tail,raw)
            if not raw:continue
            iq=pairs.feed(raw)
            if not len(iq):continue
            now_mono=time.monotonic()
            if now_mono-last>=1:
                now=utcnow();norad,nominal,name=select_target(c,cfg,now)
                tle=c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()
                if not fresh(tle):raise RuntimeError("orbit missing/stale; cannot safely track")
                current=(norad,tle["fetched_utc"],nominal)
                if current!=identity:
                    sat=EarthSatellite(tle["line1"],tle["line2"],tle["name"],ts);identity=current
                rr=range_rate_km_s(sat,observer,ts,now);tuned=round(nominal*(1-rr/C_KM_S));command(sock,1,tuned)
                with bridge.guard:bridge.target=(norad,nominal)
                elevation=float((sat-observer).at(ts.from_datetime(now)).altaz()[0].degrees);n=min(4096,len(iq))
                spectrum=20*np.log10(np.maximum(np.abs(np.fft.fftshift(np.fft.fft(iq[-n:]*np.hanning(n))))/(127.5*n),1e-9))
                bins=[float(np.max(x)) for x in np.array_split(spectrum,256)]
                level=float(20*np.log10(max(float(np.sqrt(np.mean(np.abs(iq)**2)))/127.5,1e-9)))
                telemetry={"state":"tracking","satellite":name,"norad_id":norad,"updated_utc":iso(now),"nominal_frequency_hz":nominal,"tuned_frequency_hz":tuned,"doppler_hz":tuned-nominal,"range_rate_km_s":rr,"elevation_degrees":elevation,"above_horizon":elevation>=site["radio_horizon_degrees"],"signal_rms_dbfs":level,"gain_control_mode":cfg["receiver"].get("gain_mode","manual"),"spectrum_dbfs":bins,"spectrum_span_hz":cfg["receiver"]["iq_sample_rate"],"spectrum_kind":"Live RF spectrum — continuous orbital tracking","recording_clients":len(bridge.active()),"tracker_pid":os.getpid(),"rtl_tcp_pid":rtl.pid,"samples_received":int(getattr(main,"samples",0))}
                atomic_json(ROOT/"data/tracking-status.json",telemetry)
                if not getattr(main,"notified",False) and bridge.listener is not None and os.environ.get("NOTIFY_SOCKET"):
                    address=os.environ["NOTIFY_SOCKET"]
                    if address.startswith("@"):address="\0"+address[1:]
                    notify=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
                    try:notify.sendto(b"READY=1",address);main.notified=True
                    finally:notify.close()
                if not bridge.active():write_live(telemetry)
                last=now_mono
            # Pass recorders receive the existing stream; they never open/retune hardware.
            bridge.fanout(raw);main.samples=getattr(main,"samples",0)+len(iq)
        print("Continuous tracker stopping",flush=True)
    finally:
        STOP.set();bridge.close()
        if sock:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            sock.close()
        if rtl and rtl.poll() is None:
            rtl.send_signal(signal.SIGINT)
            try:rtl.wait(timeout=5)
            except subprocess.TimeoutExpired:rtl.kill();rtl.wait()
        if log:log.close()
        c.close();fcntl.flock(lock,fcntl.LOCK_UN);lock.close()

if __name__=="__main__":main()
