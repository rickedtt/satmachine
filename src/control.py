"""One control API for the desktop window, the CLI and the legacy web page. Receive only.

Database-only actions (presets, tracking, review, settings) run here directly. Actions that
start or stop processes are sent to the engine as commands in HOME/data/engine.sqlite3.
"""
import datetime as dt,json,os,re,shutil,sqlite3,sys,time,tomllib
from pathlib import Path
from station import CONFIG_PATH,DB_PATH,HOME,ROOT,config,iso,local_zone,parse_time,utcnow

ENGINE_DB=HOME/"data/engine.sqlite3"
ENGINE_STATUS=HOME/"data/engine-status.json"
LIVE=HOME/"data/live-status.json"
WINDOW_PATH=HOME/"config/window.json"
ON_CLOSE=("ask","keep","stop")
MAIL_PATH=HOME/"config/mail.toml"
ENGINE_COMMANDS=("listen","stop_listen","speaker_on","speaker_off","refresh","discover","shutdown","ensure_tracker")

# ---- engine commands --------------------------------------------------------
def engine_db():
    ENGINE_DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(ENGINE_DB,timeout=10);c.row_factory=sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS commands(id INTEGER PRIMARY KEY,name TEXT NOT NULL,args TEXT,created_utc TEXT,state TEXT DEFAULT 'pending',result TEXT,done_utc TEXT)")
    return c

def engine_status():
    try:
        data=json.loads(ENGINE_STATUS.read_text(encoding="utf-8"))
        data["fresh"]=time.time()-data.get("updated",0)<5
        return data
    except (OSError,ValueError):return {"fresh":False,"children":{}}

def engine_running():
    from platform_support import pid_alive
    try:pid=json.loads(ENGINE_STATUS.read_text(encoding="utf-8")).get("pid")
    except (OSError,ValueError):pid=None
    return bool(pid and pid_alive(pid) and engine_status()["fresh"])

def current_instance_id():
    """The running engine generation's ID, or None when no live engine has published one."""
    if not engine_running():return None
    value=engine_status().get("instance_id")
    return value if isinstance(value,str) and value else None

def start_engine(wait=5):
    """Start the background engine if it is not running (detached from this window)."""
    if engine_running():return False
    import subprocess,process_registry
    from platform_support import popen_kwargs,IS_WIN
    log=process_registry.log_path("engine")
    kwargs=popen_kwargs()
    if not IS_WIN:kwargs["start_new_session"]=True
    with log.open("a",encoding="utf-8") as out:
        subprocess.Popen(engine_argv(),stdout=out,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,cwd=str(HOME),env=process_registry.child_env(SATMACHINE_LOG=str(log)),**kwargs)
    deadline=time.monotonic()+wait
    while time.monotonic()<deadline and not engine_running():time.sleep(.2)
    return True

def engine_argv():
    if getattr(sys,"frozen",False):return [sys.executable,"engine"]
    return [sys.executable,"-m","satmachine","engine"]

def send(name,wait=10.,**args):
    """Queue an engine command and wait for its result message."""
    if name not in ENGINE_COMMANDS:raise ValueError("Unknown engine command")
    if "instance_id" in args:raise ValueError("instance_id is set by the control API, not the caller")
    if not engine_running():
        if name=="shutdown":return {"message":"Station engine is not running"}
        start_engine()
    instance=current_instance_id()
    if not instance:
        if name=="shutdown":return {"message":"Station engine is not running"}
        raise RuntimeError("Station engine is not running; inspect the engine log")
    c=engine_db()
    try:
        cur=c.execute("INSERT INTO commands(name,args,created_utc) VALUES(?,?,?)",(name,json.dumps(dict(args,instance_id=instance)),iso(utcnow())));c.commit();cid=cur.lastrowid
        deadline=time.monotonic()+wait
        while time.monotonic()<deadline:
            row=c.execute("SELECT state,result FROM commands WHERE id=?",(cid,)).fetchone()
            if row["state"]!="pending":
                result=json.loads(row["result"] or "{}")
                if row["state"]=="error":raise RuntimeError(result.get("error","Engine command failed"))
                return result
            time.sleep(.1)
        return {"message":"Command queued; the station engine has not answered yet"}
    finally:c.close()

