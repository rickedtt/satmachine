"""Scheduling and recovery helpers. Receive only."""
import argparse, datetime as dt, json, time
from station import config, db, iso, parse_time, utcnow, ROOT, HOME, local_zone,HOME
from skyfield.api import load, wgs84, EarthSatellite

def fresh(tle, now=None):
    now=now or utcnow()
    if not tle: return False
    sat=EarthSatellite(tle["line1"],tle["line2"],tle["name"],load.timescale(builtin=True))
    return abs((now-sat.epoch.utc_datetime()).total_seconds()) < 7*86400 and (now-parse_time(tle["fetched_utc"])).total_seconds()<7*86400

def predictions(event,tle,cfg):
    ts=load.timescale(builtin=True); site=cfg["station"]
    sat=EarthSatellite(tle["line1"],tle["line2"],tle["name"],ts)
    obs=wgs84.latlon(site["latitude"],site["longitude"],elevation_m=site["elevation_m"])
    begin=parse_time(event["start_utc"]); end=parse_time(event["end_utc"])
    times,codes=sat.find_events(obs,ts.from_datetime(begin-dt.timedelta(hours=2)),ts.from_datetime(end+dt.timedelta(hours=2)),altitude_degrees=site["radio_horizon_degrees"])
    rise=peak=None
    for t,code in zip(times,codes):
        when=t.utc_datetime()
        if code==0: rise=when;peak=None
        elif code==1 and rise is not None: peak=when
        elif code==2 and rise is not None and peak is not None:
            if when>begin and rise<end:
                alt=(sat-obs).at(ts.from_datetime(peak)).altaz()[0].degrees
                # Preserve whole boundary passes. Calendar date blocks remain provisional.
                yield (iso(rise),iso(peak),iso(when),float(alt),iso(rise-dt.timedelta(seconds=60)),iso(when+dt.timedelta(seconds=30)))
            rise=peak=None

def rebuild_passes(_):
    cfg=config()
    if not cfg["station"]["location_configured"]: raise RuntimeError("station location not configured")
    c=db(); now=utcnow()
    # Same process lock serializes overlapping refresh commands.
    from platform_support import locked
    with locked(HOME/"data/schedule.lock"):
        for event in c.execute("SELECT * FROM events WHERE status='active' AND end_utc>?",(iso(now),)).fetchall():
            tle=c.execute("SELECT * FROM tle WHERE norad_id=?",(event["norad_id"],)).fetchone()
            if not fresh(tle,now): print("stale/missing orbit; retained schedule",event["id"]);continue
            predicted=list(predictions(event,tle,cfg))
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT * FROM passes WHERE event_id=?",(event["id"],)).fetchall(); used=set()
            for vals in predicted:
                aos=parse_time(vals[0]); matches=[r for r in old if r["id"] not in used and abs((parse_time(r["aos_utc"])-aos).total_seconds())<600]
                if matches:
                    r=min(matches,key=lambda r:abs((parse_time(r["aos_utc"])-aos).total_seconds()));used.add(r["id"])
                    if r["status"] in ("scheduled","retry") and parse_time(r["record_start_utc"])>now:
                        c.execute("UPDATE passes SET aos_utc=?,tca_utc=?,los_utc=?,max_elevation_deg=?,record_start_utc=?,record_end_utc=? WHERE id=?",(*vals,r["id"]))
                elif parse_time(vals[5])>now:
                    c.execute("INSERT OR IGNORE INTO passes(event_id,aos_utc,tca_utc,los_utc,max_elevation_deg,record_start_utc,record_end_utc) VALUES(?,?,?,?,?,?,?)",(event["id"],*vals))
            for r in old:
                if r["id"] not in used and r["status"] in ("scheduled","retry"):
                    c.execute("UPDATE passes SET status=? WHERE id=?",("missed" if parse_time(r["record_end_utc"])<=now else "superseded",r["id"]))
            c.commit()
    print("schedule reconciled without deleting history")

def unit_active(pass_id):
    import process_registry
    return process_registry.running(f"pass-{pass_id}")

def launch(pass_id):
    """Start one recorder process for the pass; returns an error string or None."""
    import process_registry
    try:process_registry.start(f"pass-{pass_id}","receive","--pass-id",str(pass_id));return None
    except Exception as exc:return f"{type(exc).__name__}: {exc}"

