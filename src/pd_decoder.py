"""Adapter for the existing MIT/ISC slowrx decoder; original WAV is read only."""
import datetime as dt,json,subprocess,tempfile,wave,math
from scipy.signal import resample_poly
from pathlib import Path
import soundfile as sf
from PIL import Image
from station import ROOT,HOME,config,iso,utcnow
from receive import atomic_json
from platform_support import tool_path
from pass_audio import source as pass_source
def scan_pd(archive,final=False):
 from workers import image_details
 m=json.loads((archive/"manifest.json").read_text(encoding="utf-8"));wav=pass_source(archive,m)
 if not wav.exists() or "actual_start_utc" not in m:return
 sfstate=archive/"decode-state.json";state=json.loads(sfstate.read_text(encoding="utf-8")) if sfstate.exists() else {"scan_offset_seconds":0,"images":[]}
 with wave.open(str(wav)) as w:total=w.getnframes()/w.getframerate()
 finished=m["state"] in ("recorded","partial","failed")
 if not final and (finished and state.get("finished_duration_seconds")==total or total-state.get("last_pd_scan_duration",-20)<10):return
 offset=float(state["scan_offset_seconds"])
 while total-offset>1:
  with sf.SoundFile(str(wav)) as f:
   rate=f.samplerate;f.seek(min(round(offset*rate),len(f)));samples=f.read(min(300*rate,len(f)-f.tell()),dtype="float32")
  if samples.ndim>1:samples=samples.mean(axis=1)
  divisor=math.gcd(rate,11025);samples=resample_poly(samples,11025//divisor,rate//divisor);rate=11025
  with tempfile.TemporaryDirectory(prefix="pd-work-",dir=HOME/"data") as work:
   r=subprocess.run([str(tool_path("sstv-decoder-bridge") or "sstv-decoder-bridge"),work,str(rate),m["sstv_mode"]],input=samples.astype("<f4").tobytes(),capture_output=True,timeout=60)
   if r.returncode:raise RuntimeError("slowrx decoder failed: "+r.stderr.decode(errors="replace")[-500:])
   entries=[json.loads(line) for line in r.stdout.decode().splitlines()]
   if any("unsupported_vis" in item for item in entries):
    from general_decoder import scan_general
    return scan_general(archive,final,force_auto=True)
   pending=None;reanchor=None;window_end=offset+len(samples)/rate
   for item in entries:
    header=offset+item["offset"];partial="progress" in item;complete=item["complete"]
    # Cut off by the bounded read window while the file continues: re-read from
    # the header instead of storing a false partial and skipping later images.
    if partial and header>offset+1 and window_end<total-.01:reanchor=header;break
    source=Path(work)/item["file"]
    if partial:
     pending=header
     if not finished:
      out=archive/"live-preview.png";temp=out.with_suffix(".tmp")
      with Image.open(source) as im:im.save(temp,format="PNG")
      temp.replace(out)
      state["preview"]={"path":str(out.resolve()),"mode":item["mode"],"status":"receiving","progress_percent":round(item["progress"],1),"best_effort":item["best_effort"],"updated_utc":iso(utcnow())}
      continue
     complete=False
    if any(abs(i["offset"]-header)<1 for i in state["images"]):continue
    name="image-"+str(round(header*1000)).zfill(9)+("" if complete else "-partial")+".png";out=archive/"images"/name;out.parent.mkdir(exist_ok=True)
    if not out.exists():
     temp=out.with_suffix(".tmp")
     with Image.open(source) as im:im.save(temp,format="PNG")
     temp.replace(out)
    details=image_details(archive,m,header,item["mode"],complete);details.update({"best_effort":item["best_effort"],"decoder":"slowrx 0.9.0","sync_quality":item.get("sync_quality"),"sync_quality_note":"Decoder line-sync score, not calibrated RF SNR"})
    atomic_json(out.with_suffix(".json"),details)
    latest=Path(config()["archive"]["latest"]);latest.mkdir(parents=True,exist_ok=True);link=latest/(archive.name+"-"+name)
    if (not m.get("test",False) or m.get("display_test_images",False)) and not link.exists() and not link.is_symlink():link.symlink_to(out.resolve())
    state["images"].append({"path":str(out),"offset":header,"mode":item["mode"],"complete":complete,"best_effort":item["best_effort"]})
    state["preview"]={"path":str(out.resolve()),"mode":item["mode"],"status":"complete" if complete else "partial / best effort","progress_percent":100 if complete else item.get("progress",100),"updated_utc":iso(utcnow())}
   scanned=len(samples)/rate
   if reanchor is not None:offset=reanchor-.5
   elif pending is not None and not finished:offset=max(offset,pending-.1)
   elif entries:
    last=entries[-1];offset=max(offset,offset+last.get("next_offset",last["offset"]+1))
   else:offset+=max(0,scanned-2)
  state["scan_offset_seconds"]=offset
  if reanchor is None and (scanned<299 or pending is not None):break
 state["last_pd_scan_duration"]=total
 if finished:state["finished_duration_seconds"]=total
 state["updated_utc"]=iso(utcnow());atomic_json(sfstate,state)