def engine_present():
    """True while the engine process may still hold the receiver. Unlike engine_running() this stays
    true while the engine is busy (its status goes stale) and until it has stopped its children."""
    from platform_support import pid_alive
    status=engine_status();pid=status.get("pid");updated=status.get("updated") or 0
    return bool(pid and updated and time.time()-updated<120 and pid_alive(pid))

def stop_engine(wait=90,starting=0):
    """Stop the engine and return only once the receiver is free for other programs.

    starting: seconds to wait for an engine that is still being launched. Raises RuntimeError
    if something is still running afterwards."""
    import process_registry as registry
    end=time.monotonic()+starting
    while time.monotonic()<end and not engine_present():time.sleep(.2)
    was_running=engine_present();sent=False;end=time.monotonic()+wait
    while engine_present() and time.monotonic()<end:
        if not sent and current_instance_id():
            try:send("shutdown");sent=True
            except RuntimeError:pass                      # the engine was replaced meanwhile: ask the new one
        time.sleep(.2)
    if engine_present():raise RuntimeError(f"The station engine did not stop within {wait} s, so the SDR may still be in use. Open the logs from the Station tab")
    # An engine that crashed or was killed leaves its children, and so the SDR, running. Only ask them
    # through their stop files: a leftover PID file may name an unrelated program after a restart.
    left=[n for n in registry.names() if registry.running(n)]
    for name in left:registry.stop_file(name).write_text("stop",encoding="utf-8")
    end=time.monotonic()+min(wait,20);waiting=left
    while waiting and time.monotonic()<end:
        time.sleep(.2);waiting=[n for n in waiting if registry.running(n)]
    for name in left:
        if name not in waiting:registry.forget(name)
    if waiting:raise RuntimeError("Still running: "+", ".join(waiting)+". The SDR may still be in use")
    return {"message":"Station stopped; the SDR is free for other programs" if was_running or left else "Station engine is not running"}

# ---- what closing the window does -------------------------------------------
def on_close():
    """'ask' (default), 'keep' the engine receiving in the background, or 'stop' it and free the SDR."""
    try:value=json.loads(WINDOW_PATH.read_text(encoding="utf-8")).get("on_close")
    except (OSError,ValueError,AttributeError):value=None
    return value if value in ON_CLOSE else "ask"

def set_on_close(value):
    if value not in ON_CLOSE:raise ValueError("Choose ask, keep or stop")
    WINDOW_PATH.parent.mkdir(parents=True,exist_ok=True)
    tmp=WINDOW_PATH.with_suffix(".tmp");tmp.write_text(json.dumps({"on_close":value})+"\n",encoding="utf-8");tmp.replace(WINDOW_PATH)

# ---- status -----------------------------------------------------------------
def live():
    try:return json.loads(LIVE.read_text(encoding="utf-8"))
    except (OSError,ValueError):return {"state":"idle"}