def tick(_):
    c=db(); now=utcnow()
    c.execute("CREATE TABLE IF NOT EXISTS pass_attempts(pass_id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,last_attempt_utc TEXT,error TEXT)")
    c.commit()
    for r in c.execute("SELECT * FROM passes WHERE status='running'").fetchall():
        if not unit_active(r["id"]):
            if r["archive_path"]:
                try:
                    from pathlib import Path
                    mf=Path(r["archive_path"])/"manifest.json"
                    m=json.loads(mf.read_text(encoding="utf-8"))
                    if m.get("state") in ("recording","starting"):
                        m["state"]="partial";m["actual_end_utc"]=m.get("heartbeat_utc",iso(now));m.setdefault("errors",[]).append("Recorder disappeared; preserved audio and queued remaining window")
                        tmp=mf.with_suffix(".recovery.tmp");tmp.write_text(json.dumps(m,indent=2)+"\n",encoding="utf-8");tmp.replace(mf)
                except Exception as exc: print("recovery metadata:",repr(exc),flush=True)
            c.execute("UPDATE passes SET status=? WHERE id=?",("retry" if parse_time(r["record_end_utc"])>now else "failed",r["id"]))
    c.execute("UPDATE passes SET status='missed' WHERE status IN ('scheduled','retry') AND record_end_utc<=?",(iso(now),));c.commit()
    rows=c.execute("SELECT p.* FROM passes p JOIN events e ON e.id=p.event_id WHERE p.status IN ('scheduled','retry') AND e.status='active' AND p.record_start_utc<=? AND p.record_end_utc>? ORDER BY p.max_elevation_deg DESC",(iso(now),iso(now))).fetchall()
    for r in rows:
        if c.execute("SELECT 1 FROM passes WHERE status='running'").fetchone(): break
        if unit_active(r["id"]): continue
        attempt=c.execute("SELECT * FROM pass_attempts WHERE pass_id=?",(r["id"],)).fetchone()
        if attempt and attempt["last_attempt_utc"] and (now-parse_time(attempt["last_attempt_utc"])).total_seconds()<30: continue
        if attempt and attempt["attempts"]>=10:
            c.execute("UPDATE passes SET status='failed' WHERE id=?",(r["id"],));c.commit();continue
        c.execute("BEGIN IMMEDIATE")
        claimed=c.execute("UPDATE passes SET status='running' WHERE id=? AND status IN ('scheduled','retry')",(r["id"],)).rowcount
        if not claimed: c.rollback();continue
        c.execute("INSERT INTO pass_attempts(pass_id,attempts,last_attempt_utc) VALUES(?,1,?) ON CONFLICT(pass_id) DO UPDATE SET attempts=attempts+1,last_attempt_utc=excluded.last_attempt_utc",(r["id"],iso(now)));c.commit()
        error=launch(r["id"])
        if error:
            c.execute("UPDATE passes SET status='retry' WHERE id=?",(r["id"],))
            c.execute("UPDATE pass_attempts SET error=? WHERE pass_id=?",(error[-1000:],r["id"]));c.commit()
    c.close()

def daemon(_):
    print("receive-only controller: one-second scheduling and recovery",flush=True)
    while True:
        try: tick(None)
        except Exception as e: print("controller error:",e,flush=True)
        time.sleep(1)

