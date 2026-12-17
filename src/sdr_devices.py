"""Find the SDR receiver and decide how to drive it. Never opens or streams from a device.

RTL-SDR dongles keep the original path (rtl_tcp / rtl_fm). Any other receiver that has a
SoapySDR module (Airspy, Airspy HF+, HackRF, SDRplay, LimeSDR, bladeRF, PlutoSDR, ...) is driven
through soapy_bridge.py, which speaks the rtl_tcp protocol and rtl_fm's audio output, so the
rest of the station is unchanged.

[receiver] settings:
  sdr_driver = "auto"   auto | rtlsdr | any SoapySDR driver name (airspy, hackrf, sdrplay, lime, ...)
  sdr_args   = ""       extra SoapySDR device arguments, e.g. "serial=1234" (optional)
  device_serial         RTL-SDR serial or index; for other receivers a serial (an index is ignored)
  bias_tee   = false    power an LNA or other inline gear over the antenna coax (Bias-T)

Bias-T: RTL-SDR (V3, V4) uses rtl_tcp/rtl_fm -T, or rtl_biast -b 1 when the installed tools are
too old for -T; SoapySDR receivers use the driver's own setting (biastee on RTL-SDR and Airspy,
biasT_ctrl on SDRplay, bias_tx (antenna power) on HackRF, biastee_rx on bladeRF). librtlsdr
leaves the bias line on when a tool exits, so release() switches it off after every stop.
"""
import json,os,shutil,subprocess,sys
from pathlib import Path
import platform_support as ps

# USB vendor:product -> (SoapySDR driver, label). Used for a fast, hardware-free scan.
USB_IDS={
    ("0bda","2838"):("rtlsdr","RTL-SDR (RTL2838)"),("0bda","2832"):("rtlsdr","RTL-SDR (RTL2832U)"),
    ("1d50","60a1"):("airspy","Airspy R2 / Mini"),("03eb","800c"):("airspyhf","Airspy HF+"),
    ("1d50","6089"):("hackrf","HackRF One"),("1d50","cc15"):("hackrf","HackRF (rad1o)"),
    ("1df7","2500"):("sdrplay","SDRplay RSP1"),("1df7","3000"):("sdrplay","SDRplay RSP1A/RSP2"),
    ("1df7","3010"):("sdrplay","SDRplay RSP2"),("1df7","3020"):("sdrplay","SDRplay RSPduo"),
    ("1df7","3050"):("sdrplay","SDRplay RSPdx"),("1df7","3060"):("sdrplay","SDRplay RSP1B"),
    ("1df7","3070"):("sdrplay","SDRplay RSPdx-R2"),
    ("0403","601f"):("lime","LimeSDR Mini"),("1d50","6108"):("lime","LimeSDR USB"),("04b4","00f1"):("lime","LimeSDR USB (FX3)"),
    ("2cf0","5246"):("bladerf","bladeRF 2.0"),("2cf0","5250"):("bladerf","bladeRF"),
    ("0456","b673"):("plutosdr","ADALM-PLUTO"),
}
DRIVERS=["auto","rtlsdr","airspy","airspyhf","hackrf","sdrplay","lime","bladerf","plutosdr","uhd"]
LABELS={d:l.split(" (")[0].split(" /")[0] for (_,_),(d,l) in reversed(list(USB_IDS.items()))}
LABELS.update(rtlsdr="RTL-SDR",sdrplay="SDRplay",lime="LimeSDR",uhd="USRP (UHD)")
BRIDGE=Path(__file__).with_name("soapy_bridge.py")

def usb_devices(root=Path("/sys/bus/usb/devices")):
    """Known receivers on USB (Linux sysfs; empty elsewhere). Reads files only."""
    out=[]
    if not root.is_dir():return out
    for p in sorted(root.glob("*")):
        try:
            key=((p/"idVendor").read_text(encoding="utf-8").strip().lower(),(p/"idProduct").read_text(encoding="utf-8").strip().lower())
        except OSError:continue
        if key not in USB_IDS:continue
        driver,label=USB_IDS[key];serial=""
        try:serial=(p/"serial").read_text(encoding="utf-8").strip()
        except OSError:pass
        out.append(dict(driver=driver,label=label,serial=serial,source="usb"))
    return out