def status():
    """Receiver state for the window and the web page (same fields as the old /api/status)."""
    data=live();now=dt.datetime.now(dt.timezone.utc)
    if data.get("state") in ("recording","tracking","monitoring"):
        age=(now-parse_time(data["updated_utc"])).total_seconds() if data.get("updated_utc") else 99
        if age>10:data["state"]="stale — check receiver"
    else:
        data["last_tuned_frequency_hz"]=data.pop("tuned_frequency_hz",None)
        data.pop("doppler_hz",None);data["state"]="idle";data["signal_rms_dbfs"]=None;data["spectrum_dbfs"]=[];data["last_capture_satellite"]=data.get("satellite");data["satellite"]="None active"
    try:
        c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True)
        r=c.execute("SELECT e.satellite,p.aos_utc,e.frequency_hz FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status IN ('scheduled','retry') AND p.record_end_utc>? ORDER BY p.aos_utc LIMIT 1",(iso(now),)).fetchone();c.close()
        if r:
            data["next_pass_local"]=r[0]+" "+parse_time(r[1]).astimezone(local_zone()).strftime("%b %d %I:%M %p %Z")
            data["next_pass_utc"]=r[1]
            if data["state"]=="idle":data["state"]="armed";data["satellite"]=r[0];data["planned_frequency_hz"]=r[2]
    except (sqlite3.Error,OSError,ValueError):pass
    try:
        mail=tomllib.loads(MAIL_PATH.read_text(encoding="utf-8"))
        data["email_status"]="enabled" if mail.get("enabled") and Path(mail["password_file"]).expanduser().exists() else "not set up"
    except (OSError,ValueError,KeyError):data["email_status"]="not set up"
    from station_speaker import level
    from pass_audio import saving
    engine=engine_status();children=engine.get("children",{})
    data.update(engine_running=engine["fresh"],engine=engine,station_speaker=bool(children.get("speaker",{}).get("running")),
                listening=bool(children.get("manual",{}).get("running")),station_volume=level(),next_pass_save_audio=saving(HOME),
                free_gib=shutil.disk_usage(HOME).free/1024**3,timezone=str(local_zone()))
    which="manual" if engine.get("listening") else "tracker"
    child=children.get(which,{})
    err=(child.get("last_error") or {}).get("message","")
    if engine["fresh"] and err and not child.get("running") and data.get("state") in ("idle","armed",None):
        data["receiver_error"]=err
        data["state"]="no receiver" if err.startswith("No receiver connected") else which+" error"
        retry=child.get("retry_in");data["receiver_note"]=err+(f" · retry in {retry} s" if retry else "")
    if data.get("state") not in ("recording","tracking","monitoring","armed"):
        chosen=selection(listening=bool(engine.get("listening")))
        if chosen:
            # Show what the receiver will tune to, even before a receiver is connected.
            data.update(satellite=chosen["name"],planned_frequency_hz=chosen["frequency_hz"],selected_mode=chosen.get("mode"))
    return data

def selection(listening=False):
    """The target chosen in the window (newest of: satellite tracked, preset loaded), or None."""
    try:
        c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True,timeout=3);c.row_factory=sqlite3.Row
        try:
            rows=[]
            for table in ("receiver_control","receiver_setup"):
                try:r=c.execute(f"SELECT satellite,frequency_hz,mode,updated_utc FROM {table} WHERE id=1").fetchone()
                except sqlite3.OperationalError:r=None
                if r and r["frequency_hz"]:rows.append(r)
            if listening:
                try:p=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
                except sqlite3.OperationalError:p=None
                if p:
                    p=json.loads(p[0])
                    if p.get("kind")=="terrestrial":return {"name":p["name"],"frequency_hz":p["frequency_hz"],"mode":p.get("mode")}
        finally:c.close()
    except (sqlite3.Error,ValueError):return None
    if not rows:return None
    r=max(rows,key=lambda r:r["updated_utc"] or "")
    return {"name":r["satellite"],"frequency_hz":r["frequency_hz"],"mode":r["mode"]}

def controls():
    from features import payload
    return payload()

def globe():
    from globe import position_payload
    return position_payload()

def decode():
    from dashboard import decode_payload
    return decode_payload()

def images(limit=12):
    latest=Path(config()["archive"]["latest"])
    if not latest.exists():return []
    items=sorted(latest.glob("*.png"),key=lambda p:p.lstat().st_mtime,reverse=True)[:limit]
    return [p for p in items if p.exists()]

def audio_chunk(cursor=0,session=""):
    from audio_monitor import chunk
    return chunk(LIVE,config()["archive"]["root"],cursor,session)

# ---- receiver actions -------------------------------------------------------
def preset(norad_id=None,preset_id=None,mode=None):
    from features import preset as choose
    return choose(norad_id,preset_id,mode)

def track(norad_id,preset_id=None,mode=None):
    from features import track as arm
    result=arm(norad_id,preset_id,mode)
    try:send("ensure_tracker",wait=3)
    except RuntimeError:pass
    return result

def _terrestrial_choice():
    from features import connection,guard
    c=connection()
    try:
        guard(c,utcnow());chosen=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone()
    finally:c.close()
    if not chosen or json.loads(chosen[0])["kind"]!="terrestrial":raise ValueError("Choose a ham-band preset first")
    from decoder_registry import resolve
    preset=json.loads(chosen[0]);resolve(preset["mode"]);return preset

def listen():
    _terrestrial_choice()
    return send("listen",wait=15)