def status(_):
    import pathlib, json, shutil
    from zoneinfo import ZoneInfo
    cfg=config();c=db();now=utcnow()
    devices=[]
    for p in pathlib.Path("/sys/bus/usb/devices").glob("*"):
        try:
            if (p/"idVendor").read_text(encoding="utf-8").strip()=="0bda" and (p/"idProduct").read_text(encoding="utf-8").strip() in ("2838","2832"):
                devices.append(p.name)
        except OSError:pass
    livepath=HOME/"data/live-status.json";live=json.loads(livepath.read_text(encoding="utf-8")) if livepath.exists() else {}
    age=(now-parse_time(live["updated_utc"])).total_seconds() if live.get("updated_utc") else None
    actual_recording=live.get("state")=="recording" and age is not None and age<10
    upcoming=c.execute("SELECT p.*,e.satellite FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status IN ('scheduled','retry') AND p.record_end_utc>? ORDER BY p.aos_utc LIMIT 1",(iso(now),)).fetchone()
    result={"receive_only":True,"usb_rtl_devices":devices,"recording_heartbeat_fresh":actual_recording,"tracking_heartbeat_fresh":live.get("state")=="tracking" and age is not None and age<10,"live_age_seconds":age,"last_live_state":live,"free_gib":shutil.disk_usage(HOME).free/1024**3,"location":cfg["station"],"next_pass":dict(upcoming) if upcoming else None}
    if upcoming:result["next_aos_local"]=parse_time(upcoming["aos_utc"]).astimezone(local_zone(cfg)).isoformat()
    for r in c.execute("SELECT norad_id,fetched_utc,line1,line2,name FROM tle"):result.setdefault("orbital_data",[]).append({"norad_id":r["norad_id"],"fresh":fresh(r),"fetched_utc":r["fetched_utc"]})
    c.close();print(json.dumps(result,indent=2))

def list_passes(_):
    from zoneinfo import ZoneInfo
    c=db();now=utcnow();z=local_zone()
    for r in c.execute("SELECT p.*,e.satellite FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.record_end_utc>? AND p.status NOT IN ('superseded','cancelled') ORDER BY p.aos_utc",(iso(now),)):
        print(r["id"],r["status"],r["satellite"],parse_time(r["aos_utc"]).astimezone(z).strftime("%Y-%m-%d %I:%M:%S %p %Z"),"to",parse_time(r["los_utc"]).astimezone(z).strftime("%I:%M:%S %p"),f"max={r['max_elevation_deg']:.1f} deg")
    c.close()

def images(args):
    from pathlib import Path
    from zoneinfo import ZoneInfo
    z=local_zone();today=utcnow().astimezone(z).date()
    results=[]
    for f in Path(config()["archive"]["root"]).glob("*/*/images/*.json"):
        try:
            m=json.loads(f.read_text(encoding="utf-8"))
            if m.get("test"):continue
            when=parse_time(m["reception_utc"]).astimezone(z)
            if args.today and when.date()!=today:continue
            results.append((when,f.with_suffix(".png"),m.get("satellite"),m.get("sstv_mode")))
        except Exception:pass
    for when,p,sat,mode in sorted(results,reverse=True)[:args.limit]:print(when.isoformat(),sat,mode,p)
    if not results:print("No received images found.")

def history(_):
    from pathlib import Path
    for p in sorted(Path(config()["archive"]["root"]).glob("*/*/manifest.json"),reverse=True):
        try:
            m=json.loads(p.read_text(encoding="utf-8"));print(m.get("actual_start_utc"),m["satellite"],m["state"],m.get("audio_duration_seconds"),p.parent)
        except Exception:pass

def redecode(args):
    from pathlib import Path
    from workers import scan_archive
    ar=Path(config()["archive"]["root"]).resolve();p=Path(args.archive).expanduser().resolve()
    if ar not in p.parents:raise ValueError("archive must be within the station archive")
    if not (p/"original.wav").exists():raise ValueError("original.wav missing")
    m=json.loads((p/"manifest.json").read_text(encoding="utf-8"))
    if m.get("state") in ("recording","starting"):raise ValueError("use the live decoder while capture is active")
    out=p/("redecode-"+utcnow().strftime("%Y%m%dT%H%M%S%fZ"));out.mkdir();(out/"images").mkdir()
    (out/"original.wav").symlink_to(p/"original.wav")
    if (p/"orbital-elements.txt").exists():(out/"orbital-elements.txt").symlink_to(p/"orbital-elements.txt")
    (out/"manifest.json").write_text(json.dumps(m,indent=2),encoding="utf-8")
    scan_archive(out,final=True);print(out)

CHECK_EVERY=23*3600;RETRY_MISSING=2*3600
def recently_checked(c,norad,now=None):
    """Once a day per satellite, whoever asks (timer, restart, button, CLI): CelesTrak blocks
    addresses that download too often. A satellite with no usable orbit is retried after 2 h."""
    now=now or utcnow();row=c.execute("SELECT checked_utc FROM orbital_checks WHERE norad_id=?",(norad,)).fetchone()
    if not row or not row[0]:return ""
    age=(now-parse_time(row[0])).total_seconds()
    usable=fresh(c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone(),now)
    limit=CHECK_EVERY if usable else RETRY_MISSING
    return f"checked {age/3600:.1f} h ago; next check in {(limit-age)/3600:.1f} h" if 0<=age<limit else ""

