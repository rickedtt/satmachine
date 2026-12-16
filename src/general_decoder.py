"""Receive-only file adapters to existing QSSTV/Open-SSTV decoders."""
import contextlib,json,math,os,re,subprocess,tempfile,wave,sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import soundfile as sf
from scipy.signal import resample_poly
from PIL import Image
from station import ROOT,HOME,config,iso,utcnow
from receive import atomic_json
from decoder_registry import modes,resolve
from sstv.decode import SSTVDecoder
from sstv import spec
from platform_support import qsstv_available,qsstv_binary,sandbox_prefix,tool_path
from pass_audio import source as pass_source
def environment():
 env=os.environ.copy();private=HOME/"data/qsstv-private";private.mkdir(exist_ok=True)
 env.update(QT_QPA_PLATFORM="offscreen",XDG_CONFIG_HOME=str(private/"config"),XDG_DATA_HOME=str(private/"data"),XDG_CACHE_HOME=str(private/"cache"),FONTCONFIG_FILE=str(ROOT/"config/decoder-fonts.conf"))
 return env
def headers(samples,rate):
 result=[];cursor=0
 table={m["vis"]&127:SimpleNamespace(NAME=m["id"]) for m in modes() if m["vis"]<=255}
 with patch.dict(spec.VIS_MAP,table):
  for _ in range(40):
   d=SSTVDecoder.__new__(SSTVDecoder);d._audio_file=None;d._samples=samples[round(cursor*rate):];d._sample_rate=rate;d.mode=None
   if len(d._samples)<rate:break
   h=d._find_header()
   if h is None:break
   start=max(0,cursor+h/rate-spec.HDR_SIZE)
   try:
    mode=resolve(d._decode_vis(h).NAME);result.append({"offset":start,"mode":mode["id"]})
    cursor=start+spec.HDR_SIZE+9*spec.VIS_BIT_SIZE+mode.get("header_extra_seconds",0)+mode["duration"]-.15
   except Exception:cursor=start+1
 return result
