"""SATMACHINE background engine: one process that supervises the station (replaces systemd).

Children (HOME/data/logs/<name>.log): tracker, decoder, notify, manual (ham listening),
speaker, one recorder per pass (through reliability.tick) and the refresh/discovery jobs.
Commands arrive in HOME/data/engine.sqlite3; status goes to HOME/data/engine-status.json.
Receive only.
"""
import datetime as dt,hmac,json,os,secrets,signal,sys,threading,time
from station import HOME,config,ensure_home,iso,utcnow
import process_registry as registry
import platform_support as ps

CHILDREN={"decoder":("workers","decode"),"notify":("workers","mail"),"tracker":("continuous",),
          "manual":("manual_receive",),"speaker":("station_speaker",),"refresh":("refresh",),"discovery":("discovery",)}
ALWAYS=("decoder","notify")
REFRESH_EVERY=24*3600;DISCOVERY_EVERY=3600;FIRST_JOBS=180

def have_orbits():
    """False on a fresh install (no Keps yet): then the first refresh runs at once, not after FIRST_JOBS."""
    import sqlite3
    from station import DB_PATH
    try:
        c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True,timeout=3)
        try:return c.execute("SELECT COUNT(*) FROM tle").fetchone()[0]>0
        finally:c.close()
    except sqlite3.Error:return False

class Child:
    def __init__(self):self.started=0.;self.wall_started=0.;self.failures=0;self.next_try=0.;self.last_exit=None;self.restarts=0

