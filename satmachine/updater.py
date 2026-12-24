"""Check GitHub for a newer SATMACHINE release and install it. Receive-only program; this
module only downloads the published release files over HTTPS and never touches the radio.

Every release carries SHA256SUMS.txt (written by CI). A download is installed only when its
size matches the release listing and its SHA-256 matches that file.

  Windows (installed .exe): download SATMACHINE-Setup-<v>.exe, verify it, stop the engine,
      run the installer silently and let it reopen the program (/relaunch=1).
  Linux/other (pip or pipx install): download the wheel, verify it, stop the engine,
      upgrade the program's own environment with pip, start the engine again.

Station data (SATMACHINE_HOME: settings, database, images, audio) lives outside the program
folder and is never touched by an update.
"""
import hashlib,json,os,re,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path

REPO="rickedtt/satmachine"
API=f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES=f"https://github.com/{REPO}/releases"
ALLOWED_HOSTS=("https://github.com/","https://api.github.com/","https://objects.githubusercontent.com/","https://release-assets.githubusercontent.com/")
SUMS="SHA256SUMS.txt"
CHECK_EVERY=24*3600
RETRY_BUILDING=3600       # a release whose files are still being built is looked at again after this
TIMEOUT=30

class UpdateError(RuntimeError):pass

# ---- versions ---------------------------------------------------------------
def parse_version(text):
    """'v0.4.1' -> (0,4,1); pre-release suffixes sort before the release."""
    m=re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(.*)$",str(text).strip())
    if not m:raise UpdateError(f"Unrecognised version {text!r}")
    return (int(m[1]),int(m[2]),int(m[3] or 0),0 if m[4] else 1)

def current_version():
    import satmachine;return satmachine.__version__

# ---- network (everything goes through _open so tests can replace it) -------
def _open(url):
    if not url.startswith(ALLOWED_HOSTS):raise UpdateError("Refusing download from "+url)
    import satmachine
    req=urllib.request.Request(url,headers={"User-Agent":"SATMACHINE/"+satmachine.__version__,"Accept":"application/vnd.github+json"})
    return urllib.request.urlopen(req,timeout=TIMEOUT)

def _get_json(url):
    with _open(url) as r:return json.loads(r.read().decode())

def latest_release():
    """The newest published (non-draft, non-pre-release) GitHub release."""
    try:data=_get_json(API)
    except UpdateError:raise
    except Exception as e:raise UpdateError(f"Could not reach GitHub: {e}") from e
    if data.get("draft") or data.get("prerelease"):raise UpdateError("Latest release is not final")
    tag=data.get("tag_name") or ""
    assets={a["name"]:{"url":a["browser_download_url"],"size":int(a.get("size") or 0)} for a in data.get("assets",[]) if a.get("name") and a.get("browser_download_url")}
    return {"tag":tag,"version":tag.lstrip("v"),"url":data.get("html_url") or RELEASES,"notes":data.get("body") or "","assets":assets}

# ---- how this copy was installed ------------------------------------------
def install_kind():
    """'windows' (frozen installer build), 'pipx', 'pip', or 'source' (a git/source checkout)."""
    if getattr(sys,"frozen",False):return "windows" if os.name=="nt" else "frozen"
    here=Path(__file__).resolve()
    if (here.parents[1]/".git").exists() or not any(p in ("site-packages","dist-packages") for p in here.parts):return "source"
    return "pipx" if (Path(sys.prefix)/"pipx_metadata.json").exists() else "pip"

def wanted_asset(release,kind=None):
    kind=kind or install_kind();names=release["assets"]
    if kind=="windows":
        pick=[n for n in names if re.fullmatch(r"SATMACHINE-Setup-.+\.exe",n)]
    elif kind in ("pip","pipx"):
        pick=[n for n in names if n.startswith("satmachine-") and n.endswith(".whl")]
    else:return None
    return pick[0] if pick else None

