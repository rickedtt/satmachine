#!/usr/bin/env python3
"""Independent, resumable multi-image decoding and SMTP outbox."""
import argparse,contextlib,datetime as dt,hashlib,json,math,os,sqlite3,smtplib,ssl,sys,time,tomllib,traceback,wave
from pathlib import Path
from email.message import EmailMessage
from zoneinfo import ZoneInfo
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from sstv.decode import SSTVDecoder
from sstv import spec
import sstv.decode as decoder_module
decoder_module.log_message=lambda *a,**k: None
decoder_module.progress_bar=lambda *a,**k: None
from station import ROOT,HOME,DB_PATH,config,iso,parse_time,utcnow,local_zone,station_identity
from receive import atomic_json,safe_name

from pass_audio import source as pass_source
def image_details(archive,m,offset,mode,complete):
    when=parse_time(m["actual_start_utc"])+dt.timedelta(seconds=offset)
    elevation=None
    try:
        from skyfield.api import EarthSatellite,load,wgs84
        lines=(archive/"orbital-elements.txt").read_text(encoding="utf-8").splitlines();ts=load.timescale(builtin=True);sat=EarthSatellite(lines[1],lines[2],lines[0],ts);site=m.get("station",config()["station"])
        obs=wgs84.latlon(site["latitude"],site["longitude"],elevation_m=site["elevation_m"])
        elevation=float((sat-obs).at(ts.from_datetime(when)).altaz()[0].degrees)
    except Exception: pass
    return {"satellite":m["satellite"],"norad_id":m["norad_id"],"reception_utc":iso(when),"reception_local":when.astimezone(local_zone()).isoformat(),"nominal_frequency_hz":m["nominal_frequency_hz"],"sstv_mode":mode,"elevation_degrees":elevation,"signal_rms_dbfs":m.get("signal_rms_dbfs"),"signal_quality_note":"Receiver RMS dBFS only; not calibrated SNR or image quality","recording_status":m.get("recording_status",m["state"]),"audio_offset_seconds":offset,"complete_audio_available":complete and m.get("save_pass_audio",True),"test":m.get("test",False),"archive":str(archive)}

def publish_preview(archive,state,decoder,vis_end,header_start,mode,available,duration,forced):
    """Render only received audio using the existing decoder; leave originals untouched."""
    decoder.mode=mode
    image=decoder._draw_image(decoder._decode_image_data(vis_end))
    from PIL import ImageDraw
    received_rows=max(0,min(image.height,int(available/duration*image.height)-2))
    if received_rows<image.height:ImageDraw.Draw(image).rectangle((0,received_rows,image.width,image.height),fill=(10,15,20))
    out=archive/"live-preview.png";temp=out.with_suffix(".tmp");image.save(temp,format="PNG");temp.replace(out)
    state["preview"]={"path":str(out.resolve()),"mode":mode.NAME,"status":"receiving","progress_percent":round(min(99,max(0,available/duration*100)),1),"best_effort":forced,"header_offset_seconds":header_start,"updated_utc":iso(utcnow())}

def scan_archive(archive,final=False):
    from audio_access import audio_lock
    from pass_audio import release
    with audio_lock(archive):
        mf=archive/"manifest.json"
        manifest=json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else {}
        transient=manifest.get("save_pass_audio") is False
        if transient and not pass_source(archive,manifest).exists():return
        terminal=transient and manifest.get("state") in ("recorded","partial","failed")
        result=_scan_archive(archive,final or terminal)
        if terminal:release(archive,manifest)
        return result

