"""All QSSTV modes: isolated FILE-ONLY waveform writer and real receive decoder.
Bubblewrap removes every radio/audio/serial device and the network before executing
the upstream CLI. No waveform is played or transmitted. Temporary synthetic WAVs
are reproducible test data, not received recordings.
"""
import json,os,subprocess,tempfile,time,sys,hashlib
from pathlib import Path
from PIL import Image,ImageDraw
root=Path.cwd();sys.path.insert(0,str(root/"src"))
from general_decoder import environment
modes=json.loads((root/"config/decoder-modes.json").read_text(encoding="utf-8"));out=root/"tests/qsstv-mode-validation";out.mkdir(exist_ok=True)
card=Image.new("RGB",(640,496),"navy");d=ImageDraw.Draw(card);d.rectangle((0,0,210,495),fill="red");d.rectangle((211,0,420,495),fill="green");d.text((20,200),"FILE TEST ONLY - KN4EWT",fill="white");card.save(out/"source.png")
results=[]
for mode in [m for m in modes if m["backend"]=="qsstv" and (not os.environ.get("SSTV_TEST_MODES") or m["id"] in os.environ["SSTV_TEST_MODES"].split(","))]:
 start=time.monotonic();modeout=out/mode["id"];modeout.mkdir(exist_ok=True)
 with tempfile.TemporaryDirectory(prefix="synthetic-wave-",dir="/dev/shm") as temp:
  base=Path(temp);env=environment();env.update(XDG_CONFIG_HOME=str(base/"config"),XDG_DATA_HOME=str(base/"data"))
  # /work is the sole writable directory visible to the isolated process.
  prefix=["bwrap","--ro-bind","/","/","--tmpfs","/tmp","--bind",str(base),"/tmp/work","--dev","/dev","--unshare-net","--die-with-parent","--setenv","XDG_CONFIG_HOME","/tmp/work/config","--setenv","XDG_DATA_HOME","/tmp/work/data",str(root/"tools/squashfs-root/AppRun")]
  encoded=subprocess.run(prefix+["--encode",str(out/"source.png"),"--mode",mode["id"],"--wav-out","/tmp/work/signal.wav"],env=env,capture_output=True,text=True,timeout=180,encoding="utf-8")
  wav=base/"signal.wav"
  if encoded.returncode or not wav.exists():
   result={"mode":mode["id"],"ok":False,"stage":"file waveform generation","exit":encoded.returncode,"detail":encoded.stderr[-500:]}
  else:
   digest=hashlib.sha256(wav.read_bytes()).hexdigest()
   decoded=subprocess.run(prefix+["--batch","--timeout","100","--out-dir","/tmp/work/images","/tmp/work/signal.wav"],env=env,capture_output=True,text=True,timeout=120,encoding="utf-8")
   pictures=list((base/"images").glob("*.png"));ok=decoded.returncode==0 and len(pictures)==1
   dimensions=None;color=None
   if pictures:
    with Image.open(pictures[0]) as image:
     dimensions=list(image.size);color=image.convert("RGB").getpixel((max(1,image.width//8),max(1,image.height//4)))
     image.save(modeout/"decoded.png")
     ok=ok and dimensions==[mode["width"],mode["height"]]
     # Monochrome and AVT timings differ; retain measurements for review.
     if mode["id"] not in ("BW8","BW12","FAX480") and not mode["id"].startswith("AVT"):ok=ok and color[0]>100
   result={"mode":mode["id"],"ok":ok,"exit":decoded.returncode,"images":len(pictures),"dimensions":dimensions,"color":color,"synthetic_wav_sha256":digest,"seconds":round(time.monotonic()-start,2)}
   (modeout/"decoder.log").write_text(decoded.stdout+"\n"+decoded.stderr,encoding="utf-8")
  results.append(result);(out/("results-"+os.environ["SSTV_TEST_MODES"]+".json" if os.environ.get("SSTV_TEST_MODES") else "results.json")).write_text(json.dumps(results,indent=2),encoding="utf-8");print(json.dumps(result),flush=True)
print("SUMMARY",sum(r["ok"] for r in results),"/",len(results),flush=True)
sys.exit(0 if all(r["ok"] for r in results) else 1)
