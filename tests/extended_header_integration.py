import sys,json,tempfile,subprocess
from pathlib import Path
import soundfile as sf
sys.path.insert(0,'src')
from general_decoder import environment
from station import utcnow,iso
from receive import atomic_json
from workers import scan_archive
root=Path.cwd();out=root/"tests/artifacts"/("extended-headers-"+utcnow().strftime("%H%M%S"));out.mkdir()
for mode in ("AVT24","MP73-N"):
 p=out/mode;p.mkdir();(p/"images").mkdir()
 with tempfile.TemporaryDirectory(prefix="header-synthetic-",dir="/dev/shm") as temporary:
  base=Path(temporary);prefix=["bwrap","--ro-bind","/","/","--tmpfs","/tmp","--bind",str(base),"/tmp/work","--dev","/dev","--unshare-net","--die-with-parent","--setenv","XDG_CONFIG_HOME","/tmp/work/config","--setenv","XDG_DATA_HOME","/tmp/work/data",str(root/"tools/squashfs-root/AppRun")]
  r=subprocess.run(prefix+["--encode",str(root/"tests/qsstv-mode-validation/source.png"),"--mode",mode,"--wav-out","/tmp/work/signal.wav"],env=environment(),capture_output=True,timeout=120);assert r.returncode==0,r.stderr[-1000:]
  audio,rate=sf.read(str(base/"signal.wav"),dtype="float32")
 m={"state":"recording","test":True,"satellite":"EXTENDED-HEADER-TEST","norad_id":57172,"actual_start_utc":iso(utcnow()),"nominal_frequency_hz":437625000,"sstv_mode":"Auto"}
 sf.write(str(p/"original.wav"),audio[:20*rate],rate,subtype="PCM_16");atomic_json(p/"manifest.json",m);scan_archive(p)
 state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert not state["images"],state;assert state.get("preview"),state
 sf.write(str(p/"original.wav"),audio,rate,subtype="PCM_16");m["state"]="recorded";atomic_json(p/"manifest.json",m);scan_archive(p,True)
 state=json.loads((p/"decode-state.json").read_text(encoding="utf-8"));assert len(state["images"])==1,state
 metadata=json.loads(Path(state["images"][0]["path"]).with_suffix(".json").read_text(encoding="utf-8"))
 if mode=="AVT24":assert state["images"][0]["complete"],state
 else:assert not metadata["audio_offset_verified"] and metadata["elevation_degrees"] is None and metadata.get("reception_time_basis"),metadata
 scan_archive(p,True);assert len(json.loads((p/"decode-state.json").read_text(encoding="utf-8"))["images"])==1
 print("PASS",mode,"live partial + full image, timing caveat / extended header handled, repeat scan deduplicated",flush=True)