def tune_ham(preset_id,mode=None):
    """Choose a ham preset; while listening the receiver retunes in place, otherwise listening starts."""
    result=preset(preset_id=preset_id,mode=mode)
    engine=engine_status()
    if engine.get("children",{}).get("manual",{}).get("running"):
        return dict(result,message="Retuning to "+result["name"])
    if engine.get("listening"):   # listening was asked for but no receiver is connected yet
        return dict(result,message=f"Tuned to {result['name']}; listening starts when a receiver is connected")
    return dict(result,message=listen()["message"])

def stop_listen():
    return send("stop_listen",wait=20)

def set_recording(enabled,session=None):
    from ham_record import request
    current=live()
    request(current,session or current.get("ham_session"),enabled,utcnow())
    return {"message":"Recording "+("starting" if enabled else "stopping")}

def set_save_wav(enabled):
    from pass_audio import set_saving
    set_saving(HOME,enabled)
    return {"message":"From the next pass · "+("recording on: audio saved and images decoded" if enabled else "recording off: images still decode, audio not saved")}

def speaker(enabled=None,volume=None):
    from station_speaker import level_file
    if volume is not None:
        volume=float(volume)
        if not 0<=volume<=1:raise ValueError("Invalid speaker level")
        level_file().write_text(str(volume),encoding="utf-8")
    if enabled is not None:
        if type(enabled) is not bool:raise ValueError("Invalid speaker setting")
        if enabled and live().get("state") not in ("monitoring","recording"):raise ValueError("Select a ham frequency or wait for a pass")
        return send("speaker_on" if enabled else "speaker_off")
    return {"message":"Station speaker level updated"}

def review(candidate_id,action,values=None):
    from features import review as decide
    return decide(candidate_id,action,values or {})

def refresh():return send("refresh")
def discover():return send("discover")

# ---- settings ---------------------------------------------------------------
def _toml_value(v):
    if isinstance(v,bool):return "true" if v else "false"
    if isinstance(v,(int,float)):return repr(v)
    if isinstance(v,str):return json.dumps(v,ensure_ascii=False)
    if isinstance(v,list):return "["+", ".join(_toml_value(x) for x in v)+"]"
    raise TypeError("Unsupported setting value: "+repr(v))

def dump_toml(data):
    """Write the station's TOML shape: top-level keys, tables and arrays of tables."""
    lines=[f"{k}={_toml_value(v)}" for k,v in data.items() if not isinstance(v,dict) and not (isinstance(v,list) and v and isinstance(v[0],dict))]
    for k,v in data.items():
        if isinstance(v,dict):
            lines+=["",f"[{k}]"]+[f"{a}={_toml_value(b)}" for a,b in v.items()]
        elif isinstance(v,list) and v and isinstance(v[0],dict):
            for item in v:lines+=["",f"[[{k}]]"]+[f"{a}={_toml_value(b)}" for a,b in item.items()]
    return "\n".join(lines).lstrip("\n")+"\n"

def write_toml(path,data,header=""):
    """Atomic replace with a .bak copy of the previous file; the result must parse."""
    path=Path(path);text=(header+"\n" if header else "")+dump_toml(data)
    tomllib.loads(text)
    if path.exists():shutil.copy2(path,path.with_suffix(path.suffix+".bak"))
    tmp=path.with_suffix(".tmp");tmp.write_text(text,encoding="utf-8");tmp.replace(path)

def update_toml(path,updates):
    """Merge {table: {key: value}} into a TOML file and save it with a backup."""
    path=Path(path);data=tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for table,values in updates.items():
        if isinstance(values,dict):data.setdefault(table,{}).update(values)
        else:data[table]=values
    write_toml(path,data,"# SATMACHINE settings (saved by the program; previous copy in .bak)")
    return data

def load_settings():
    with CONFIG_PATH.open("rb") as handle:return tomllib.load(handle)

SETTINGS={"station":{"latitude":(float,-90,90),"longitude":(float,-180,180),"elevation_m":(float,-500,9000),
    "location_configured":(bool,),"grid_square":(str,),"callsign":(str,),"place":(str,),"timezone":(str,),"radio_horizon_degrees":(float,-5,45)},
  "receiver":{"shared_stream":(bool,),"continuous_norad_id":(int,1,999999),"sdr_driver":(str,),"sdr_args":(str,),"bias_tee":(bool,),"device_serial":(str,),"gain_mode":(str,),
    "gain_db":(float,0,60),"ppm":(int,-500,500),"iq_sample_rate":(int,225001,3200000),"audio_sample_rate":(int,8000,96000),"minimum_free_gib":(float,0,10000)},
  "archive":{"root":(str,),"latest":(str,)}}

