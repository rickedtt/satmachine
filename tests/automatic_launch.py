import sys,time,sqlite3,datetime as dt,json,subprocess
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"src"))
from station import ROOT,iso,utcnow
deadline=time.monotonic()+240
while subprocess.run(["systemctl","--user","is-active","satellite-sstv-hf-test.service"],capture_output=True,text=True,encoding="utf-8").stdout.strip()=="active":
 if time.monotonic()>deadline:raise RuntimeError("HF still active; did not interrupt reception")
 time.sleep(2)
c=sqlite3.connect(ROOT/"data/station.sqlite3",timeout=15);c.row_factory=sqlite3.Row
now=utcnow();start=now+dt.timedelta(seconds=4);end=start+dt.timedelta(seconds=30)
cur=c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,modulation,bandwidth_hz,sstv_mode,status,source_url,source_title,source_checked_utc,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("CONTROLLER-TEST",57172,iso(now),iso(end+dt.timedelta(seconds=30)),437625000,"NFM",20000,"Robot 36","active","urn:kn4ewt:controlled-validation","Controlled scheduler launch, not a satellite pass",iso(now),"Synthetic pass window with real receive-only RF noise; no satellite reception claimed"))
eid=cur.lastrowid
cur=c.execute("INSERT INTO passes(event_id,aos_utc,tca_utc,los_utc,max_elevation_deg,record_start_utc,record_end_utc) VALUES(?,?,?,?,?,?,?)",(eid,iso(start),iso(start+dt.timedelta(seconds=10)),iso(end),0,iso(start),iso(end)));pid=cur.lastrowid;c.commit();print("Controlled scheduler test armed",pid,flush=True)
try:
 deadline=time.monotonic()+55;saw_running=False
 while time.monotonic()<deadline:
  row=c.execute("SELECT * FROM passes WHERE id=?",(pid,)).fetchone()
  if row["status"]=="running":saw_running=True
  if row["status"]=="recorded":
   m=json.loads((Path(row["archive_path"])/"manifest.json").read_text(encoding="utf-8"))
   assert saw_running and not m["errors"] and m["audio_duration_seconds"]>=24,m
   lateness=(dt.datetime.fromisoformat(m["actual_start_utc"].replace("Z","+00:00"))-start).total_seconds()
   assert lateness<6,lateness
   print("PASS: controller automatically launched real receiver; start latency",round(lateness,3),"seconds; valid audio",m["audio_duration_seconds"],"seconds; archive",row["archive_path"],flush=True)
   break
  if row["status"]=="failed":raise RuntimeError(dict(row))
  time.sleep(1)
 else:raise RuntimeError("Controller test did not complete in 55 seconds")
finally:
 c.execute("UPDATE events SET status='cancelled' WHERE id=?",(eid,));c.execute("UPDATE passes SET status='cancelled' WHERE event_id=? AND status IN ('scheduled','retry')",(eid,));c.commit();c.close()