# ---- SoapySDR (run out of process: a vendor driver can hang or crash) ---------
_interp=None
def bridge_command(*args):
    """argv running soapy_bridge with an interpreter that has SoapySDR, or None."""
    global _interp
    if getattr(sys,"frozen",False):
        # The console exe, so the bridge's stdout (device list, audio) reaches the pipe.
        here=Path(sys.executable).parent;cli=here/"satmachine-cli.exe"
        return [str(cli if cli.exists() else sys.executable),"run","soapy_bridge",*args] if (here/"soapy").is_dir() else None
    if _interp is None:
        _interp=""
        # The distribution's SoapySDR bindings are built for its own Python, which may not be the
        # one running SATMACHINE (pipx venv, a newer python3), so try the system interpreters too.
        system=sorted(Path("/usr/bin").glob("python3.[0-9]*"),key=lambda p:p.name,reverse=True) if os.name!="nt" else []
        cands=[sys.executable]+[str(c) for c in (shutil.which("python3"),"/usr/bin/python3",*system) if c and not str(c).endswith("-config")]
        for c in dict.fromkeys(cands):
            try:
                if subprocess.run([c,"-c","import SoapySDR,numpy"],capture_output=True,timeout=20,**ps.popen_kwargs()).returncode==0:
                    _interp=c;break
            except (OSError,subprocess.SubprocessError):pass
    return [_interp,str(BRIDGE),*args] if _interp else None

def soapy_available():return bridge_command() is not None

# ---- SDRplay: the receiver works only with the SDRplay API 3.x and its service running ------
SDRPLAY_SERVICE_WIN="SDRplayAPIService"

def sdrplay_api_dir():
    """Windows: the SDRplay API's x64 folder (holds sdrplay_api.dll), from the registry or the default."""
    base=None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\SDRplay\Service\API") as k:base=winreg.QueryValueEx(k,"Install_Dir")[0]
    except (ImportError,OSError):pass
    base=Path(base or Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"SDRplay"/"API")
    return base/"x64"

def sdrplay_api(roots=("/usr/local/lib","/usr/lib","/usr/lib64","/usr/lib/x86_64-linux-gnu","/usr/lib/aarch64-linux-gnu","/usr/lib/arm-linux-gnueabihf")):
    """Path of the installed SDRplay API library, or None."""
    if ps.IS_WIN:
        dll=sdrplay_api_dir()/"sdrplay_api.dll";return str(dll) if dll.is_file() else None
    for r in roots:
        hits=sorted(Path(r).glob("libsdrplay_api.so*"))
        if hits:return str(hits[0])
    return None

def sdrplay_service(proc=Path("/proc")):
    """Is the SDRplay API service running? True/False, or None when it cannot be told."""
    if ps.IS_WIN:
        try:r=subprocess.run(["sc","query",SDRPLAY_SERVICE_WIN],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=10,**ps.popen_kwargs())
        except (OSError,subprocess.SubprocessError):return None
        return "RUNNING" in r.stdout
    if not proc.is_dir():return None
    for p in proc.glob("[0-9]*/comm"):
        try:
            if p.read_text(encoding="utf-8").strip().startswith("sdrplay_apiServ"):return True   # comm is cut at 15 characters
        except OSError:pass
    return False

def sdrplay_module(roots=("/usr/lib","/usr/lib64","/usr/local/lib","/usr/local/lib64")):
    """Is SoapySDR's SDRplay module (SoapySDRPlay3, sdrPlaySupport) installed?"""
    if getattr(sys,"frozen",False):return (Path(sys.executable).parent/"soapy"/"modules-sdrplay"/"sdrPlaySupport.dll").is_file()
    for r in roots:
        if any(Path(r).glob("**/SoapySDR/modules*/libsdrPlaySupport.so")):return True
    return False

