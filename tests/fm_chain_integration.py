import sys,json,wave
from pathlib import Path
import numpy as np,soundfile as sf
from scipy.signal import resample_poly
sys.path.insert(0,str(Path.cwd()/"src"))
from station import utcnow,iso
from receive import FMDemodulator,IQPairs,atomic_json
from workers import scan_archive
source=sorted(Path("tests/artifacts").glob("robot36-multi-*/robot36-fixture.wav"))[-1]
audio,rate=sf.read(str(source),dtype="float32")
p=Path("tests/artifacts/fm-chain-"+utcnow().strftime("%H%M%S"));p.mkdir();(p/"images").mkdir()
decoder=FMDemodulator(240000,48000,20000);pairs=IQPairs();phase=0.;frames=0
with wave.open(str(p/"original.wav"),"wb") as w:
 w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
 for chunk in np.array_split(np.concatenate([np.zeros(rate),audio,np.zeros(rate)]),500):
  up=resample_poly(chunk,10,1);angles=phase+np.cumsum(up*(2*np.pi*2500/240000));phase=float(angles[-1]%(2*np.pi))
  iq=60*np.exp(1j*angles)
  raw=np.empty(len(iq)*2,dtype=np.uint8);raw[0::2]=np.clip(iq.real+127.5,0,255);raw[1::2]=np.clip(iq.imag+127.5,0,255)
  # Force odd TCP boundaries through the exact production pairing and demodulation.
  for part in [raw.tobytes()[:4095],raw.tobytes()[4095:]]:
   vals=pairs.feed(part)
   if len(vals):
    pcm=decoder.feed(vals);w.writeframes(pcm.tobytes());frames+=len(pcm)
atomic_json(p/"manifest.json",{"state":"recorded","test":True,"satellite":"FM-CHAIN-TEST","norad_id":57172,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":437625000,"sstv_mode":"Robot 36"})
scan_archive(p,final=True);state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"))
assert len(state["images"])==1 and state["images"][0]["complete"],state
from PIL import Image
with Image.open(state["images"][0]["path"]) as im:assert im.getpixel((40,40))[0]>150
print("PASS: quantized FM IQ, odd TCP packets, production channel filter/demodulation, WAV, Robot36 image decode",flush=True);print(p,flush=True)