def validate_settings(updates):
    clean={}
    for table,values in updates.items():
        if table not in SETTINGS or not isinstance(values,dict):raise ValueError("Unknown settings section: "+str(table))
        for key,value in values.items():
            if key not in SETTINGS[table]:raise ValueError(f"Unknown setting {table}.{key}")
            kind,*limits=SETTINGS[table][key]
            if kind is bool:
                if type(value) is not bool:raise ValueError(f"{table}.{key} must be true or false")
            else:
                try:value=kind(value)
                except (TypeError,ValueError):raise ValueError(f"{table}.{key} must be a {kind.__name__}") from None
                if limits and not limits[0]<=value<=limits[1]:raise ValueError(f"{table}.{key} must be between {limits[0]} and {limits[1]}")
            if kind is str:value=value.strip()
            clean.setdefault(table,{})[key]=value
    rx=clean.get("receiver",{})
    if "sdr_driver" in rx:
        rx["sdr_driver"]=rx["sdr_driver"].lower() or "auto"
        if not rx["sdr_driver"].replace("_","").isalnum():raise ValueError("receiver.sdr_driver must be auto or a SoapySDR driver name")
    if "gain_mode" in rx and rx["gain_mode"] not in ("auto","manual"):raise ValueError("receiver.gain_mode must be auto or manual")
    if "iq_sample_rate" in rx or "audio_sample_rate" in rx:
        current=load_settings().get("receiver",{});iq=rx.get("iq_sample_rate",current.get("iq_sample_rate",240000));audio=rx.get("audio_sample_rate",current.get("audio_sample_rate",48000))
        if iq%audio:raise ValueError("IQ sample rate must be a whole multiple of the audio sample rate")
    tz=clean.get("station",{}).get("timezone")
    if tz:
        from zoneinfo import ZoneInfo
        try:ZoneInfo(tz)
        except Exception:raise ValueError("Unknown time zone: "+tz) from None
    grid=clean.get("station",{}).get("grid_square")
    if grid:
        import maidenhead;clean["station"]["grid_square"]=maidenhead.normalize(grid)
    for key in ("callsign","place"):
        if len(clean.get("station",{}).get(key,""))>80:raise ValueError(key+" is too long")
    return clean

def save_settings(updates):
    clean=validate_settings(updates)
    for key in ("root","latest"):
        if key in clean.get("archive",{}):Path(clean["archive"][key]).expanduser().mkdir(parents=True,exist_ok=True)
    update_toml(CONFIG_PATH,clean)
    return {"message":"Settings saved (previous copy kept as station.toml.bak)"}

def location():
    """(configured, latitude, longitude, grid_square) from station.toml."""
    st=load_settings().get("station",{})
    return bool(st.get("location_configured")),st.get("latitude"),st.get("longitude"),st.get("grid_square","")

def set_grid(grid):
    """Set the station location from a Maidenhead locator (centre of the square)."""
    import maidenhead
    grid=maidenhead.normalize(grid);lat,lon=maidenhead.to_latlon(grid)
    save_settings({"station":{"latitude":lat,"longitude":lon,"grid_square":grid,"location_configured":True}})
    return {"message":f"Station location set to {grid} ({lat:.5f}, {lon:.5f})","grid_square":grid,"latitude":lat,"longitude":lon}

def email_settings():
    try:data=tomllib.loads(MAIL_PATH.read_text(encoding="utf-8"))
    except (OSError,ValueError):data={}
    data["password_saved"]=Path(str(data.get("password_file","~/nonexistent"))).expanduser().exists()
    return data

