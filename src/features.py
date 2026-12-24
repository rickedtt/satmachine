"""Receive-only dashboard controls; approved events use the existing scheduler."""
import datetime as dt,json,sqlite3
from station import db,config,utcnow,iso,parse_time,ROOT
from reliability import predictions,fresh,rebuild_passes
from preset_catalog import all_presets,resolve as resolve_preset
from decoder_registry import modes as decoder_modes,resolve as resolve_mode

MODES={57172:"Robot 36",25544:"PD120"}
def connection():
 c=db()
 c.executescript("""
 CREATE TABLE IF NOT EXISTS orbital_checks(norad_id INTEGER PRIMARY KEY,checked_utc TEXT,outcome TEXT,detail TEXT);
 CREATE TABLE IF NOT EXISTS receiver_control(id INTEGER PRIMARY KEY CHECK(id=1),norad_id INTEGER,frequency_hz INTEGER,satellite TEXT,mode TEXT,updated_utc TEXT);
 CREATE TABLE IF NOT EXISTS candidate_sources(candidate_id INTEGER,source_url TEXT,source_title TEXT,evidence TEXT,checked_utc TEXT,PRIMARY KEY(candidate_id,source_url));
 CREATE TABLE IF NOT EXISTS preset_selection(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT);
 CREATE TABLE IF NOT EXISTS receiver_setup(id INTEGER PRIMARY KEY CHECK(id=1),norad_id INTEGER,frequency_hz INTEGER,satellite TEXT,mode TEXT,updated_utc TEXT);
 CREATE TABLE IF NOT EXISTS event_candidates(id INTEGER PRIMARY KEY,satellite TEXT,norad_id INTEGER,start_utc TEXT,end_utc TEXT,frequency_hz INTEGER,mode TEXT,date_text TEXT,warnings TEXT,evidence TEXT,source_url TEXT,source_title TEXT,fingerprint TEXT UNIQUE,status TEXT DEFAULT 'pending',discovered_utc TEXT,updated_utc TEXT,approved_event_id INTEGER);
 """);return c
def satellites():
 return [dict(s,mode=MODES.get(int(s["norad_id"]),s.get("sstv_mode",""))) for s in config()["satellites"]]
def reception(norad,mode):
 """(mode, modulation, bandwidth) for an event: packet-image satellites and SSTV do not mix."""
 sat=next((s for s in satellites() if int(s["norad_id"])==int(norad)),{})
 modulation=sat.get("modulation","NFM")
 if modulation!="NFM":return sat["mode"],modulation,int(sat.get("bandwidth_hz",20000))
 if str(mode).upper()=="IMGDROP":raise ValueError("IMGDROP is only for satellites that send packet images")
 return mode,"NFM",20000
def payload():
 c=connection()
 try:
  candidates=[dict(r) for r in c.execute("SELECT * FROM event_candidates WHERE status='pending' ORDER BY id DESC LIMIT 50")]
  for item in candidates:item["sources"]=[dict(s) for s in c.execute("SELECT source_url,source_title FROM candidate_sources WHERE candidate_id=?",(item["id"],))]
  available=satellites()
  for sat in available:
   orbit=c.execute("SELECT * FROM tle WHERE norad_id=?",(sat["norad_id"],)).fetchone();sat["orbit_fresh"]=bool(orbit and fresh(orbit))
   sat["orbit_download_utc"]=orbit["fetched_utc"] if orbit else None
   sat["orbit_source"]=orbit["source_url"] if orbit else None
   sat["orbit_check"]=dict(c.execute("SELECT * FROM orbital_checks WHERE norad_id=?",(sat["norad_id"],)).fetchone() or {})
   if orbit:
    from skyfield.api import EarthSatellite,load
    sat["orbit_epoch_utc"]=iso(EarthSatellite(orbit["line1"],orbit["line2"],orbit["name"],load.timescale(builtin=True)).epoch.utc_datetime())
  selected=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
  return {"presets":all_presets(),"decoder_modes":decoder_modes(),"preset_selection":json.loads(selected[0]) if selected else {},"satellites":available,"setup":dict(c.execute("SELECT * FROM receiver_setup WHERE id=1").fetchone() or {}),"target":dict(c.execute("SELECT * FROM receiver_control WHERE id=1").fetchone() or {}),"candidates":candidates,"sources":[dict(r) for r in c.execute("SELECT * FROM source_checks ORDER BY id DESC LIMIT 8")]}
 finally:c.close()
def preset(norad=None,preset_id=None,mode=None):
 chosen=resolve_preset(preset_id or "sat-"+str(int(norad)))
 if mode:chosen=dict(chosen,mode=resolve_mode(mode)["id"])
 c=connection()
 with c:
  c.execute("INSERT OR REPLACE INTO receiver_setup VALUES(1,?,?,?,?,?)",(chosen.get("norad_id"),chosen["frequency_hz"],chosen["name"],chosen["mode"],iso(utcnow())))
  c.execute("INSERT OR REPLACE INTO preset_selection VALUES(1,?)",(json.dumps(chosen),))
 c.close();return {"message":"Preset loaded: "+chosen["name"]+" / "+chosen["modulation"]+" / "+chosen["mode"],**chosen}
def guard(c,now):
 row=c.execute("SELECT p.id FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND (p.status='running' OR (p.status IN ('scheduled','retry') AND p.record_start_utc<=? AND p.record_end_utc>?)) LIMIT 1",(iso(now+dt.timedelta(seconds=90)),iso(now))).fetchone()
 if row:raise RuntimeError("Reception is active or reserved within 90 seconds; target change blocked")