def check(release=None):
    """Compare this copy with the latest release. Never raises for a plain 'no update'."""
    release=release or latest_release();cur=current_version();kind=install_kind()
    newer=parse_version(release["version"])>parse_version(cur);asset=wanted_asset(release,kind)
    # CI attaches the files some minutes after the release page appears.
    building=kind in ("windows","pip","pipx") and (not asset or SUMS not in release["assets"])
    return {"current":cur,"latest":release["version"],"newer":newer,"url":release["url"],"kind":kind,
            "asset":asset,"building":building,"release":release}

def cannot_install(info):
    """Why this copy cannot install the release by itself right now, or '' when it can."""
    if info["building"]:return f"Its install files are not attached yet; they usually appear within 20 minutes of a release. Check again shortly, or see {info['url']}"
    if info["kind"]=="source":return "This is a source checkout: update it with `git pull` and reinstall."
    if info["kind"]=="frozen":return f"Automatic install is not available for this build. Download it from {info['url']}"
    return ""

# ---- download and verify ----------------------------------------------------
def read_sums(release):
    if SUMS not in release["assets"]:raise UpdateError("Release has no "+SUMS+"; not installing an unverified file")
    with _open(release["assets"][SUMS]["url"]) as r:text=r.read(1<<20).decode()
    sums={}
    for line in text.splitlines():
        m=re.match(r"^([0-9a-fA-F]{64})\s+\*?(\S.*)$",line.strip())
        if m:sums[Path(m[2]).name]=m[1].lower()
    return sums

def download(release,name,folder,progress=None):
    """Download one release file into folder and verify size and SHA-256; returns its path."""
    asset=release["assets"].get(name)
    if not asset:raise UpdateError("Release has no "+name)
    expected=read_sums(release).get(name)
    if not expected:raise UpdateError(name+" is not listed in "+SUMS)
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);path=folder/name;part=path.with_suffix(path.suffix+".part")
    h=hashlib.sha256();got=0
    try:
        with _open(asset["url"]) as r,part.open("wb") as out:
            while chunk:=r.read(1<<16):
                out.write(chunk);h.update(chunk);got+=len(chunk)
                if progress:progress(got,asset["size"])
    except UpdateError:raise
    except Exception as e:
        part.unlink(missing_ok=True);raise UpdateError(f"Download failed: {e}") from e
    if asset["size"] and got!=asset["size"]:
        part.unlink(missing_ok=True);raise UpdateError(f"{name}: size {got} does not match the release ({asset['size']})")
    if h.hexdigest()!=expected:
        part.unlink(missing_ok=True);raise UpdateError(f"{name}: SHA-256 does not match {SUMS}; not installing")
    os.replace(part,path);return path

def check_wheel(path):
    """Refuse a wheel without the station engine (all releases up to 0.5.0): it could not start."""
    try:
        with zipfile.ZipFile(path) as z:names=set(z.namelist())
    except zipfile.BadZipFile as e:raise UpdateError(f"{Path(path).name} is damaged: {e}") from e
    if not {"satmachine/_root/src/station.py","satmachine/_root/config/presets.json"}<=names:
        raise UpdateError(f"{Path(path).name} is incomplete and would not start; not installing. Your current version is unchanged")

# ---- install ----------------------------------------------------------------
def stop_engine(wait=20):
    """Stop the station engine and its children; returns True if it was running."""
    import control
    if not control.engine_running():return False
    control.send("shutdown",wait=wait)
    end=time.monotonic()+wait
    while time.monotonic()<end and control.engine_running():time.sleep(.3)
    return True

def windows_command(installer):
    return [str(installer),"/SILENT","/SP-","/SUPPRESSMSGBOXES","/NORESTART","/CLOSEAPPLICATIONS","/relaunch=1"]

def pip_command(wheel,kind=None):
    kind=kind or install_kind()
    import shutil
    pipx=shutil.which("pipx") or shutil.which("pipx",path=os.pathsep.join([str(Path.home()/".local/bin"),"/usr/local/bin","/usr/bin"]))
    if kind=="pipx" and pipx:return [pipx,"runpip","satmachine","install","--upgrade",str(wheel)]
    return [sys.executable,"-m","pip","install","--upgrade",str(wheel)]

