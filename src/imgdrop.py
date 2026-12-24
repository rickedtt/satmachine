"""IMGDROP: images sent as base64 chunks in AX.25 packets (MARINA, 9,600 baud G3RUH). Receive only.

Pass audio -> g3ruh.decode -> packets.log (one text line per AX.25 frame) -> the MARINA team's
own decoder -> images/ for the usual gallery and email alert.

Their decoder (gitlab.com/spacemanic-public/satellites/marina/sm-ham-image-reconstruct) carries
no licence, so it is not part of this repository or the installers. It is downloaded once from
their public repository at a fixed commit, checked against its SHA-256 and kept in HOME/tools.
"""
import contextlib,datetime as dt,hashlib,importlib.util,io,json,math,time,urllib.request,wave
from pathlib import Path
import soundfile as sf
from scipy.signal import resample_poly
from PIL import Image,ImageFile
import g3ruh
from station import HOME,config,iso,parse_time,utcnow
from receive import atomic_json
from pass_audio import source as pass_source

MODE="IMGDROP";MODULATION="GFSK9600"
COMMIT="7f5c5b246f55acc0884d470523e2490b8c818121"
SHA256="f40a71b2366c6cd1a9e73e180c60e4cf4bafcf6cfc94790fc8f24fd9d113408e"
# The same file through GitLab's API and web address, which have separate download limits.
URLS=(f"https://gitlab.com/api/v4/projects/spacemanic-public%2Fsatellites%2Fmarina%2Fsm-ham-image-reconstruct/repository/files/sm-ham-image-reconstruct.py/raw?ref={COMMIT}",
      f"https://gitlab.com/spacemanic-public/satellites/marina/sm-ham-image-reconstruct/-/raw/{COMMIT}/sm-ham-image-reconstruct.py")
SHARE_DAYS=7        # how long another pass may fill gaps
OVERLAP=2.          # seconds re-read between scans, longer than any frame
WINDOW=60.          # seconds demodulated at a time
RETRY=300           # seconds between download attempts
_failed=[-RETRY,""]

# ---- the MARINA team's decoder ----------------------------------------------
def tool_file():return HOME/"tools/marina"/f"sm-ham-image-reconstruct-{COMMIT[:12]}.py"

def _download(url):
    request=urllib.request.Request(url,headers={"User-Agent":"SATMACHINE (receive-only)"})
    with urllib.request.urlopen(request,timeout=25) as response:return response.read(1_000_001)

def ensure_tool():
    """Path of the verified decoder, downloading it on first use."""
    path=tool_file()
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==SHA256:return path
    if time.monotonic()-_failed[0]<RETRY:raise RuntimeError(_failed[1])
    for url in URLS:
        try:
            data=_download(url)
            if hashlib.sha256(data).hexdigest()!=SHA256:raise ValueError("SHA-256 mismatch")
            break
        except Exception as exc:problem=f"{type(exc).__name__}: {exc}"
    else:
        _failed[:]=[time.monotonic(),f"MARINA image decoder could not be downloaded ({problem})"]
        raise RuntimeError(_failed[1])
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(".tmp");temp.write_bytes(data);temp.replace(path)
    return path

def load_tool():
    spec=importlib.util.spec_from_file_location("marina_image_reconstruct",ensure_tool())
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def reconstruct(lines,log=None):
    """Run the official decoder on packet lines; one dict per image it finds."""
    tool=load_tool();results=[]
    with contextlib.redirect_stderr(log or io.StringIO()):
        for (uid,total),sent in tool.parse_packets(lines,None).items():
            received=sum(1 for n in sent["chunks"] if 1<=n<=total);missing=total-received
            if not received:continue
            data=tool.reconstruct(sent);kind=tool.detect_format(data)
            if kind=="png" and missing:
                # Their recovery drops a PNG chunk with any gap, usually the whole picture. Keep what
                # came before the first gap instead: open_image shows those rows.
                first=next(n for n in range(1,total+1) if n not in sent["chunks"])
                data=b"".join(tool.decode_chunk(sent["chunks"][n]) for n in range(1,first))
            elif kind:data=tool.RECOVERY[kind](data,missing) if missing else tool.trim_image(data,kind)
            results.append({"uid":uid,"total":total,"received":received,"complete":not missing,"format":kind,"data":data})
    return results