def open_decode(samples,rate,mode):
 sys.path.insert(0,str(ROOT/"vendor/open-sstv-rx/src"))
 from open_sstv.core.decoder import Decoder,ImageComplete,ImageProgress
 decoder=Decoder(rate);last=None
 for i in range(0,len(samples),max(1,rate//2)):
  for event in decoder.feed(samples[i:i+max(1,rate//2)]):
   if isinstance(event,(ImageComplete,ImageProgress)):last=event
 if last is None:return None,None
 return last.image,isinstance(last,ImageComplete)
def scan_general(archive,final=False,force_auto=False):
 from workers import image_details
 m=json.loads((archive/"manifest.json").read_text(encoding="utf-8"));wav=pass_source(archive,m)
 if not wav.exists() or "actual_start_utc" not in m:return
 statefile=archive/"decode-state.json";state=json.loads(statefile.read_text(encoding="utf-8")) if statefile.exists() else {"scan_offset_seconds":0,"images":[]}
 with wave.open(str(wav)) as w:total=w.getnframes()/w.getframerate()
 finished=m["state"] in ("recorded","partial","failed")
 if not final and (finished and state.get("finished_duration_seconds")==total or total-state.get("last_general_scan",-30)<20):return
 requested=resolve("Auto" if force_auto else m.get("sstv_mode","Auto"));offset=float(state["scan_offset_seconds"]);had_error=False
 if requested["backend"]=="qsstv" and requested["id"]!="Auto" and not qsstv_available():
  # QSSTV-only mode (or DRM) on a computer without QSSTV: say so; keep the audio.
  state["note"]=requested["name"]+" needs the QSSTV decoder, which is not installed on this computer. The original audio is kept for decoding elsewhere."
  state["preview"]={"mode":requested["name"],"status":"decoder not installed","progress_percent":0,"updated_utc":iso(utcnow())}
  if finished:state["finished_duration_seconds"]=total
  state["updated_utc"]=iso(utcnow());atomic_json(statefile,state);return
 while total-offset>1:
  with sf.SoundFile(str(wav)) as source:
   rate=source.samplerate;source.seek(min(round(offset*rate),len(source)));samples=source.read(min(round(480*rate),len(source)-source.tell()),dtype="float32")
  if samples.ndim>1:samples=samples.mean(axis=1)
  gcd=math.gcd(rate,12000);samples=resample_poly(samples,12000//gcd,rate//gcd);rate=12000;scanned=len(samples)/rate
  with (archive/"decoder.log").open("a",encoding="utf-8") as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
   found=headers(samples,rate) if requested["id"]!="DRM" else []
   outputs=[]
   with tempfile.TemporaryDirectory(prefix="general-decode-",dir=HOME/"data") as work:
    work=Path(work);snapshot=work/"snapshot.wav";sf.write(str(snapshot),samples,rate,subtype="PCM_16")
    args=[str(qsstv_binary() or "qsstv"),"--batch","--min-complete","1","--timeout","75","--out-dir",str(work/"decoded")]
    if requested["id"]=="DRM":args.append("--drm")
    elif requested["id"]!="Auto" and requested["backend"]=="qsstv":args.extend(["--mode",requested["id"]])
    if requested["backend"]!="open-sstv" and qsstv_available():
     sandbox=sandbox_prefix(work,HOME/"data/qsstv-private")
     r=subprocess.run(sandbox+args+[str(snapshot)],env=environment(),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=85)
     log.write(r.stdout+"\n"+r.stderr[-3000:]+"\n")
     if r.returncode not in (0,1):raise RuntimeError("QSSTV batch decode failed: "+str(r.returncode))
     for index,path in enumerate(sorted((work/"decoded").glob("*"),key=lambda p:int(re.search(r"_(\d+)_",p.name)[1]) if re.search(r"_(\d+)_",p.name) else 0)):
      if not path.is_file():continue
      match=re.search(r"_(\d+)_([^/]+)\.[^.]+$",path.name)
      if not match:continue
      mode=resolve(match[2]);matching=[h for h in found if h["mode"]==mode["id"]]
      if not matching and any(resolve(h["mode"])["backend"] in ("open-sstv","slowrx") for h in found):continue
      # Match repeated modes in reception order.
      used=sum(1 for o in outputs if o["mode"]["id"]==mode["id"])
      header=matching[used]["offset"] if used<len(matching) else None
      with Image.open(path) as image:outputs.append({"image":image.copy(),"mode":mode,"header":header,"index":int(match[1])})
    for h in found:
     mode=resolve(h["mode"])
     if mode["backend"]=="slowrx":
      rust_binary=tool_path("sstv-decoder-bridge")
      if not rust_binary:log.write("PD decoder bridge not installed; skipped "+mode["id"]+"\n");continue
      rustwork=work/"slowrx";rustwork.mkdir(exist_ok=True)
      r=subprocess.run([str(rust_binary),str(rustwork),str(rate),mode["id"]],input=samples[round(h["offset"]*rate):].astype("<f4").tobytes(),capture_output=True,timeout=60)
      if r.returncode:raise RuntimeError("slowrx fallback failed")
      items=[json.loads(line) for line in r.stdout.decode().splitlines() if "unsupported_vis" not in line]
      if items:
       item=items[0]
       with Image.open(rustwork/item["file"]) as image:outputs.append({"image":image.copy(),"mode":mode,"header":h["offset"],"index":len(outputs)+1,"open_complete":item["complete"]})
      continue
     if mode["backend"]!="open-sstv":continue
     image,complete=open_decode(samples[round(h["offset"]*rate):round((h["offset"]+.91+mode["duration"]+1)*rate)],rate,mode)
     if image is not None:outputs.append({"image":image,"mode":mode,"header":h["offset"],"index":len(outputs)+1,"open_complete":complete})
    pending=[];reanchor=None
    for out in outputs:
     mode=out["mode"];header=out["header"];known=header is not None;relative=header if known else 0.;absolute=offset+relative
     available=max(0,scanned-relative-.91-mode.get("header_extra_seconds",0));duration=mode.get("duration")
     complete=known and duration is not None and available>=duration+.02
     if "open_complete" in out:complete=complete and out["open_complete"]
     progress=min(100,available/duration*100) if known and duration else 0
     # Cut off by the bounded read window while the file continues: re-read from
     # the header rather than storing a false partial.
     if not complete and known and duration is not None and available<duration+.02 and relative>1 and offset+scanned<total-.01:
      reanchor=absolute if reanchor is None else min(reanchor,absolute);continue
     if not complete and not finished:
      pending.append(absolute)
      path=archive/"live-preview.png";tmp=path.with_suffix(".tmp");out["image"].save(tmp,format="PNG");tmp.replace(path)
      state["preview"]={"path":str(path.resolve()),"mode":mode["name"],"status":"receiving / partial snapshot","progress_percent":round(min(99,progress),1) if known else None,"updated_utc":iso(utcnow())}
      continue
     # Stable offsets when VIS is located; a deterministic sequence is used for
     # narrowband/DRM results whose upstream CLI does not expose sample positions.
     identifier=str(round(absolute*1000)).zfill(9) if known else "window-"+str(round(offset*1000)).zfill(9)+"-"+str(out["index"])
     if any(abs(i["offset"]-absolute)<1 and resolve(i["mode"])["id"]==mode["id"] and i.get("complete")==complete for i in state["images"]):continue
     name="image-"+identifier+"-"+mode["id"]+("" if complete else "-partial")+".png";path=archive/"images"/name;path.parent.mkdir(exist_ok=True)
     if not path.exists():
      tmp=path.with_suffix(".tmp");out["image"].save(tmp,format="PNG");tmp.replace(path)
     details=image_details(archive,m,absolute,mode["name"],complete);details.update(decoder="Open-SSTV receive core" if mode["backend"]=="open-sstv" else "slowrx 0.9.0" if mode["backend"]=="slowrx" else "QSSTV-Experimental 10.2",best_effort=not complete,audio_offset_verified=known)
     if not known:details.update(audio_offset_seconds=None,elevation_degrees=None,reception_time_basis="Recording/window start estimate; upstream CLI did not expose the image sample offset")
     atomic_json(path.with_suffix(".json"),details)
     if not any(i["path"]==str(path) for i in state["images"]):state["images"].append({"path":str(path),"offset":absolute,"mode":mode["name"],"complete":complete,"best_effort":not complete})
     latest=Path(config()["archive"]["latest"]);link=latest/(archive.name+"-"+name)
     if (not m.get("test",False) or m.get("display_test_images",False)) and not link.exists() and not link.is_symlink():link.symlink_to(path.resolve())
     state["preview"]={"path":str(path.resolve()),"mode":mode["name"],"status":"complete" if complete else "partial / offset unverified","progress_percent":round(progress,1) if known else None,"updated_utc":iso(utcnow())}
    if reanchor is not None:offset=reanchor-.5
    elif pending:offset=max(offset,min(pending)-.1)
    elif found:
     last=found[-1];mode=resolve(last["mode"]);offset=max(offset,offset+last["offset"]+.91+mode.get("header_extra_seconds",0)+mode["duration"]-.2)
    else:offset+=max(0,scanned-450)
  state["scan_offset_seconds"]=offset
  if reanchor is None and (scanned<479 or pending):break
 state["last_general_scan"]=total
 if finished:state["finished_duration_seconds"]=total
 state["updated_utc"]=iso(utcnow());atomic_json(statefile,state)
