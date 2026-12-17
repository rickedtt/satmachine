import sys,json,datetime as dt
from pathlib import Path
import numpy as np,soundfile as sf
from PIL import Image,ImageDraw
from pysstv.color import Robot36
sys.path.insert(0,str(Path.cwd()/"src"))
from station import iso,utcnow
from receive import atomic_json
from workers import scan_archive
p=Path("tests/artifacts/robot36-multi-"+utcnow().strftime("%H%M%S"));p.mkdir(parents=True);(p/"images").mkdir()
im=Image.new("RGB",(320,240),"navy");draw=ImageDraw.Draw(im);draw.rectangle((0,0,105,239),fill="red");draw.rectangle((106,0,211,239),fill="green");draw.text((10,110),"KN4EWT FILE TEST - NO TRANSMISSION",fill="white")
Robot36(im,24000,16).write_wav(str(p/"robot36-fixture.wav"))
audio,sr=sf.read(str(p/"robot36-fixture.wav"),dtype="float32")
combined=np.concatenate([np.zeros(sr),audio,np.zeros(3*sr),audio,np.zeros(sr)])
sf.write(str(p/"original.wav"),combined,sr,subtype="PCM_16")
m={"state":"recorded","test":True,"satellite":"ROBOT36-TEST","norad_id":57172,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":437625000,"sstv_mode":"Robot 36"}
atomic_json(p/"manifest.json",m)
scan_archive(p,final=True)
state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"))
assert len(state["images"])==2,state
assert all(i["mode"]=="Robot 36" and i["complete"] for i in state["images"]),state
for i in state["images"]:
 with Image.open(i["path"]) as output:
  assert output.size==(320,240)
  assert output.getpixel((40,40))[0]>150
before=[i["path"] for i in state["images"]];scan_archive(p,final=True);assert [i["path"] for i in json.loads((p/"decode-state.json").read_text(encoding="utf-8"))["images"]]==before
print("PASS: two complete Robot36 images decoded, correct dimensions/colors, repeat decode creates no duplicates",flush=True);print(p,flush=True)