def _scan_archive(archive,final=False):
    mf=archive/"manifest.json"
    m=json.loads(mf.read_text(encoding="utf-8"));wav=pass_source(archive,m)
    if not wav.exists() or "actual_start_utc" not in m:return
    if m.get("modulation")=="GFSK9600":
        from imgdrop import scan
        return scan(archive,final)
    expected=str(m.get("sstv_mode","")).replace("-","").upper()
    from platform_support import qsstv_available,tool_path
    if expected in ("PD120","PD180","PD240","BW24","ROBOT 24 B/W") and tool_path("sstv-decoder-bridge"):
        from pd_decoder import scan_pd
        return scan_pd(archive,final)
    from decoder_registry import key
    builtin=str(m.get("sstv_mode","")).strip().lower() in {mode.NAME.lower() for mode in spec.VIS_MAP.values()}
    # Without QSSTV, Auto falls back to the built-in colaclanth decoder below.
    if not builtin and not (key(m.get("sstv_mode","")) in ("auto","autodetect","eventdependent","") and not qsstv_available()):
        from general_decoder import scan_general
        return scan_general(archive,final)
    statefile=archive/"decode-state.json"
    state=json.loads(statefile.read_text(encoding="utf-8")) if statefile.exists() else {"scan_offset_seconds":0,"images":[]}
    with wave.open(str(wav)) as w: total=w.getnframes()/w.getframerate()
    finished=m["state"] in ("recorded","partial","failed")
    if finished and state.get("finished_duration_seconds")==total and not final:return
    offset=state["scan_offset_seconds"];had_error=False
    while total-offset>1:
        # Bounded memory and FFT work; resample the existing decoder input to 24 kHz.
        with sf.SoundFile(str(wav)) as source:
            rate=source.samplerate;source.seek(min(round(offset*rate),len(source)))
            samples=source.read(min(round(300*rate),len(source)-source.tell()),dtype="float32")
        if samples.ndim>1:samples=samples.mean(axis=1)
        gcd=math.gcd(rate,24000);samples=resample_poly(samples,24000//gcd,rate//gcd)
        decoder=SSTVDecoder.__new__(SSTVDecoder);decoder._audio_file=None;decoder._samples=samples;decoder._sample_rate=24000;decoder.mode=None
        log=(archive/"decoder.log").open("a",encoding="utf-8")
        try:
            with contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
                header=decoder._find_header()
                if header is None:
                    scanned=len(samples)/24000
                    offset+=max(0,scanned-1)
                    state["scan_offset_seconds"]=offset;atomic_json(statefile,state)
                    if scanned<299:break
                    continue
                header_start=offset+header/24000-spec.HDR_SIZE
                # The read window is bounded. If the file holds audio past this window,
                # re-read from the header so an image is never judged against a truncated
                # window (finished recordings would otherwise get a false partial).
                if header_start>offset+1 and offset+len(samples)/24000<total-.01:
                    offset=header_start-.5;continue
                vis_end=header+round(spec.VIS_BIT_SIZE*9*24000)
                forced=False;vis_error=None
                try:mode=decoder._decode_vis(header)
                except Exception as exc:
                    if "mode is unsupported (VIS:" in str(exc):
                        from general_decoder import scan_general
                        return scan_general(archive,final,force_auto=True)
                    vis_error=str(exc)
                    expected=str(m.get("sstv_mode","")).strip().lower()
                    mode=next((candidate for candidate in spec.VIS_MAP.values() if candidate.NAME.lower()==expected),None)
                    if mode is None:
                        log.write("Rejected header: "+vis_error+"\n");offset=max(offset+.5,header_start+1);state["scan_offset_seconds"]=offset;atomic_json(statefile,state);continue
                    forced=True
                    log.write("VIS decode failed; preserving forced partial as "+mode.NAME+": "+vis_error+"\n")
                duration=mode.LINE_TIME*mode.LINE_COUNT
                audio_complete=len(samples)>=vis_end+round((duration+.25)*24000)
                complete=audio_complete and not forced
                if not audio_complete and not finished:
                    available=max(0,len(samples)/24000-vis_end/24000)
                    if available>1:
                        publish_preview(archive,state,decoder,vis_end,header_start,mode,available,duration,forced)
                    else:
                        state["preview"]={"mode":mode.NAME,"status":"header detected; waiting for image lines","progress_percent":0,"updated_utc":iso(utcnow())}
                    state["scan_offset_seconds"]=max(offset,header_start-.05);atomic_json(statefile,state);break
                if any(abs(i["offset"]-header_start)<1 for i in state["images"]):
                    offset=max(offset+1,header_start+duration);continue
                decoder.mode=mode
                image=decoder._draw_image(decoder._decode_image_data(vis_end))
                # Offset remains stable across rescans; ledger also tolerates <1s drift.
                name="image-"+str(round(header_start*1000)).zfill(9)+(".png" if complete else "-partial.png")
                out=archive/"images"/name
                if not out.exists():
                    temp=out.with_suffix(".tmp");image.save(temp,format="PNG");temp.replace(out)
                metadata=image_details(archive,m,header_start,mode.NAME,complete)
                metadata.update({"best_effort":forced,"vis_error":vis_error})
                atomic_json(out.with_suffix(".json"),metadata)
                latest=Path(config()["archive"]["latest"]);latest.mkdir(parents=True,exist_ok=True)
                link=latest/(archive.name+"-"+name)
                if (not m.get("test",False) or m.get("display_test_images",False)) and not link.exists() and not link.is_symlink():link.symlink_to(out)
                state["preview"]={"path":str(out.resolve()),"mode":mode.NAME,"status":"complete" if complete else "partial / best effort","progress_percent":100 if audio_complete else round(max(0,(len(samples)-vis_end)/24000/duration*100),1),"best_effort":forced,"updated_utc":iso(utcnow())}
                state["images"].append({"path":str(out),"offset":header_start,"mode":mode.NAME,"complete":complete,"best_effort":forced,"vis_error":vis_error})
                offset=max(offset+1,header_start+spec.HDR_SIZE+9*spec.VIS_BIT_SIZE+duration-.2)
                state["scan_offset_seconds"]=offset;atomic_json(statefile,state)
        except Exception as exc:
            log.write("Decode error: "+repr(exc)+"\n")
            # Retain position for a retry rather than silently skipping an image.
            had_error=True;state["last_error"]=repr(exc);atomic_json(statefile,state);break
        finally:log.close()
    if finished and not had_error:
        state["finished_duration_seconds"]=total
    state["updated_utc"]=iso(utcnow());atomic_json(statefile,state)

def decoder_loop(once=False,archive=None):
    while True:
        paths=[Path(archive)] if archive else sorted(Path(config()["archive"]["root"]).glob("*/*"))
        for p in paths:
            try:
                if (p/"manifest.json").exists():scan_archive(p,final=bool(archive))
            except Exception as exc:print("decoder worker:",p,repr(exc),flush=True)
        if once:return
        time.sleep(2)

def outbox():
    p=HOME/"data/notifications.sqlite3";c=sqlite3.connect(p,timeout=15);c.row_factory=sqlite3.Row;c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS messages(key TEXT PRIMARY KEY,kind TEXT,payload TEXT,attachment TEXT,state TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,next_utc TEXT,last_error TEXT,sent_utc TEXT)")
    c.commit();return c

def enqueue(c,key,kind,payload,attachment=None):
    c.execute("INSERT OR IGNORE INTO messages(key,kind,payload,attachment,next_utc) VALUES(?,?,?,?,?)",(key,kind,json.dumps(payload),str(attachment) if attachment else None,iso(utcnow())));c.commit()

def collect_notifications(c):
    for mf in Path(config()["archive"]["root"]).glob("*/*/manifest.json"):
        try:
            m=json.loads(mf.read_text(encoding="utf-8"));p=mf.parent
            if m.get("test") or "TEST" in m.get("satellite",""):continue
            key=str(p)
            if "actual_start_utc" in m:enqueue(c,key+":start","reception_started",m)
            if m["state"] in ("recorded","partial","failed"):enqueue(c,key+":end","recording_"+m["state"] if m.get("save_pass_audio",True) else "reception_ended",m)
            for image in (p/"images").glob("*.png"):
                side=image.with_suffix(".json")
                if side.exists():enqueue(c,key+":"+image.name,"image",json.loads(side.read_text(encoding="utf-8")),image)
        except Exception as exc:print("notification collection:",repr(exc),flush=True)
    # Report startup failures that may not have produced an archive.
    station=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True);station.row_factory=sqlite3.Row
    for r in station.execute("SELECT p.*,e.satellite,e.norad_id,e.frequency_hz nominal_frequency_hz,e.sstv_mode FROM passes p JOIN events e ON e.id=p.event_id WHERE p.status IN ('failed','missed') AND e.status='active'"):
        enqueue(c,f"pass:{r['id']}:{r['status']}","pass_"+r["status"],dict(r))
    station.close()
    import shutil
    free=shutil.disk_usage(HOME).free/1024**3
    if free<3:
        enqueue(c,"storage-low:"+utcnow().strftime("%Y-%m-%d"),"storage_low",{"satellite":"STATION STORAGE","norad_id":None,"actual_start_utc":iso(utcnow()),"state":f"Only {free:.2f} GiB free; recording requires 2 GiB plus full-pass capacity. No files deleted."})