def install(info,progress=None,log=print):
    """Download, verify and install the release described by check(). On Windows this starts
    the installer and the caller must exit at once so the installer can replace the files.
    Returns 'exit' (Windows: quit now) or 'restart' (Linux: reopen the window to load it)."""
    kind=info["kind"];release=info["release"];name=info["asset"]
    if reason:=cannot_install(info):raise UpdateError(reason)
    folder=Path(tempfile.mkdtemp(prefix="satmachine-update-"))
    log(f"Downloading {name}…");path=download(release,name,folder,progress)
    log("Checksum verified ("+SUMS+")")
    if kind!="windows":check_wheel(path)
    log("Stopping the station engine…");was_running=stop_engine()
    if kind=="windows":
        flags=getattr(subprocess,"DETACHED_PROCESS",0)|getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0)
        subprocess.Popen(windows_command(path),close_fds=True,creationflags=flags)
        log("Installer started; SATMACHINE will reopen when it finishes");return "exit"
    log("Installing "+name+"…")
    done=subprocess.run(pip_command(path,kind),capture_output=True,text=True,encoding="utf-8",errors="replace")
    if done.returncode:
        if was_running:_restart_engine()
        raise UpdateError("pip failed:\n"+(done.stderr or done.stdout)[-2000:])
    if was_running:_restart_engine()
    log(f"Updated to {info['latest']}; restart SATMACHINE to use it");return "restart"

def _restart_engine():
    """Start the engine with the newly installed code (a fresh process)."""
    subprocess.run([sys.executable,"-m","satmachine","start"],capture_output=True,timeout=60)

# ---- periodic check settings (HOME/config/updates.json) ---------------------
def _settings_path():
    from station import HOME;return HOME/"config/updates.json"

def settings():
    data={"auto_check":True,"last_check":0,"skip":""}
    try:data.update(json.loads(_settings_path().read_text(encoding="utf-8")))
    except (OSError,ValueError):pass
    return data

def save_settings(**changes):
    data=settings();data.update(changes);p=_settings_path()
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(data,indent=1),encoding="utf-8");return data

def due(now=None):
    if os.environ.get("SATMACHINE_NO_UPDATE_CHECK"):return False
    s=settings();now=time.time() if now is None else now
    return bool(s["auto_check"]) and now-float(s.get("last_check") or 0)>=CHECK_EVERY

def mark_checked(info,now=None):
    """Next daily check in a day, or in an hour while a newer release is still being built."""
    now=time.time() if now is None else now
    save_settings(last_check=now-CHECK_EVERY+RETRY_BUILDING if info["newer"] and info["building"] else now)

def periodic_check(now=None):
    """Check if due; returns the check() result when a newer, not-skipped release is ready."""
    if not due(now):return None
    save_settings(last_check=time.time() if now is None else now)
    info=check();mark_checked(info,now)
    if info["newer"] and not info["building"] and info["latest"]!=settings().get("skip"):return info
    return None

# ---- command line -----------------------------------------------------------
def cli(check_only=False,yes=False):
    try:info=check()
    except UpdateError as e:print("Update check failed:",e);return 2
    mark_checked(info)
    if not info["newer"]:print(f"SATMACHINE {info['current']} is up to date (latest release {info['latest']})");return 0
    print(f"SATMACHINE {info['latest']} is available (this copy is {info['current']}): {info['url']}")
    if info["release"].get("notes"):print("\nWhat's new:\n"+info["release"]["notes"][:4000]+"\n")
    if check_only:return 0
    if reason:=cannot_install(info):print(reason);return 1
    if not yes and input("Install it now? The station engine will be stopped. [y/N] ").strip().lower() not in ("y","yes"):return 0
    try:install(info)
    except UpdateError as e:print("Update failed:",e);return 1
    return 0
