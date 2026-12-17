import sys,json,tempfile,subprocess,time,hashlib
from pathlib import Path
from PIL import Image
sys.path.insert(0,'src')
from general_decoder import environment
from station import utcnow,iso
from receive import atomic_json
from workers import scan_archive
root=Path.cwd();out=root/"tests/artifacts"/("drm-"+utcnow().strftime("%H%M%S"));out.mkdir();(out/"images").mkdir()
with tempfile.TemporaryDirectory(prefix="sstv-drm-test-",dir="/dev/shm") as temp:
 base=Path(temp);env=environment();prefix=["bwrap","--ro-bind","/","/","--tmpfs","/tmp","--bind",str(base),"/tmp/work","--dev","/dev","--unshare-net","--die-with-parent","--setenv","XDG_CONFIG_HOME","/tmp/work/config","--setenv","XDG_DATA_HOME","/tmp/work/data",str(root/"tools/squashfs-root/AppRun")]
 args=prefix+["--encode",str(root/"tests/qsstv-mode-validation/source.png"),"--drm","--drm-mode","A","--drm-bw","2.3","--drm-size","2000","--wav-out","/tmp/work/signal.wav"]
 r=subprocess.run(args,env=env,capture_output=True,text=True,timeout=180,encoding="utf-8");assert r.returncode==0,r.stderr[-2000:]
 (out/"original.wav").write_bytes((base/"signal.wav").read_bytes())
atomic_json(out/"manifest.json",{"state":"recorded","test":True,"satellite":"DRM-FILE-TEST","norad_id":None,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":14233000,"sstv_mode":"DRM"})
digest=hashlib.sha256((out/"original.wav").read_bytes()).hexdigest();scan_archive(out,True);state=json.loads((out/"decode-state.json").read_text(encoding="utf-8"));assert state["images"],state
with Image.open(state["images"][0]["path"]) as image:assert image.width>10 and image.height>10
scan_archive(out,True);assert len(json.loads((out/"decode-state.json").read_text(encoding="utf-8"))["images"])==len(state["images"])
assert hashlib.sha256((out/"original.wav").read_bytes()).hexdigest()==digest
print("PASS: isolated file-only DRM waveform -> actual station decoder adapter -> archived image; original preserved; dedup",out,flush=True)
