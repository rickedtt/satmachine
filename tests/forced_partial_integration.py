import sys,json
from pathlib import Path
import numpy as np,soundfile as sf
from PIL import Image
from pysstv.color import Robot36
from sstv.decode import SSTVDecoder
from sstv import spec

sys.path.insert(0,str(Path.cwd()/"src"))
from station import iso,utcnow
from receive import atomic_json
from workers import scan_archive

p=Path("tests/artifacts/forced-partial-"+utcnow().strftime("%H%M%S"))
p.mkdir(parents=True);(p/"images").mkdir()
source=Image.new("RGB",(320,240),"navy")
Robot36(source,24000,16).write_wav(str(p/"fixture.wav"))
audio,sr=sf.read(str(p/"fixture.wav"),dtype="float32")
with open(p/"fixture.wav","rb") as handle:
    decoder=SSTVDecoder(handle)
    header=decoder._find_header()
assert header is not None
bit=round(spec.VIS_BIT_SIZE*sr)
start=header+7*bit
audio[start:start+bit]=0.7*np.sin(2*np.pi*1300*np.arange(bit)/sr)
sf.write(str(p/"original.wav"),np.concatenate([np.zeros(sr),audio,np.zeros(sr)]),sr,subtype="PCM_16")
atomic_json(p/"manifest.json",{"state":"recorded","test":True,"satellite":"FORCED-PARTIAL-TEST","norad_id":57172,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":437625000,"sstv_mode":"Robot 36"})
scan_archive(p,final=True)
state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"))
assert len(state["images"])==1,state
result=state["images"][0]
assert result["mode"]=="Robot 36" and not result["complete"] and result["best_effort"],result
assert "invalid parity" in result["vis_error"],result
with Image.open(result["path"]) as output:assert output.size==(320,240)
print("PASS: invalid VIS parity preserved as forced Robot 36 partial",flush=True)
print(p,flush=True)