def sdrplay_status():
    """What an SDRplay receiver still needs: {api, service, module, ok, advice}."""
    api=sdrplay_api();service=sdrplay_service() if api else False;module=sdrplay_module()
    advice=[]
    if not api:advice.append("install the SDRplay API 3.x from sdrplay.com/api")
    elif service is False:advice.append("start the SDRplay API service ("+("SDRplayAPIService in Services" if ps.IS_WIN else "sudo systemctl enable --now sdrplay")+")")
    if not module:advice.append("install SoapySDRPlay3 (rerun install.sh after the API is installed)" if not ps.IS_WIN else "reinstall SATMACHINE (its SoapySDR bundle carries the SDRplay module)")
    return dict(api=api,service=service,module=module,ok=bool(api) and service is not False and module,advice="; ".join(advice))

def soapy_devices(timeout=20):
    """SoapySDR.Device.enumerate() as dicts (empty if SoapySDR is missing or fails)."""
    cmd=bridge_command("list")
    if not cmd:return []
    try:r=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout,**ps.popen_kwargs())
    except (OSError,subprocess.SubprocessError):return []
    try:found=json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode==0 and r.stdout.strip() else []
    except (ValueError,IndexError):return []
    out=[]
    for kw in found:
        driver=kw.get("driver","")
        if not driver or driver in ("audio","remote"):continue      # sound cards and network proxies are not receivers here
        label=kw.get("label") or kw.get("product") or LABELS.get(driver,driver)
        out.append(dict(driver=driver,label=label,serial=kw.get("serial",""),source="soapysdr"))
    return out

def detect(usb=usb_devices,soapy=soapy_devices):
    """Every receiver found, USB scan first, SoapySDR enumeration merged in without duplicates."""
    found=list(usb());seen={(d["driver"],d["serial"]) for d in found}
    for d in soapy():
        same=[f for f in found if f["driver"]==d["driver"] and (f["serial"]==d["serial"] or not f["serial"] or not d["serial"])]
        if same:
            same[0].setdefault("label",d["label"]);same[0]["source"]+="+soapysdr";continue
        if (d["driver"],d["serial"]) not in seen:found.append(d);seen.add((d["driver"],d["serial"]))
    return found

def receiver_settings(cfg):
    rx=cfg.get("receiver",{})
    return (str(rx.get("sdr_driver","auto") or "auto").strip().lower(),str(rx.get("sdr_args","") or "").strip())

_cache={}
def choose(cfg,devices=None):
    """Cached for a minute per settings, so a ham-band retune does not rescan."""
    import time
    key=(receiver_settings(cfg),str(cfg.get("receiver",{}).get("device_serial","")))
    if devices is not None:return _choose(cfg,devices)
    hit=_cache.get(key)
    if hit and time.monotonic()-hit[0]<60:return dict(hit[1])
    result=_choose(cfg,None);_cache[key]=(time.monotonic(),result);return dict(result)

def _choose(cfg,devices):
    """The receiver to use: {driver, backend ('rtl'|'soapy'), label, args, reason}.

    auto keeps RTL-SDR whenever a dongle is present or nothing is found, so existing stations
    behave exactly as before; it picks another receiver only when that is all that is plugged in."""
    driver,extra=receiver_settings(cfg)
    if driver=="auto":
        if devices is None:
            devices=usb_devices()          # fast path: a USB scan settles it without starting SoapySDR
            if not devices:devices=detect(usb=lambda:[])
        rtl=[d for d in devices if d["driver"]=="rtlsdr"];other=[d for d in devices if d["driver"]!="rtlsdr"]
        if rtl or not other:
            label=rtl[0]["label"] if rtl else "RTL-SDR (none detected)"
            return dict(driver="rtlsdr",backend="rtl",label=label,args="",reason="auto: "+("RTL-SDR found" if rtl else "no receiver found, using the RTL-SDR default"))
        pick=other[0];driver=pick["driver"];label=pick["label"];serial=pick.get("serial","")
        reason="auto: "+pick["label"]+" found"
    else:
        label=LABELS.get(driver,driver);serial="";reason="set in Settings"
    if driver=="rtlsdr":return dict(driver="rtlsdr",backend="rtl",label="RTL-SDR",args="",reason=reason)
    dev_serial=str(cfg.get("receiver",{}).get("device_serial","")).strip()
    if dev_serial and not dev_serial.isdigit() and dev_serial!="REVIEW_NO_DEVICE":serial=dev_serial
    parts=["driver="+driver]+(["serial="+serial] if serial and "serial=" not in extra else [])+([extra] if extra else [])
    return dict(driver=driver,backend="soapy",label=label,args=",".join(parts),reason=reason)

