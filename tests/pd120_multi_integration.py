import sys,json,wave,time
from pathlib import Path
import numpy as np,soundfile as sf
sys.path.insert(0,str(Path.cwd()/"src"))
from station import utcnow,iso
from receive import atomic_json
from workers import scan_archive
source=sorted(Path("tests/artifacts").glob("pd120-*/fixture.wav"))[-1]
audio,rate=sf.read(str(source),dtype="float32")
p=Path("tests/artifacts/pd120-multi-"+utcnow().strftime("%H%M%S"));p.mkdir();(p/"images").mkdir()
sf.write(str(p/"original.wav"),np.concatenate([np.zeros(rate),audio,np.zeros(rate),audio,np.zeros(rate)]),rate,subtype="PCM_16")
atomic_json(p/"manifest.json",{"state":"recorded","test":True,"satellite":"PD120-MULTI-TEST","norad_id":25544,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":145800000,"sstv_mode":"PD120"})
start=time.monotonic();scan_archive(p,True);state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert len(state["images"])==2,state;assert all(i["complete"] for i in state["images"]),state
scan_archive(p,True);assert len(json.loads((p/"decode-state.json").read_text(encoding="utf-8"))["images"])==2
print("PASS: two back-to-back PD120 images, no duplicate rescan, seconds",round(time.monotonic()-start,2),p,flush=True)