def setup_email(sender,recipient,host="smtp.gmail.com",port=465,password=None,enabled=True):
    """Save SMTP settings; the password goes to its own file (mode 600 on Linux), never into TOML."""
    for value in (sender,recipient):
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",str(value or "")):raise ValueError("Enter valid email addresses")
    port=int(port)
    if not 0<port<65536:raise ValueError("Invalid SMTP port")
    secret=HOME/"config/smtp-password"
    if password:
        tmp=secret.with_suffix(".tmp")
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w") as handle:handle.write(password.strip())
        tmp.replace(secret)
    if enabled and not secret.exists():raise ValueError("Enter the SMTP (app) password")
    write_toml(MAIL_PATH,{"enabled":bool(enabled),"sender":sender,"recipient":recipient,"host":str(host),"port":port,"password_file":str(secret)},"# Email notices (saved by SATMACHINE)")
    return {"message":"Email "+("enabled" if enabled else "saved (off)")}

def sdr_receivers():
    """Receivers found and the one in use (enumeration only; the radio is never opened)."""
    import sdr_devices
    return sdr_devices.summary(config())

# ---- health check -----------------------------------------------------------
def doctor():
    """List of (check, ok, detail). Reads only; never opens the radio."""
    from platform_support import qsstv_available,tool_path
    out=[];add=lambda name,ok,detail="":out.append((name,bool(ok),detail))
    add("Python 3.11+",sys.version_info>=(3,11),sys.version.split()[0])
    add("Station folder",os.access(HOME,os.W_OK),str(HOME))
    add("Program files",(ROOT/"config/presets.json").exists(),str(ROOT))
    try:cfg=config();add("Station settings",True,str(CONFIG_PATH))
    except Exception as exc:cfg=None;add("Station settings",False,f"{type(exc).__name__}: {exc}")
    if cfg:
        add("Station location set",cfg["station"].get("location_configured"),"Settings tab → Station location")
        add("Time zone",True,str(local_zone(cfg)))
    import sdr_devices
    try:sdr=sdr_devices.summary(cfg or {})
    except Exception as exc:sdr={"devices":[],"choice":{"backend":"rtl","label":"RTL-SDR","reason":type(exc).__name__},"soapysdr":False}
    choice=sdr["choice"];rtl=choice["backend"]=="rtl"
    for name in ("rtl_tcp","rtl_fm"):
        path=tool_path(name);add(name,path or not rtl,path or ("not found: install the RTL-SDR tools" if rtl else "not needed for "+choice["label"]))
    if "sdrplay" in sdr:
        sp=sdr["sdrplay"];add("SDRplay API, service and SoapySDRPlay3",sp["ok"],"ready" if sp["ok"] else sp["advice"])
    add("SoapySDR (receivers other than RTL-SDR)",sdr["soapysdr"] or rtl,"available" if sdr["soapysdr"] else "not installed"+("" if rtl else ": needed for "+choice["label"]))
    add("PD decoder bridge (optional)",True,tool_path("sstv-decoder-bridge") or "not installed: PD modes use other decoders")
    add("QSSTV (optional, Linux)",True,"installed" if qsstv_available() else "not installed: Auto uses the built-in decoder")
    from imgdrop import tool_file
    add("MARINA image decoder",True,"installed" if tool_file().is_file() else "not downloaded yet: `satmachine station imgdrop`, or by itself on the first MARINA pass")
    add("SDR receiver",sdr["devices"],(", ".join(d["label"] for d in sdr["devices"]) or "none found")+" · using "+choice["label"]+" ("+choice["reason"]+")")
    try:
        import sounddevice;add("Audio output",True,str(sounddevice.query_devices(kind="output")["name"]))
    except Exception as exc:add("Audio output",False,type(exc).__name__+": "+str(exc)[:80])
    free=shutil.disk_usage(HOME).free/1024**3;add("Free storage",free>=3,f"{free:.1f} GiB")
    add("Station engine",engine_running(),"running" if engine_running() else "stopped: run `satmachine start`")
    try:
        from reliability import fresh
        c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True);c.row_factory=sqlite3.Row
        rows=c.execute("SELECT * FROM tle").fetchall();c.close()
        stale=[r["name"] for r in rows if not fresh(r)]
        add("Orbital data (Keps)",rows and not stale,f"{len(rows)} satellites"+(", stale: "+", ".join(stale) if stale else ""))
    except (sqlite3.Error,OSError) as exc:add("Orbital data (Keps)",False,"none yet: refresh Keps")
    mail=email_settings();add("Email notices",True,"enabled" if mail.get("enabled") and mail["password_saved"] else "off")
    return out
