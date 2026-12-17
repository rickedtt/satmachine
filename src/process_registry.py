"""Named station child processes tracked by PID files in HOME/data/run (replaces systemd units).

A child is `satmachine run <module> ...` with its output in HOME/data/logs/<name>.log.
Stopping writes a stop file that the child watches, because Windows has no SIGTERM for
console-less children; a child that ignores it is terminated after the timeout.
"""
import datetime as dt,json,os,subprocess,sys,threading,time
from pathlib import Path
from station import HOME
from platform_support import kill_pid,pid_alive,popen_kwargs,IS_WIN

def run_dir():
    path=HOME/"data/run";path.mkdir(parents=True,exist_ok=True);return path
def log_path(name):
    path=HOME/"data/logs";path.mkdir(parents=True,exist_ok=True);return path/(name+".log")
def pid_file(name):return run_dir()/(name+".json")
def error_file(name):return run_dir()/(name+".error")

def report_error(exc):
    """Called in a child that is failing: keep its error for the engine status and the window."""
    stop=os.environ.get("SATMACHINE_STOP")
    if not stop:return
    try:
        path=Path(stop).with_suffix(".error")
        path.write_text(json.dumps({"message":str(exc) or type(exc).__name__,"type":type(exc).__name__,"time":time.time()}),encoding="utf-8")
    except OSError:pass

def last_error(name):
    try:return json.loads(error_file(name).read_text(encoding="utf-8"))
    except (OSError,ValueError):return None

def clear_error(name):
    try:error_file(name).unlink()
    except OSError:pass
def stop_file(name):return run_dir()/(name+".stop")

def command(module,*args):
    """argv that runs a station module in a fresh interpreter (or the frozen program)."""
    if getattr(sys,"frozen",False):return [sys.executable,"run",module,*args]
    return [sys.executable,"-m","satmachine","run",module,*args]

_exits={}
_procs={}  # children started by this process: poll() them so none is left a zombie

def child_env(**extra):
    """Environment for station children: same station folder, and the package importable from any cwd."""
    env=dict(os.environ,SATMACHINE_HOME=str(HOME),PYTHONUNBUFFERED="1",**extra)
    try:
        import satmachine
        parent=str(Path(satmachine.__file__).resolve().parents[1])
        env["PYTHONPATH"]=os.pathsep.join(x for x in (parent,env.get("PYTHONPATH","")) if x)
    except ImportError:pass
    return env

def info(name):
    try:return json.loads(pid_file(name).read_text(encoding="utf-8"))
    except (OSError,ValueError):return None

def _matches(data):
    """Guard against PID reuse on Linux by checking the command line."""
    pid=data.get("pid")
    if not pid_alive(pid):return False
    if IS_WIN or not Path(f"/proc/{pid}/cmdline").exists():return True
    try:return data.get("module","") in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
    except OSError:return True

def running(name):
    proc=_procs.get(name)
    if proc is not None:
        if proc.poll() is None:return True
        _exits[name]=_procs.pop(name).returncode;forget(name);return False
    data=info(name)
    return bool(data and _matches(data))

def exit_code(name):
    """Exit code of a child this process started and that has ended, else None."""
    if name in _procs:running(name)
    return _exits.pop(name,None)

def pid(name):
    data=info(name)
    return data["pid"] if data and _matches(data) else None

def names(prefix=""):
    return sorted(p.stem for p in run_dir().glob(prefix+"*.json"))

def start(name,module,*args,env=None):
    """Start a child unless one with this name already runs; returns its Popen (or None if adopted)."""
    if running(name):return None
    try:stop_file(name).unlink()
    except FileNotFoundError:pass
    log=log_path(name);environment=child_env(SATMACHINE_LOG=str(log),SATMACHINE_STOP=str(stop_file(name)),**(env or {}))
    with log.open("a",encoding="utf-8") as out:
        out.write(f"--- {dt.datetime.now().isoformat(timespec='seconds')} start {module} {' '.join(args)}\n");out.flush()
        proc=subprocess.Popen(command(module,*args),stdout=out,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,env=environment,cwd=str(HOME),**popen_kwargs())
    _procs[name]=proc
    tmp=pid_file(name).with_suffix(".tmp")
    tmp.write_text(json.dumps({"pid":proc.pid,"module":module,"args":list(args),"started":time.time()}),encoding="utf-8");tmp.replace(pid_file(name))
    return proc

def forget(name):
    for p in (pid_file(name),stop_file(name)):
        try:p.unlink()
        except FileNotFoundError:pass

def stop(name,timeout=10):
    """Graceful stop through the stop file, then terminate. Returns True if it was running."""
    proc=_procs.pop(name,None);data=info(name)
    if proc is not None and proc.poll() is not None:proc=None
    if not data or (proc is None and not _matches(data)):
        forget(name);return False
    stop_file(name).write_text("stop",encoding="utf-8")
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if proc is not None and proc.poll() is not None:break
        if proc is None and not pid_alive(data["pid"]):break
        time.sleep(.1)
    else:
        kill_pid(data["pid"])
        if proc is not None:
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill()
    forget(name);return True

def watch_stop_file(path=None,interval=.5):
    """Child side: turn the stop file into SIGINT for the main thread (graceful shutdown)."""
    path=path or os.environ.get("SATMACHINE_STOP")
    if not path:return
    import _thread,signal
    def poll():
        while True:
            if os.path.exists(path):
                # A real SIGINT wakes sleeping calls on Linux; Windows gets the simulated one.
                if IS_WIN:_thread.interrupt_main(signal.SIGINT)
                else:os.kill(os.getpid(),signal.SIGINT)
                return
            time.sleep(interval)
    threading.Thread(target=poll,name="stop-file",daemon=True).start()