def track(norad,preset_id=None,mode=None):
 sat=next((s for s in satellites() if s["norad_id"]==int(norad)),None)
 if not sat:raise ValueError("Unknown satellite")
 if preset_id:
  selected=resolve_preset(preset_id)
  if selected.get("norad_id")!=int(norad) or selected["kind"]!="satellite":raise ValueError("Preset does not match the satellite")
  sat=dict(sat,frequency_hz=selected["frequency_hz"],mode=selected["mode"])
 if mode:sat=dict(sat,mode=resolve_mode(mode)["id"])
 c=connection();now=utcnow()
 try:
  c.execute("BEGIN IMMEDIATE");guard(c,now)
  tle=c.execute("SELECT * FROM tle WHERE norad_id=?",(int(norad),)).fetchone()
  if not tle or not fresh(tle,now):raise ValueError("Fresh orbital data required; refresh TLE first")
  event={"start_utc":iso(now+dt.timedelta(seconds=95)),"end_utc":iso(now+dt.timedelta(hours=36))}
  passes=[p for p in predictions(event,tle,config()) if parse_time(p[4])>now+dt.timedelta(seconds=90)]
  if not passes:
   c.execute("INSERT OR REPLACE INTO receiver_control VALUES(1,?,?,?,?,?)",(norad,sat["frequency_hz"],sat["name"],sat["mode"],iso(now)));c.commit()
   return {"message":sat["name"]+" tracking selected; no visible pass in the next 36 hours from this station", "pass_id":None}
  aos,tca,los,el,begin,end=passes[0]
  aos,tca,los,begin,end=map(parse_time,(aos,tca,los,begin,end))
  covered=c.execute("SELECT p.id,e.frequency_hz,e.sstv_mode FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND e.norad_id=? AND p.status IN ('scheduled','retry') AND abs(julianday(p.aos_utc)-julianday(?))*86400<600 LIMIT 1",(int(norad),iso(aos))).fetchone()
  frequency=sat["frequency_hz"];mode,modulation,bandwidth=reception(norad,sat["mode"])
  if covered:frequency=covered["frequency_hz"];mode=covered["sstv_mode"];pass_id=covered["id"]
  else:
   cur=c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,sstv_mode,modulation,bandwidth_hz,source_url,source_title,source_checked_utc,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(sat["name"],norad,iso(aos),iso(los),frequency,mode,modulation,bandwidth,"manual://dashboard/quick-select/"+iso(now),"Operator requested one-pass listening",iso(now),"Manual listening only; no claim of announced SSTV activity."))
   cur=c.execute("INSERT INTO passes(event_id,aos_utc,tca_utc,los_utc,max_elevation_deg,record_start_utc,record_end_utc) VALUES(?,?,?,?,?,?,?)",(cur.lastrowid,iso(aos),iso(tca),iso(los),el,iso(begin),iso(end)));pass_id=cur.lastrowid
  c.execute("INSERT OR REPLACE INTO receiver_control VALUES(1,?,?,?,?,?)",(norad,frequency,sat["name"],mode,iso(now)));c.commit()
  return {"message":sat["name"]+" tracking selected; next visible pass armed (transmission is not guaranteed)","pass_id":pass_id,"aos_utc":iso(aos),"frequency_hz":frequency,"mode":mode}
 except: c.rollback();raise
 finally:c.close()
def review(candidate_id,action,values):
 c=connection();now=utcnow()
 try:
  c.execute("BEGIN IMMEDIATE")
  row=c.execute("SELECT * FROM event_candidates WHERE id=?",(int(candidate_id),)).fetchone()
  if not row:raise ValueError("Unknown candidate")
  if row["status"]!="pending":return {"message":"Already reviewed","status":row["status"]}
  if action=="dismiss":
   c.execute("UPDATE event_candidates SET status='dismissed',updated_utc=? WHERE id=?",(iso(now),row["id"]));c.commit();return {"message":"Candidate dismissed"}
  if action!="approve":raise ValueError("Invalid review action")
  start=parse_time(values.get("start_utc") or row["start_utc"] or "")
  end=parse_time(values.get("end_utc") or row["end_utc"] or "")
  if end<=start or end<=now or end-start>dt.timedelta(days=31):raise ValueError("Require a future end and a valid event window up to 31 days")
  frequency=int(values.get("frequency_hz") or row["frequency_hz"])
  if not 24000000<=frequency<=1766000000:raise ValueError("Frequency outside this receiver range")
  mode=values.get("mode") or row["mode"]
  resolve_mode(mode);mode,modulation,bandwidth=reception(row["norad_id"],mode)
  # Identical approved/manual entries are linked rather than duplicated.
  existing=c.execute("SELECT id FROM events WHERE norad_id=? AND start_utc<=? AND end_utc>=? AND frequency_hz=? AND status='active'",(row["norad_id"],iso(start),iso(end),frequency)).fetchone()
  if existing:event_id=existing["id"]
  else:
   conflict=c.execute("SELECT id FROM events WHERE norad_id=? AND status='active' AND start_utc<? AND end_utc>?",(row["norad_id"],iso(end),iso(start))).fetchone()
   if conflict:raise ValueError("This overlaps an existing approved event; review its window before adding another")
   cur=c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,sstv_mode,modulation,bandwidth_hz,source_url,source_title,source_checked_utc,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(row["satellite"],row["norad_id"],iso(start),iso(end),frequency,mode,modulation,bandwidth,row["source_url"],row["source_title"],iso(now),"Dashboard-approved discovery. Original dates: "+str(row["date_text"])+". Warnings: "+str(row["warnings"])))
   event_id=cur.lastrowid
  c.execute("UPDATE event_candidates SET status='approved',approved_event_id=?,updated_utc=? WHERE id=?",(event_id,iso(now),row["id"]));c.commit()
 finally:c.close()
 rebuild_passes(None)
 return {"message":"Approved; existing scheduler reconciled","event_id":event_id}
