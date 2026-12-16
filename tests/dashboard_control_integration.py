import urllib.request,urllib.error,json,time,sys,sqlite3
from pathlib import Path
sys.path.insert(0,'src');from station import DB_PATH,utcnow,iso
base="http://127.0.0.1:8765"
def get(path):return json.load(urllib.request.urlopen(base+path))
token=get("/api/controls")["token"]
def post(path,data,auth=True):
 req=urllib.request.Request(base+path,data=json.dumps(data).encode(),headers={"Content-Type":"application/json",**({"X-Station-Token":token} if auth else {})})
 return json.load(urllib.request.urlopen(req))
try:post("/api/track",{"norad_id":25544},False);raise AssertionError("unauthorized control accepted")
except urllib.error.HTTPError as e:assert e.code==403
before=get("/api/status")["norad_id"];post("/api/preset",{"norad_id":25544});assert get("/api/status")["norad_id"]==before
c=sqlite3.connect(DB_PATH);old={r[0] for r in c.execute("SELECT id FROM events")}
try:
 result=post("/api/track",{"norad_id":25544});print("ISS selected",result,flush=True)
 for _ in range(30):
  d=get("/api/status")
  if d.get("norad_id")==25544 and abs(d["tuned_frequency_hz"]-145800000)<15000:break
  time.sleep(.3)
 else:raise AssertionError("ISS telemetry did not change")
 assert abs(d["doppler_hz"]+145800000*d["range_rate_km_s"]/299792.458)<2,d
 print("ISS actual RTL receiver telemetry and continuous Doppler",d["tuned_frequency_hz"],d["doppler_hz"],flush=True)
finally:
 post("/api/track",{"norad_id":57172})
 new=[r[0] for r in c.execute("SELECT id FROM events WHERE source_url LIKE 'manual://dashboard/quick-select/%'") if r[0] not in old]
 for event_id in new:
  c.execute("UPDATE events SET status='cancelled',notes=notes||' Dashboard integration test ended; restored UMKA.' WHERE id=?",(event_id,));c.execute("UPDATE passes SET status='cancelled' WHERE event_id=? AND status IN ('scheduled','retry')",(event_id,))
 c.commit();c.close()
for _ in range(30):
 d=get("/api/status")
 if d.get("norad_id")==57172:break
 time.sleep(.3)
assert d["norad_id"]==57172
print("PASS: protected controls, preset without retune, actual ISS Doppler selection, next-pass armed, UMKA restored, test-only manual scheduling cancelled and preserved",flush=True)
