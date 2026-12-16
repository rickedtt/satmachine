"""Cross-platform helpers (Linux and Windows). Receive only: nothing here can transmit."""
import contextlib,json,os,secrets,shutil,signal,socket,subprocess,sys,tempfile,time
from pathlib import Path

IS_WIN=os.name=="nt"
EXE=".exe" if IS_WIN else ""

def home():
    from station import HOME
    return HOME

def runtime_dir():
    """Private per-user folder for transient audio and control files."""
    if not IS_WIN:
        base=os.environ.get("XDG_RUNTIME_DIR")
        if base:return Path(base)
        candidate=Path(f"/run/user/{os.getuid()}")
        if candidate.is_dir() and os.access(candidate,os.W_OK):return candidate
    path=Path(tempfile.gettempdir())/("satmachine-"+(os.environ.get("USERNAME","user") if IS_WIN else str(os.getuid())))
    path.mkdir(mode=0o700,exist_ok=True)
    return path

# ---- file locks -------------------------------------------------------------
def lock(handle,exclusive=True,blocking=True):
    """flock on Linux; a one-byte msvcrt lock on Windows (shared locks become exclusive)."""
    if IS_WIN:
        import msvcrt
        while True:
            try:
                handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1);return
            except OSError:
                if not blocking:raise BlockingIOError("file is locked by another process")
                time.sleep(.1)
    import fcntl
    fcntl.flock(handle,(fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)|(0 if blocking else fcntl.LOCK_NB))

def unlock(handle):
    if IS_WIN:
        import msvcrt
        try:handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        except OSError:pass
        return
    import fcntl
    fcntl.flock(handle,fcntl.LOCK_UN)

@contextlib.contextmanager
def locked(path,exclusive=True,blocking=True):
    with open(path,"a",encoding="utf-8") as handle:
        lock(handle,exclusive,blocking)
        try:yield handle
        finally:unlock(handle)

# ---- external tools ---------------------------------------------------------
def tool_path(name):
    """Find a helper program: station tools folder, bundled tools, source build, then PATH."""
    from station import ROOT
    exe=name+EXE;places=[home()/"tools"/exe,home()/"tools"/name/exe]
    if getattr(sys,"frozen",False):places.append(Path(sys.executable).parent/"tools"/exe)
    places.append(ROOT/"tools"/exe)
    if name=="sstv-decoder-bridge":places.append(ROOT/"tools/decoder-bridge/target/release"/exe)
    for place in places:
        if place.is_file():return str(place)
    return shutil.which(name)

def qsstv_binary():
    for place in (home()/"tools/qsstv/AppRun",home()/"tools/squashfs-root/AppRun"):
        if place.is_file():return place
    return None

def qsstv_available():
    return not IS_WIN and qsstv_binary() is not None

_SANDBOX={}
def sandbox_prefix(*writable):
    """bubblewrap isolation for QSSTV when it works (Ubuntu 24.04+ AppArmor may block it)."""
    if IS_WIN:return []
    if "ok" not in _SANDBOX:
        tool=shutil.which("bwrap");ok=False
        if tool:
            try:ok=subprocess.run([tool,"--ro-bind","/","/","--dev","/dev","--unshare-net","true"],capture_output=True,timeout=10).returncode==0
            except (OSError,subprocess.SubprocessError):ok=False
        if not ok:print("bubblewrap unavailable or blocked; running QSSTV without the sandbox",flush=True)
        _SANDBOX.update(ok=ok,tool=tool)
    if not _SANDBOX["ok"]:return []
    args=[_SANDBOX["tool"],"--ro-bind","/","/","--dev","/dev","--unshare-net","--die-with-parent","--tmpfs","/tmp"]
    for path in writable:args+=["--bind",str(path),str(path)]
    return args

# ---- child processes --------------------------------------------------------
def popen_kwargs():
    """Hide console windows on Windows; give children their own group for clean stops."""
    if IS_WIN:return {"creationflags":subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP}
    return {}

def stop_child(proc,timeout=5):
    """Ask an external tool to stop (SIGINT on Linux), then force it."""
    if proc is None or proc.poll() is not None:return
    try:
        if IS_WIN:proc.terminate()
        else:proc.send_signal(signal.SIGINT)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill();proc.wait()
    except OSError:pass

def pid_alive(pid):
    if not pid or pid<=0:return False
    if IS_WIN:
        import ctypes
        k=ctypes.windll.kernel32;h=k.OpenProcess(0x1000,False,int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:return False
        code=ctypes.c_ulong();k.GetExitCodeProcess(h,ctypes.byref(code));k.CloseHandle(h)
        return code.value==259  # STILL_ACTIVE
    try:os.kill(pid,0)
    except ProcessLookupError:return False
    except PermissionError:return True
    return True

def kill_pid(pid):
    try:
        if IS_WIN:
            subprocess.run(["taskkill","/F","/T","/PID",str(pid)],capture_output=True,**popen_kwargs())
        else:os.kill(pid,signal.SIGTERM)
    except (OSError,subprocess.SubprocessError):pass

# ---- shared IQ feed between the tracker and pass recorders -----------------
def _info(path):return Path(str(path)+".json")

def stream_server(path):
    """Listener for the recording feed: a UNIX socket on Linux, loopback TCP plus token on Windows."""
    path=Path(path)
    if IS_WIN:
        listener=socket.socket();listener.bind(("127.0.0.1",0));token=secrets.token_hex(16)
        tmp=_info(path).with_suffix(".tmp");tmp.write_text(json.dumps({"port":listener.getsockname()[1],"token":token}),encoding="utf-8");tmp.replace(_info(path))
    else:
        if path.exists():path.unlink()
        listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);listener.bind(str(path));os.chmod(path,0o600);token=None
    listener.listen(2);listener.settimeout(1)
    return listener,token

def stream_close(path):
    for p in (Path(path),_info(path)):
        try:p.unlink()
        except OSError:pass

def stream_connect(path,timeout=8):
    """Returns (socket, token); the token goes in the handshake (None on Linux)."""
    if IS_WIN:
        info=json.loads(_info(path).read_text(encoding="utf-8"))
        return socket.create_connection(("127.0.0.1",info["port"]),timeout=timeout),info["token"]
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);sock.settimeout(timeout);sock.connect(str(path))
    return sock,None

# ---- keep the computer awake while the station runs -------------------------
@contextlib.contextmanager
def keep_awake(why="Unattended satellite pass reception"):
    proc=None
    if IS_WIN:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000|0x00000001)  # ES_CONTINUOUS|ES_SYSTEM_REQUIRED
    elif shutil.which("systemd-inhibit"):
        try:proc=subprocess.Popen(["systemd-inhibit","--what=sleep","--who=SATMACHINE","--why="+why,"--mode=block","sleep","infinity"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError:proc=None
    try:yield
    finally:
        if IS_WIN:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        if proc:proc.terminate();proc.wait()