def bias_tee(cfg):
    """True only when [receiver] bias_tee is literally true: off is the safe default."""
    return cfg.get("receiver",{}).get("bias_tee") is True

_tflag={}
def rtl_has_bias_flag(tool):
    """Does this rtl_tcp/rtl_fm accept -T? (rtl-sdr 0.6+ and rtl-sdr-blog do; 0.5.x does not.)
    Reads the usage text only: -h is not a valid option, so the tool prints usage and exits
    without opening the receiver."""
    if tool not in _tflag:
        try:r=subprocess.run([tool,"-h"],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=10,**ps.popen_kwargs());text=(r.stdout or "")+(r.stderr or "")
        except (OSError,subprocess.SubprocessError):text=""
        _tflag[tool]="-T" in text and "bias" in text.lower()
    return _tflag[tool]

def rtl_biast(device,on,log=None,timeout=15):
    """Switch the RTL-SDR Bias-T with rtl_biast. Returns True when it ran successfully."""
    tool=ps.tool_path("rtl_biast")
    if not tool:return False
    try:r=subprocess.run([tool,"-d",str(device),"-b","1" if on else "0"],stdout=log or subprocess.DEVNULL,stderr=subprocess.STDOUT,timeout=timeout,**ps.popen_kwargs())
    except (OSError,subprocess.SubprocessError):return False
    return r.returncode==0

def _rtl_bias(cfg,tool,cmd,log=None):
    """Add -T to an rtl_tcp/rtl_fm argv when Bias-T is on (rtl_biast if the tool is too old)."""
    if not bias_tee(cfg):return cmd
    if rtl_has_bias_flag(tool):return cmd[:1]+["-T"]+cmd[1:]
    if rtl_biast(cfg["receiver"]["device_serial"],True,log):return cmd
    raise RuntimeError("Bias-T is on, but these RTL-SDR tools have no -T and rtl_biast was not found; "
                       "update the RTL-SDR tools (rtl-sdr 0.6 or newer, or rtl-sdr-blog), or turn Bias-T off")

def release(cfg,choice=None,log=None):
    """After the receiver process has stopped: switch Bias-T off again (a killed process,
    and librtlsdr even on a clean exit, leave the antenna port powered). Best effort."""
    if not bias_tee(cfg):return None
    choice=choice or choose(cfg)
    if choice["backend"]=="rtl":ok=rtl_biast(cfg["receiver"]["device_serial"],False,log)
    else:
        cmd=bridge_command("bias","--device",choice["args"],"off");ok=False
        if cmd:
            try:ok=subprocess.run(cmd,stdout=log or subprocess.DEVNULL,stderr=subprocess.STDOUT,timeout=30,**ps.popen_kwargs()).returncode==0
            except (OSError,subprocess.SubprocessError):ok=False
    if not ok and log:
        try:log.write("Bias-T: could not confirm it is off; unplug the receiver to be sure\n");log.flush()
        except (OSError,ValueError):pass
    return ok

def gain_arg(receiver):
    return 0 if receiver.get("gain_mode")=="auto" else receiver["gain_db"]