# ---- packets ----------------------------------------------------------------
def printable(info):
    """Information field as text; other bytes as <0x..>, the way Direwolf logs them."""
    return "".join(chr(b) if 32<=b<127 else f"<0x{b:02x}>" for b in info)

def packet_line(when,frame):
    parsed=g3ruh.parse(frame)
    if not parsed:return None
    source,destination,info=parsed
    return f"{iso(when)} {source}>{destination}:{printable(info)}"

def demodulate(wav,start,end):
    """[(seconds into the recording, frame)] between two offsets."""
    with sf.SoundFile(str(wav)) as audio:
        rate=audio.samplerate;audio.seek(min(round(start*rate),len(audio)))
        samples=audio.read(min(round((end-start)*rate),len(audio)-audio.tell()),dtype="float32")
    if samples.ndim>1:samples=samples.mean(axis=1)
    if rate<g3ruh.MIN_RATE:raise ValueError(f"Pass audio is {rate} Hz; IMGDROP needs {g3ruh.MIN_RATE} Hz or more")
    if rate%48000:
        gcd=math.gcd(rate,48000);samples=resample_poly(samples,48000//gcd,rate//gcd);rate=48000
    return [(start+when,frame) for when,frame in g3ruh.decode(samples,rate)]

# ---- archive scan (called by workers for a pass with this mode) -------------
def open_image(data):
    """Decoded picture, or None when too little arrived to show one."""
    truncated=ImageFile.LOAD_TRUNCATED_IMAGES;ImageFile.LOAD_TRUNCATED_IMAGES=True
    try:
        with Image.open(io.BytesIO(data)) as image:image=image.convert("RGB")
        return image if any(low!=high for low,high in image.getextrema()) else None      # not one flat colour
    except Exception:return None          # damaged data raises many different errors
    finally:ImageFile.LOAD_TRUNCATED_IMAGES=truncated

def fields(line):
    """(uid, total, packet number, data) of an image packet line, or None."""
    f=line.split("IMG,",1)[-1].split(",") if "IMG," in line else []
    return (f[1],f[3],f[2],f[4]) if len(f)>=5 else None

def other_passes(archive,own,uid,total):
    """Lines of the same image heard on this station's other passes in the last days.

    The satellite repeats one image under one ID, so passes can fill each other's gaps. A pass whose
    packets differ from ours carries another image and is left out."""
    def chunks(lines):return {f[2]:f[3] for f in map(fields,lines) if f and f[:2]==(uid,str(total))}
    known=chunks(own);lines=[];passes=0
    for log in sorted(Path(config()["archive"]["root"]).glob("*/*/packets.log"),reverse=True):
        if log.parent==archive or "_import_" in log.parent.name or time.time()-log.stat().st_mtime>SHARE_DAYS*86400:continue
        found=log.read_text(encoding="utf-8").splitlines();theirs=chunks(found)
        if not set(theirs)-set(known) or any(known.get(n,data)!=data for n,data in theirs.items()):continue
        known.update(theirs);lines+=[line for line in found if (f:=fields(line)) and f[:2]==(uid,str(total))];passes+=1
    return lines,passes

def publish(archive,m,state,item):
    from workers import image_details
    image=open_image(item["data"])
    if image is None:return False
    first=next(p["offset"] for p in state["packets"] if (f:=fields(p["line"])) and f[:2]==(item["uid"],str(item["total"])))
    name=f"image-{MODE.lower()}-{item['uid']}-{item['total']}"
    raw=archive/"imgdrop"/(name+("" if item["complete"] else "-partial")+(".jpg" if item["format"]=="jpeg" else ".png"))
    raw.parent.mkdir(exist_ok=True);raw.write_bytes(item["data"])
    out=archive/"images"/(name+(".png" if item["complete"] else "-partial.png"))
    temp=out.with_suffix(".tmp");image.save(temp,format="PNG");temp.replace(out)
    details=image_details(archive,m,first,MODE,item["complete"])
    details.update(best_effort=not item["complete"],packets_received=item["received"],packets_total=item["total"],other_passes_used=item.get("passes",0),
                   image_uid=item["uid"],original_file=str(raw),decoder="sm-ham-image-reconstruct "+COMMIT[:12],report_url=m.get("report_url"))
    atomic_json(out.with_suffix(".json"),details)      # the alert is queued once this exists
    latest=Path(config()["archive"]["latest"]);latest.mkdir(parents=True,exist_ok=True)
    link=latest/(archive.name+"-"+out.name)
    if (not m.get("test",False) or m.get("display_test_images",False)) and not link.exists() and not link.is_symlink():link.symlink_to(out)
    state["images"].append({"path":str(out),"offset":first,"mode":MODE,"complete":item["complete"],"best_effort":not item["complete"],"uid":item["uid"],"total":item["total"]})
    return True

def add_packets(archive,m,state,frames):
    """Append newly heard frames to the state and packets.log; True when there were any."""
    began=parse_time(m["actual_start_utc"]);new=False
    for when,frame in frames:
        line=packet_line(began+dt.timedelta(seconds=when),frame)
        if not line or any(p["hex"]==frame.hex() and abs(p["offset"]-when)<.05 for p in state["packets"][-400:]):continue
        state["packets"].append({"offset":round(when,3),"hex":frame.hex(),"line":line,"image":"IMG," in line});new=True
    if new:(archive/"packets.log").write_text("".join(p["line"]+"\n" for p in state["packets"]),encoding="utf-8")
    return new

def build_images(archive,m,state,finished):
    """Publish every image that is complete, and partial ones once the pass is over."""
    lines=[p["line"] for p in state["packets"] if p["image"]]
    if not lines:
        state["preview"]={"mode":MODE,"status":f"{len(state['packets'])} packets heard, none with image data","progress_percent":0,"updated_utc":iso(utcnow())}
        return
    with (archive/"decoder.log").open("a",encoding="utf-8") as log:items=reconstruct(lines,log)
    for item in items:
        same=lambda i:i["uid"]==item["uid"] and i["total"]==item["total"]
        shown=any(same(i) and (i["complete"] or not item["complete"]) for i in state["images"])
        if not shown and finished and not item["complete"] and not "(imported)" in m["satellite"]:
            extra,passes=other_passes(archive,lines,item["uid"],item["total"])
            if extra:item=dict(next(i for i in reconstruct(lines+extra) if same(i)),passes=passes)
        if not shown and (item["complete"] or finished):shown=publish(archive,m,state,item)
        state["preview"]={"mode":MODE,"progress_percent":round(100*item["received"]/item["total"],1),"best_effort":not item["complete"],"updated_utc":iso(utcnow()),
                          "status":f"{item['received']}/{item['total']} packets"+("; too few for a picture" if finished and not shown else "")}
        if shown:state["preview"]["path"]=next(i["path"] for i in reversed(state["images"]) if same(i))

def scan(archive,final=False):
    m=json.loads((archive/"manifest.json").read_text(encoding="utf-8"));wav=pass_source(archive,m)
    if not wav.exists() or "actual_start_utc" not in m:return
    statefile=archive/"decode-state.json"
    state=json.loads(statefile.read_text(encoding="utf-8")) if statefile.exists() else {"scan_offset_seconds":0,"images":[]}
    state.setdefault("packets",[])
    with wave.open(str(wav)) as w:total=w.getnframes()/w.getframerate()
    finished=m["state"] in ("recorded","partial","failed")
    if finished and state.get("finished_duration_seconds")==total and not final:return
    offset=state["scan_offset_seconds"]
    if not finished and total-offset<5:return
    try:
        new=bool(state.get("last_error"))
        while total-offset>0:
            end=min(total,offset+WINDOW)
            new=add_packets(archive,m,state,demodulate(wav,max(0,offset-OVERLAP),end)) or new
            offset=end;state["scan_offset_seconds"]=offset;atomic_json(statefile,state)
        if new or finished or not state.get("preview"):build_images(archive,m,state,finished)
        state.pop("last_error",None)
        if finished:state["finished_duration_seconds"]=total
    except Exception as exc:
        # Packets and audio are kept; the next scan tries again.
        if state.get("last_error")!=repr(exc):print("IMGDROP decode:",archive.name,repr(exc),flush=True)
        state["last_error"]=repr(exc)
    state["updated_utc"]=iso(utcnow());atomic_json(statefile,state)

# ---- files from elsewhere (`satmachine station imgdrop`) ---------------------
def read_file(path):
    """Packet lines of a SatNOGS data file (one frame, or many joined), audio file or TNC text log."""
    if path.suffix.lower() in (".wav",".ogg",".flac"):
        with sf.SoundFile(str(path)) as audio:length=len(audio)/audio.samplerate
        frames=[];start=0.
        while start<length:
            frames+=demodulate(path,max(0,start-OVERLAP),min(length,start+WINDOW));start+=WINDOW
        return [line for line in (packet_line(utcnow(),frame) for _,frame in frames) if line]
    data=path.read_bytes();parsed=g3ruh.parse(data) if data.count(b"IMG,")<2 else None
    if parsed:return [f"{parsed[0]}>{parsed[1]}:{printable(parsed[2])}"]
    return ["IMG,"+part for line in data.decode("utf-8","replace").splitlines() for part in line.split("IMG,")[1:]]

def import_files(paths,alert=False):
    """Reconstruct images from files into a new archive folder; `alert` lets the usual email go out."""
    files=[f for p in paths for f in (sorted(x for x in p.iterdir() if x.is_file()) if p.is_dir() else [p])]
    lines=[line for f in files for line in read_file(f)]
    sat=next(s for s in config()["satellites"] if s.get("modulation")==MODULATION);now=utcnow()
    archive=Path(config()["archive"]["root"])/now.strftime("%Y-%m-%d")/f"{sat['name']}_{sat['norad_id']}_import_{now:%Y%m%dT%H%M%S%fZ}"
    (archive/"images").mkdir(parents=True)
    m={"state":"recorded","recording_status":"Decoded from imported files, not received by this station","archive":str(archive),"satellite":sat["name"]+" (imported)","norad_id":sat["norad_id"],
       "nominal_frequency_hz":sat["frequency_hz"],"sstv_mode":MODE,"modulation":MODULATION,"report_url":None,"actual_start_utc":iso(now),"station":config()["station"],"test":not alert,"errors":[]}
    state={"scan_offset_seconds":0,"images":[],"packets":[{"offset":0.,"hex":"","line":line,"image":"IMG," in line} for line in lines]}
    (archive/"packets.log").write_text("".join(line+"\n" for line in lines),encoding="utf-8")
    build_images(archive,m,state,True)
    atomic_json(archive/"decode-state.json",state);atomic_json(archive/"manifest.json",m)      # manifest last: alerts start from it
    return archive,state

def command(args):
    print("decoder ready:",ensure_tool())
    if not args.files:return
    archive,state=import_files([Path(f).expanduser() for f in args.files],args.alert)
    print(state["preview"]["status"]);print("\n".join(i["path"] for i in state["images"]) or f"No image; packets are in {archive}")
