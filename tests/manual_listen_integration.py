import urllib.request,json,time,subprocess,sys,wave
from pathlib import Path
sys.path.insert(0,'src');from features import connection,guard
from station import utcnow
base="http://127.0.0.1:8765"
def get(path):return json.load(urllib.request.urlopen(base+path))
token=get("/api/controls")["token"]
def post(path,data):
 return json.load(urllib.request.urlopen(urllib.request.Request(base+path,data=json.dumps(data).encode(),headers={"Content-Type":"application/json","X-Station-Token":token})))
c=connection();guard(c,utcnow());c.close()
presets=get("/api/controls")["presets"];ham=next(p for p in presets if p["kind"]=="terrestrial" and p["frequency_hz"]==433400000)
post("/api/preset",{"preset_id":ham["id"]})
subprocess.run(["systemctl","--user","set-environment","SSTV_VALIDATION=1"],check=True)
archive=None
try:
 print(post("/api/listen",{}),flush=True)
 for _ in range(60):
  s=get("/api/status")
  if s.get("terrestrial") and s.get("state")=="recording":
   assert s["nominal_frequency_hz"]==433400000,s
   assert s["spectrum_audio"] and len(s["spectrum_dbfs"])>50,s
   archive=Path(s["archive"]);print("Actual ham-band reception",archive,flush=True);break
  time.sleep(.5)
 assert archive is not None,"manual receiver did not start"
finally:subprocess.run(["systemctl","--user","unset-environment","SSTV_VALIDATION"],check=True)
for _ in range(100):
 s=get("/api/status")
 if s.get("state")=="tracking" and s.get("norad_id")==57172:break
 time.sleep(.5)
else:
 post("/api/stop-listen",{});raise AssertionError("Automatic return did not occur")
m=json.loads((archive/"manifest.json").read_text(encoding="utf-8"));assert m["test"] and m["state"]=="recorded" and not m["errors"],m
with wave.open(str(archive/"original.wav")) as w:
 seconds=w.getnframes()/w.getframerate();assert seconds>=10,seconds
post("/api/preset",{"preset_id":"sat-57172"})
print("PASS: actual receive-only FM preset, full manual audio retained, valid WAV",round(seconds,2),"seconds; bounded service automatically restored UMKA tracking/Doppler",flush=True)
