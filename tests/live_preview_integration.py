import sys,json,datetime as dt
from pathlib import Path
import soundfile as sf
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path.cwd()/"src"))
from workers import scan_archive
from receive import atomic_json
from station import iso,utcnow
source=sorted(Path("tests/artifacts").glob("robot36-multi-*/robot36-fixture.wav"))[-1]
audio,rate=sf.read(str(source),dtype="float32")
p=Path("tests/artifacts/live-preview-"+utcnow().strftime("%H%M%S"));p.mkdir();(p/"images").mkdir()
m={"state":"recording","test":True,"satellite":"PREVIEW-FIXTURE-TEST","norad_id":None,"nominal_frequency_hz":449500000,"actual_start_utc":iso(utcnow()),"sstv_mode":"Robot 36"}
atomic_json(p/"manifest.json",m);sf.write(str(p/"original.wav"),audio[:12*rate],rate,subtype="PCM_16")
scan_archive(p);s=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert s["preview"]["status"]=="receiving" and 5<s["preview"]["progress_percent"]<95 and not s["images"],s
with Image.open(p/"live-preview.png") as im:assert im.getpixel((40,230))==(10,15,20)
print("PASS: partial incoming Robot36 audio produces live preview; unreceived rows blank",s["preview"]["progress_percent"],flush=True)
sf.write(str(p/"original.wav"),np.concatenate([audio,np.zeros(rate,dtype="float32")]),rate,subtype="PCM_16");m["state"]="recorded";atomic_json(p/"manifest.json",m)
scan_archive(p,final=True);s=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert len(s["images"])==1 and s["images"][0]["complete"] and s["preview"]["status"]=="complete",s
print("PASS: full audio finalizes one image and completes preview; original production recordings untouched",flush=True)