class Engine:
    def __init__(self,children=None,timers=True,tick=True,clock=time.monotonic):
        self.children=dict(children or CHILDREN);self.state={n:Child() for n in self.children}
        self.clock=clock;self.stop=threading.Event();self.listening=False;self.timers=timers;self.tick_passes=tick
        self.instance_id=secrets.token_hex(16)   # this engine generation; every external command must name it
        now=clock();self.next_job={"refresh":now+(0 if timers and not have_orbits() else FIRST_JOBS),"discovery":now+FIRST_JOBS};self.last_tick=0.
        self.adopted=[n for n in list(self.children)+registry.names("pass-") if registry.running(n)]
        for name in self.adopted:
            if name in self.state:self.state[name].started=now
        if registry.running("manual"):self.listening=True

    # -- children ---------------------------------------------------------------
    def running(self,name):return registry.running(name)

    def launch(self,name):
        module,*args=self.children[name];state=self.state[name]
        registry.start(name,module,*args);state.started=self.clock();state.wall_started=time.time();state.restarts+=1
        print("started",name,flush=True)

    def supervise(self,name):
        """Keep a child running; back off (5 s doubling to 5 min) after quick failures."""
        state=self.state[name]
        if self.running(name):
            if state.started and self.clock()-state.started>60:registry.clear_error(name)
            return
        if state.started:
            code=registry.exit_code(name);state.last_exit=code
            ran=self.clock()-state.started;state.started=0.
            state.failures=1 if ran>60 else state.failures+1
            state.next_try=self.clock()+min(300,5*2**(state.failures-1))
            print(f"{name} exited ({code}); retry in {state.next_try-self.clock():.0f} s",flush=True)
            return
        if self.clock()>=state.next_try:
            self.launch(name)

    def waiting_for_receiver(self,name):
        """The child's last run failed only because no receiver is plugged in (so retrying is right)."""
        err=registry.last_error(name);state=self.state[name]
        return bool(err and str(err.get("message","")).startswith("No receiver connected") and err.get("time",0)>=state.wall_started-1)

    def halt(self,name,timeout=10):
        state=self.state.get(name)
        if registry.stop(name,timeout) and state:print("stopped",name,flush=True)
        if state:state.started=0.

    def tracker_wanted(self):
        try:return bool(config()["receiver"].get("shared_stream",False))
        except Exception:return False

    # -- commands ---------------------------------------------------------------
    def check_instance(self,args):
        """Refuse a command not addressed to this engine generation (missing, null, empty, wrong type or old ID)."""
        given=args.get("instance_id") if isinstance(args,dict) else None
        if not isinstance(given,str) or not given or not hmac.compare_digest(given.encode(),self.instance_id.encode()):
            raise PermissionError("Command is not for this station engine instance; it was refused")

    def command(self,name,args):
        self.check_instance(args)
        if name=="listen":
            if self.running("manual"):raise RuntimeError("Ham-band reception is already active; stop it before starting another")
            self.halt("tracker",15);self.listening=True;self.launch("manual")
            if "speaker" in self.children and not self.running("speaker"):self.launch("speaker")
            return {"message":"Starting ham reception with station speakers"}
        if name=="stop_listen":
            self.listening=False;self.halt("manual",20);registry.clear_error("manual")
            return {"message":"Ham listening stopped. Satellite tracking resuming"}
        if name=="speaker_on":
            if not self.running("speaker"):self.launch("speaker")
            return {"message":"Station speakers on"}
        if name=="speaker_off":
            self.halt("speaker",5);return {"message":"Station speakers off"}
        if name in ("refresh","discover"):
            job="refresh" if name=="refresh" else "discovery"
            if not self.running(job):self.launch(job)
            return {"message":"Keps refresh started. Each satellite is downloaded at most once a day; valid cache is retained on failures" if job=="refresh" else "Discovery started; results appear as pending review"}
        if name=="ensure_tracker":
            if self.tracker_wanted() and not self.listening:self.state["tracker"].next_try=0
            return {"message":"Tracking"}
        if name=="shutdown":
            self.stop.set();return {"message":"Station engine stopping"}
        raise ValueError("Unknown command "+name)

    def commands(self):
        from control import engine_db
        c=engine_db()
        try:
            for row in c.execute("SELECT * FROM commands WHERE state='pending' ORDER BY id").fetchall():
                try:result=self.command(row["name"],json.loads(row["args"] or "null"));state="done"
                except Exception as exc:result={"error":str(exc)};state="error"
                c.execute("UPDATE commands SET state=?,result=?,done_utc=? WHERE id=?",(state,json.dumps(result),iso(utcnow()),row["id"]))
            c.execute("DELETE FROM commands WHERE state!='pending' AND done_utc<?",(iso(utcnow()-dt.timedelta(days=1)),));c.commit()
        finally:c.close()

    # -- main loop --------------------------------------------------------------
    def step(self):
        self.commands()
        for name in ALWAYS:
            if name in self.children:self.supervise(name)
        if "manual" in self.children and self.listening and not self.running("manual"):
            if self.waiting_for_receiver("manual"):self.supervise("manual")   # keep listening; retry with back-off
            else:
                self.listening=False;self.state["manual"].started=0.  # ended itself (pass due) or failed
                print("ham listening ended; tracking resumes",flush=True)
        if "tracker" in self.children:
            if self.tracker_wanted() and not self.listening:self.supervise("tracker")
            elif self.running("tracker") and not self.listening:self.halt("tracker")
        if self.timers:
            for job,every in (("refresh",REFRESH_EVERY),("discovery",DISCOVERY_EVERY)):
                if job in self.children and self.clock()>=self.next_job[job]:
                    if not self.running(job):self.launch(job)
                    self.next_job[job]=self.clock()+every
        if self.tick_passes and self.clock()-self.last_tick>=1:
            import reliability
            try:reliability.tick(None)
            except Exception as exc:print("scheduler error:",type(exc).__name__,exc,flush=True)
            self.last_tick=self.clock()
        self.write_status()

    def write_status(self):
        now=self.clock();names=list(self.children)+[n for n in registry.names("pass-") if n not in self.children]
        children={n:{"running":self.running(n),"pid":registry.pid(n),"restarts":self.state[n].restarts if n in self.state else 0,
                     "last_exit":self.state[n].last_exit if n in self.state else None,"last_error":registry.last_error(n),
                     "retry_in":max(0,round(self.state[n].next_try-now)) if n in self.state and not self.running(n) else 0} for n in names}
        data={"pid":os.getpid(),"instance_id":self.instance_id,"updated":time.time(),"updated_utc":iso(utcnow()),"home":str(HOME),"listening":self.listening,"children":children,
              "next_refresh_in":round(self.next_job["refresh"]-now),"next_discovery_in":round(self.next_job["discovery"]-now)}
        path=HOME/"data/engine-status.json";tmp=path.with_name(path.name+f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data,indent=1),encoding="utf-8");tmp.replace(path)

    def shutdown(self):
        for name in ["manual","speaker","tracker",*registry.names("pass-"),*[n for n in self.children if n not in ("manual","speaker","tracker")]]:
            if self.running(name):self.halt(name,20 if name.startswith("pass-") else 10)
        path=HOME/"data/engine-status.json"
        try:data=json.loads(path.read_text(encoding="utf-8"));data.update(updated=0,stopped_utc=iso(utcnow()));path.write_text(json.dumps(data),encoding="utf-8")
        except (OSError,ValueError):pass

    def run(self,interval=.5):
        try:
            while not self.stop.is_set():
                try:self.step()
                except Exception as exc:print("engine error:",type(exc).__name__,exc,flush=True)
                self.stop.wait(interval)
        finally:self.shutdown()

def main():
    ensure_home()
    lock=(HOME/"data/engine.lock").open("a",encoding="utf-8")
    try:ps.lock(lock,blocking=False)
    except (BlockingIOError,OSError):
        print("SATMACHINE engine is already running",flush=True);return 0
    engine=Engine()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *a:engine.stop.set())
    registry.watch_stop_file()
    print("SATMACHINE engine started (receive only); station folder",HOME,flush=True)
    if engine.adopted:print("adopted running:",", ".join(engine.adopted),flush=True)
    with ps.keep_awake():engine.run()
    print("SATMACHINE engine stopped",flush=True)
    ps.unlock(lock);lock.close();return 0

if __name__=="__main__":sys.exit(main())