def start_iq_server(cfg,frequency,log,port=12345,choice=None):
    """Start an rtl_tcp-protocol IQ server on 127.0.0.1:port (rtl_tcp itself for RTL-SDR)."""
    rx=cfg["receiver"];choice=choice or choose(cfg)
    if choice["backend"]=="rtl":
        tool=ps.tool_path("rtl_tcp")
        if not tool:raise RuntimeError("rtl_tcp not found; install the RTL-SDR tools (see README)")
        cmd=[tool,"-a","127.0.0.1","-p",str(port),"-d",str(rx["device_serial"]),"-f",str(frequency),"-s",str(rx["iq_sample_rate"]),
             "-g",str(gain_arg(rx)),"-P",str(rx["ppm"])]
        cmd=_rtl_bias(cfg,tool,cmd,log)
    else:
        cmd=bridge_command("tcp","--device",choice["args"],"-a","127.0.0.1","-p",str(port),"-f",str(frequency),
                           "-s",str(rx["iq_sample_rate"]),"-g",str(gain_arg(rx)),"-P",str(rx["ppm"]),*(["--bias-tee"] if bias_tee(cfg) else []))
        if not cmd:raise RuntimeError(f"{choice['label']} needs SoapySDR and its {choice['driver']} module; install them (see README)")
    return subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,**ps.popen_kwargs())

def audio_command(cfg,frequency,modulation,rate,choice=None):
    """argv of a receiver writing s16le mono audio to stdout (rtl_fm for RTL-SDR)."""
    rx=cfg["receiver"];choice=choice or choose(cfg)
    if choice["backend"]=="rtl":
        tool=ps.tool_path("rtl_fm")
        if not tool:raise RuntimeError("rtl_fm not found; install the RTL-SDR tools (see README)")
        return _rtl_bias(cfg,tool,[tool,"-d",rx["device_serial"],"-f",str(frequency),"-M",modulation,"-s",str(rate),"-r",str(rate),
                "-g",str(gain_arg(rx)),"-p",str(rx["ppm"]),"-F","9","-"])
    cmd=bridge_command("audio","--device",choice["args"],"-f",str(frequency),"-M",modulation,"-s",str(rate),
                       "-g",str(gain_arg(rx)),"-p",str(rx["ppm"]),*(["--bias-tee"] if bias_tee(cfg) else []))
    if not cmd:raise RuntimeError(f"{choice['label']} needs SoapySDR and its {choice['driver']} module; install them (see README)")
    return cmd

def summary(cfg):
    """For the window, the doctor and `satmachine sdr`: what was found and what will be used."""
    devices=detect();choice=choose(cfg,devices)
    out=dict(devices=devices,choice=choice,soapysdr=soapy_available())
    if choice["driver"]=="sdrplay" or any(d["driver"]=="sdrplay" for d in devices):out["sdrplay"]=sdrplay_status()
    return out

def main(argv=None):
    from station import config
    cfg=config();s=summary(cfg)
    print("Receivers found:" if s["devices"] else "No receiver found (plug it in, then run `satmachine sdr` again).")
    for d in s["devices"]:print(f"  {d['label']:28} driver={d['driver']:9} serial={d['serial'] or '-':18} via {d['source']}")
    c=s["choice"];print(f"Using: {c['label']} ({'rtl_tcp/rtl_fm' if c['backend']=='rtl' else 'SoapySDR '+c['args']}) - {c['reason']}")
    print("Bias-T:", "ON (antenna port powered while receiving)" if bias_tee(cfg) else "off")
    if "sdrplay" in s:
        sp=s["sdrplay"];print("SDRplay:","ready" if sp["ok"] else "not ready: "+sp["advice"],
              f"(API {'found' if sp['api'] else 'missing'}, service {'running' if sp['service'] else 'unknown' if sp['service'] is None else 'stopped'}, SoapySDRPlay3 {'found' if sp['module'] else 'missing'})")
    print("SoapySDR:", "available" if s["soapysdr"] else "not installed (only needed for receivers other than RTL-SDR)")
    return 0
