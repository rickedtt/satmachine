import sys,json,wave,hashlib
from pathlib import Path
import numpy as np,soundfile as sf
from PIL import Image,ImageDraw
from pysstv.color import PD120
from scipy.signal import resample_poly
sys.path.insert(0,str(Path.cwd()/"src"))
from station import utcnow,iso
from receive import FMDemodulator,IQPairs,atomic_json
from workers import scan_archive
p=Path("tests/artifacts/pd120-"+utcnow().strftime("%H%M%S"));p.mkdir(parents=True);(p/"images").mkdir()
im=Image.new("RGB",(640,496),"navy");d=ImageDraw.Draw(im);d.rectangle((0,0,210,495),fill="red");d.rectangle((211,0,420,495),fill="green")
PD120(im,24000,16).write_wav(str(p/"fixture.wav"))
audio,rate=sf.read(str(p/"fixture.wav"),dtype="float32");demod=FMDemodulator(240000,48000,20000);pairs=IQPairs();phase=0.
chunks=[]
for chunk in np.array_split(np.concatenate([np.zeros(rate),audio,np.zeros(rate)]),1500):
 up=resample_poly(chunk,10,1);angles=phase+np.cumsum(up*(2*np.pi*2500/240000));phase=float(angles[-1]%(2*np.pi));iq=60*np.exp(1j*angles)
 raw=np.empty(len(iq)*2,dtype=np.uint8);raw[0::2]=np.clip(iq.real+127.5,0,255);raw[1::2]=np.clip(iq.imag+127.5,0,255);raw=raw.tobytes()
 for part in [raw[:4095],raw[4095:]]:
  vals=pairs.feed(part)
  if len(vals):chunks.append(demod.feed(vals))
pcm=np.concatenate(chunks)
def write(data):
 with wave.open(str(p/"original.wav"),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(data.tobytes())
m={"state":"recording","test":True,"satellite":"PD120-FM-TEST","norad_id":25544,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":145800000,"sstv_mode":"PD120"}
write(pcm[:60*48000]);atomic_json(p/"manifest.json",m);scan_archive(p);state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert state["preview"]["progress_percent"]>10,state;assert not state["images"],state
write(pcm);m["state"]="recorded";atomic_json(p/"manifest.json",m);digest=hashlib.sha256((p/"original.wav").read_bytes()).hexdigest();scan_archive(p,True)
state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert len(state["images"])==1,state;assert state["images"][0]["complete"],state
with Image.open(state["images"][0]["path"]) as result:
 assert result.size==(640,496),result.size
 assert result.getpixel((80,80))[0]>150,result.getpixel((80,80))
scan_archive(p,True);assert len(json.loads((p/"decode-state.json").read_text(encoding="utf-8"))["images"])==1
assert hashlib.sha256((p/"original.wav").read_bytes()).hexdigest()==digest
print("PASS: PD120 file-only FM IQ -> production odd-byte IQ/filter/demod -> growing WAV/live preview -> complete image, correct dimensions/colors, dedup, original preserved",p,flush=True)