def refresh_tle(args):
    from station import fetch_tle
    cfg=config();c=db();failed=[]
    c.execute("CREATE TABLE IF NOT EXISTS orbital_checks(norad_id INTEGER PRIMARY KEY,checked_utc TEXT,outcome TEXT,detail TEXT)");c.commit()
    requested=[int(args.norad)] if args.norad else [s["norad_id"] for s in cfg["satellites"]]
    if not args.norad:
        requested=sorted(set(requested)|{r["norad_id"] for r in c.execute("SELECT DISTINCT norad_id FROM events WHERE status='active' AND end_utc>?",(iso(utcnow()),))})
    ts=load.timescale(builtin=True)
    for norad in requested:
        wait=recently_checked(c,norad)
        if wait:
            print("orbital data",norad,wait,flush=True)
            if not fresh(c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()):failed.append(norad)
            continue
        try:
            name,l1,l2,url=fetch_tle(norad)
            if int(l1[2:7])!=norad or int(l2[2:7])!=norad:raise ValueError("wrong NORAD identity in orbit response")
            sat=EarthSatellite(l1,l2,name,ts)
            if abs((utcnow()-sat.epoch.utc_datetime()).total_seconds())>7*86400:raise ValueError("downloaded orbital epoch is stale")
            for line in [l1,l2]:
                if len(line)!=69 or (sum(int(x) for x in line[:68] if x.isdigit())+line[:68].count("-"))%10!=int(line[68]):raise ValueError("invalid TLE checksum")
            cached=c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()
            if cached and fresh(cached):
                cached_sat=EarthSatellite(cached["line1"],cached["line2"],cached["name"],ts)
                if sat.epoch.utc_datetime()<cached_sat.epoch.utc_datetime()-dt.timedelta(seconds=1):
                    c.execute("INSERT OR REPLACE INTO orbital_checks VALUES(?,?,?,?)",(norad,iso(utcnow()),"retained_newer_cache","Source returned an older epoch; newer valid cache preserved"));c.commit();continue
            now=iso(utcnow())
            c.execute("INSERT OR REPLACE INTO orbital_checks VALUES(?,?,?,?)",(norad,now,"updated",url))
            c.execute("INSERT INTO tle VALUES(?,?,?,?,?,?) ON CONFLICT(norad_id) DO UPDATE SET name=excluded.name,line1=excluded.line1,line2=excluded.line2,fetched_utc=excluded.fetched_utc,source_url=excluded.source_url",(norad,name,l1,l2,now,url));c.commit()
            out=HOME/"data/tle"/f"{norad}.tle";tmp=out.with_suffix(".tmp");tmp.write_text(f"{name}\n{l1}\n{l2}\n",encoding="utf-8");tmp.replace(out)
            print("orbital data updated",norad,now,flush=True)
        except Exception as exc:
            cached=c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()
            c.execute("INSERT OR REPLACE INTO orbital_checks VALUES(?,?,?,?)",(norad,iso(utcnow()),"cached" if fresh(cached) else "unavailable",str(exc)[:1200]));c.commit()
            print("orbital refresh failed",norad,type(exc).__name__,"usable cached orbit:",fresh(cached),flush=True)
            if not fresh(cached):failed.append(norad)
    required={s["norad_id"] for s in c.execute("SELECT DISTINCT norad_id FROM events WHERE status='active' AND end_utc>?",(iso(utcnow()),))}
    required.add(int(cfg["receiver"].get("continuous_norad_id",57172)))
    try:
        selected=c.execute("SELECT norad_id FROM receiver_control WHERE id=1").fetchone()
        if selected:required.add(selected["norad_id"])
    except Exception:pass
    c.close()
    blocked=failed if args.norad else [n for n in failed if n in required]
    if blocked:raise RuntimeError("no usable orbit for required target(s) "+str(blocked))
    if failed:print("Optional catalog targets remain disabled until fresh orbital data is available:",failed,flush=True)
