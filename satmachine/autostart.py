"""Start the station engine at login: systemd user unit, XDG autostart, or the Windows Run key."""
import os,shutil,subprocess,sys
from pathlib import Path

UNIT="satmachine.service";RUN_KEY=r"Software\Microsoft\Windows\CurrentVersion\Run"

def engine_command():
    if getattr(sys,"frozen",False):return [sys.executable,"engine"]
    exe=shutil.which("satmachine")
    return [exe,"engine"] if exe else [sys.executable,"-m","satmachine","engine"]

def _config():return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")
def _systemd():return shutil.which("systemctl") and subprocess.run(["systemctl","--user","show-environment"],capture_output=True).returncode==0
def _quote(arg):return '"'+arg.replace('"','\\"')+'"' if " " in arg else arg

def enable():
    cmd=engine_command();env="SATMACHINE_HOME="+os.environ["SATMACHINE_HOME"] if os.environ.get("SATMACHINE_HOME") else ""
    if os.name=="nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key,"SATMACHINE",0,winreg.REG_SZ," ".join('"'+c+'"' for c in cmd))
        return "SATMACHINE engine will start at login"
    if _systemd():
        unit=_config()/"systemd/user"/UNIT;unit.parent.mkdir(parents=True,exist_ok=True)
        unit.write_text("[Unit]\nDescription=SATMACHINE receive-only satellite SSTV station\nAfter=network-online.target sound.target\n\n"
                        "[Service]\n"+(f"Environment={env}\n" if env else "")+"ExecStart="+" ".join(_quote(c) for c in cmd)+"\nRestart=on-failure\nRestartSec=15\n\n[Install]\nWantedBy=default.target\n",encoding="utf-8")
        subprocess.run(["systemctl","--user","daemon-reload"],check=False)
        subprocess.run(["systemctl","--user","enable","--now",UNIT],check=True)
        return "SATMACHINE engine enabled as systemd user unit "+UNIT
    entry=_config()/"autostart/satmachine-engine.desktop";entry.parent.mkdir(parents=True,exist_ok=True)
    entry.write_text("[Desktop Entry]\nType=Application\nName=SATMACHINE station engine\nNoDisplay=true\nExec="+("env "+env+" " if env else "")+" ".join(_quote(c) for c in cmd)+"\nX-GNOME-Autostart-enabled=true\n",encoding="utf-8")
    return "SATMACHINE engine will start at desktop login ("+str(entry)+")"

def disable():
    if os.name=="nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as key:winreg.DeleteValue(key,"SATMACHINE")
        except FileNotFoundError:pass
        return "Autostart off"
    unit=_config()/"systemd/user"/UNIT
    if unit.exists():
        subprocess.run(["systemctl","--user","disable",UNIT],check=False);unit.unlink()
        subprocess.run(["systemctl","--user","daemon-reload"],check=False)
    (_config()/"autostart/satmachine-engine.desktop").unlink(missing_ok=True)
    return "Autostart off (a running engine keeps running until `satmachine stop`)"

def enabled():
    if os.name=="nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:winreg.QueryValueEx(key,"SATMACHINE");return True
        except FileNotFoundError:return False
    return (_config()/"systemd/user"/UNIT).exists() or (_config()/"autostart/satmachine-engine.desktop").exists()
