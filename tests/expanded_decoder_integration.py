import sys,json,wave,hashlib,time
from pathlib import Path
import numpy as np,soundfile as sf
from PIL import Image,ImageDraw
from pysstv.grayscale import Robot24BW
from pysstv.color import PD90,MartinM1,MartinM2,ScottieS1,ScottieS2
sys.path.insert(0,str(Path.cwd()/"src"))
from station import utcnow,iso
from receive import atomic_json
from workers import scan_archive
class PD50(PD90):
 VIS_CODE=93;PIXEL=.286
class M4(MartinM2):
 VIS_CODE=32;HEIGHT=128;WIDTH=320
class M3(MartinM1):
 VIS_CODE=36;HEIGHT=128
class S3(ScottieS1):
 VIS_CODE=52;HEIGHT=128
class S4(ScottieS2):
 VIS_CODE=48;HEIGHT=128;WIDTH=320
root=Path("tests/artifacts/expanded-decoders-"+utcnow().strftime("%H%M%S"));root.mkdir(parents=True)
for cls,label,hint in [(PD50,"PD50","Robot 36"),(M4,"martin_m4","Auto"),(M3,"martin_m3","Auto"),(S3,"scottie_s3","Auto"),(S4,"scottie_s4","Auto"),(Robot24BW,"BW24","Auto")]:
 p=root/label;p.mkdir();(p/"images").mkdir()
 im=Image.new("RGB",(cls.WIDTH,cls.HEIGHT),"navy");d=ImageDraw.Draw(im);d.rectangle((0,0,cls.WIDTH//3,cls.HEIGHT-1),fill="red");d.rectangle((cls.WIDTH//3+1,0,2*cls.WIDTH//3,cls.HEIGHT-1),fill="green")
 cls(im,12000,16).write_wav(str(p/"fixture.wav"));samples,rate=sf.read(str(p/"fixture.wav"),dtype="float32");samples=np.concatenate([np.zeros(rate),samples,np.zeros(rate)])
 m={"state":"recording","test":True,"satellite":"EXPANDED-DECODER-TEST","norad_id":57172,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":437625000,"sstv_mode":hint}
 sf.write(str(p/"original.wav"),samples[:int(len(samples)*.55)],rate,subtype="PCM_16");atomic_json(p/"manifest.json",m);scan_archive(p);state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"))
 assert state.get("preview"),state;assert not state["images"],state
 sf.write(str(p/"original.wav"),samples,rate,subtype="PCM_16");m["state"]="recorded";atomic_json(p/"manifest.json",m);digest=hashlib.sha256((p/"original.wav").read_bytes()).hexdigest();scan_archive(p,True)
 state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert len(state["images"])==1,state;assert state["images"][0]["complete"],state
 with Image.open(state["images"][0]["path"]) as out:
  assert out.size==(cls.WIDTH,cls.HEIGHT),out.size
  assert out.getpixel((cls.WIDTH//8,cls.HEIGHT//4))[0]>(40 if cls is Robot24BW else 140),out.getpixel((cls.WIDTH//8,cls.HEIGHT//4))
 scan_archive(p,True);assert len(json.loads((p/"decode-state.json").read_text(encoding="utf-8"))["images"])==1
 assert hashlib.sha256((p/"original.wav").read_bytes()).hexdigest()==digest
 print("PASS",label,"automatic actual-mode routing, partial preview, complete dimensions/colors, dedup, original preserved",p,flush=True)