def mail_config():
    p=HOME/"config/mail.toml"
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
class DeliveryUncertain(RuntimeError): pass
class DeliveryRejected(RuntimeError): pass

def send_message(row,cfg):
    secret=Path(cfg["password_file"]).expanduser()
    if os.name=="posix" and secret.stat().st_mode & 0o077:raise RuntimeError("SMTP password file must be mode 600")
    password=secret.read_text(encoding="utf-8").strip()
    if not password:raise RuntimeError("SMTP credential empty")
    data=json.loads(row["payload"]);when=data.get("reception_utc",data.get("actual_start_utc",data.get("aos_utc",iso(utcnow()))));local=parse_time(when).astimezone(local_zone());call=station_identity()[0];packets=data.get("sstv_mode")=="IMGDROP"
    msg=EmailMessage();msg["From"]=cfg["sender"];msg["To"]=cfg["recipient"];msg["Subject"]=f"{call or 'SATMACHINE'} {'IMGDROP' if packets else 'SSTV'}: {row['kind']} — {data.get('satellite','station')} — {local:%b %d %I:%M %p %Z}"
    msg["Message-ID"]="<"+hashlib.sha256(row["key"].encode()).hexdigest()+"@satmachine.local>"
    lines=[f"Satellite: {data.get('satellite','unknown')}",f"NORAD ID: {data.get('norad_id','unknown')}",f"Reception local time: {local.isoformat()}",f"Frequency: {data.get('nominal_frequency_hz','unavailable')} Hz",f"{'Image' if packets else 'SSTV'} mode: {data.get('sstv_mode','unavailable')}",f"Elevation: {data.get('elevation_degrees',data.get('current_elevation_degrees','unavailable'))}",f"Signal level RMS dBFS (not SNR): {data.get('signal_rms_dbfs','unavailable')}",f"Recording status: {data.get('recording_status',data.get('state',data.get('status','unavailable')))}",f"Archive: {data.get('archive',data.get('archive_path','see station archive'))}"]
    if data.get("event_notes"):lines.append("Event caveats: "+data["event_notes"])
    if data.get("errors"):lines.append("Errors: "+str(data["errors"]))
    if data.get("reception_time_basis"):lines.append("Reception time basis: "+data["reception_time_basis"])
    if packets and row["kind"]=="image":
        lines.append(f"Reception time (UTC): {parse_time(when):%Y-%m-%d %H:%M:%S}")
        lines.append(f"Image packets: {data.get('packets_received')} of {data.get('packets_total')}"+(" (partial picture)" if data.get("best_effort") else "")+(f"; gaps filled from {data['other_passes_used']} earlier pass(es)" if data.get("other_passes_used") else ""))
        if data.get("report_url"):lines.append("Reception report and commemorative certificate (file it yourself): "+data["report_url"])
    msg.set_content("\n".join(lines))
    if row["attachment"]:
        img=Path(row["attachment"]);msg.add_attachment(img.read_bytes(),maintype="image",subtype="png",filename=img.name)
    smtp=smtplib.SMTP_SSL(cfg["host"],cfg.get("port",465),timeout=25,context=ssl.create_default_context())
    try:
        smtp.login(cfg["sender"],password)
        try: smtp.send_message(msg)
        # smtplib errors subclass OSError, so a server *reply* must be classified
        # before the broad clause: 5xx is a definite rejection, 4xx is retried.
        except smtplib.SMTPRecipientsRefused as exc:
            codes=[code for code,_ in exc.recipients.values()]
            if codes and all(500<=code<600 for code in codes):raise DeliveryRejected("SMTP server rejected all recipients: "+str(codes)) from exc
            raise
        except smtplib.SMTPResponseException as exc:
            if 500<=exc.smtp_code<600:raise DeliveryRejected(f"SMTP server rejected the message ({exc.smtp_code})") from exc
            raise
        except (smtplib.SMTPServerDisconnected,TimeoutError,OSError) as exc:
            raise DeliveryUncertain("SMTP submission outcome unknown; review Message-ID before retry") from exc
    finally: smtp.close()

def mail_tick(c,transport=send_message):
    cfg=mail_config()
    if not cfg.get("enabled") or not Path(cfg.get("password_file","/nonexistent")).expanduser().exists():return
    for row in c.execute("SELECT * FROM messages WHERE state='pending' AND next_utc<=? ORDER BY next_utc LIMIT 10",(iso(utcnow()),)).fetchall():
        # Mark in flight before SMTP. Ambiguous crash outcomes are retained for manual review.
        claimed=c.execute("UPDATE messages SET state='sending',attempts=attempts+1 WHERE key=? AND state='pending'",(row["key"],)).rowcount;c.commit()
        if not claimed:continue
        try:
            transport(row,cfg)
            c.execute("UPDATE messages SET state='sent',sent_utc=?,last_error=NULL WHERE key=?",(iso(utcnow()),row["key"]))
        except DeliveryUncertain:
            c.execute("UPDATE messages SET state='uncertain',last_error='SMTP submission outcome unknown; review before retry to avoid duplicates' WHERE key=?",(row["key"],))
        except DeliveryRejected as exc:
            c.execute("UPDATE messages SET state='rejected',last_error=? WHERE key=?",(str(exc)[:500],row["key"]))
        except Exception as exc:
            delay=min(3600,30*2**min(row["attempts"],7));c.execute("UPDATE messages SET state='pending',next_utc=?,last_error=? WHERE key=?",(iso(utcnow()+dt.timedelta(seconds=delay)),type(exc).__name__+": delivery failed; see provider/account setup",row["key"]))
        c.commit()

def mail_loop(once=False):
    c=outbox()
    c.execute("UPDATE messages SET state='uncertain',last_error='Worker stopped during SMTP submission; review before retry to avoid duplicates' WHERE state='sending'");c.commit()
    while True:
        try:
            collect_notifications(c)
            mail_tick(c)
        except Exception as exc:print("mail worker:",type(exc).__name__,flush=True)
        if once:return
        time.sleep(5)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("task",choices=["decode","mail"]);p.add_argument("--once",action="store_true");p.add_argument("--archive");a=p.parse_args()
    decoder_loop(a.once,a.archive) if a.task=="decode" else mail_loop(a.once)
