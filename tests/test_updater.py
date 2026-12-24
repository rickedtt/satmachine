"""Offline tests for 'Check for updates' (satmachine/updater.py).

FILE-ONLY: GitHub, downloads, pip, the installer and the engine are all replaced with fakes;
nothing touches the network, an SDR, audio or systemd.
    PYTHONPATH=src:vendor/sstv python tests/test_updater.py
"""
import hashlib,io,json,os,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
TMP=tempfile.TemporaryDirectory();os.environ["SATMACHINE_HOME"]=TMP.name
REPO=Path(__file__).resolve().parents[1];sys.path[:0]=[str(REPO),str(REPO/"src")]
import station
station.ensure_home()
from satmachine import updater

DL="https://github.com/rickedtt/satmachine/releases/download/v9.9.9/"
def wheel(*names):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:
        for n in names:z.writestr(n,"x")
    return out.getvalue()
WHEEL=wheel("satmachine/__init__.py","satmachine/_root/src/station.py","satmachine/_root/config/presets.json");EXE=b"MZ installer"*1000
def sha(b):return hashlib.sha256(b).hexdigest()

def release_json(sums=True,wheel=WHEEL,exe=EXE,tag="v9.9.9",listed_wheel=None):
    files={"satmachine-9.9.9-py3-none-any.whl":wheel,"SATMACHINE-Setup-9.9.9.exe":exe}
    listing="".join(f"{sha(listed_wheel if listed_wheel is not None and n.endswith('.whl') else b)}  {n}\n" for n,b in files.items())
    if sums:files["SHA256SUMS.txt"]=listing.encode()
    assets=[{"name":n,"browser_download_url":DL+n,"size":len(b)} for n,b in files.items()]
    return {"tag_name":tag,"html_url":"https://github.com/rickedtt/satmachine/releases/tag/"+tag,"draft":False,"prerelease":False,"body":"notes","assets":assets},files

class FakeGitHub:
    """Stands in for updater._open: serves the release JSON and its files from memory."""
    def __init__(self,**kw):
        self.release,self.files=release_json(**kw);self.served=[];self.size_override={}
    def __call__(self,url):
        if not url.startswith(updater.ALLOWED_HOSTS):raise updater.UpdateError("Refusing download from "+url)
        self.served.append(url)
        if url==updater.API:return io.BytesIO(json.dumps(self.release).encode())
        name=url.rsplit("/",1)[1];return io.BytesIO(self.files[name])

class Base(unittest.TestCase):
    def use(self,fake,kind="pip",version="0.3.0"):
        for name,value in (("_open",fake),("install_kind",lambda:kind),("current_version",lambda:version)):
            p=patch.object(updater,name,value);p.start();self.addCleanup(p.stop)
        return fake

class Versions(unittest.TestCase):
    def test_ordering(self):
        v=updater.parse_version
        self.assertLess(v("0.3.0"),v("v0.3.1"));self.assertLess(v("0.3.9"),v("0.4.0"));self.assertLess(v("0.4.0rc1"),v("0.4.0"))
        self.assertEqual(v("v1.2"),v("1.2.0"));self.assertRaises(updater.UpdateError,v,"latest")

class Check(Base):
    def test_newer_release_found(self):
        self.use(FakeGitHub())
        info=updater.check();self.assertTrue(info["newer"]);self.assertEqual(info["latest"],"9.9.9")
        self.assertEqual(info["asset"],"satmachine-9.9.9-py3-none-any.whl")
    def test_windows_picks_installer(self):
        self.use(FakeGitHub(),kind="windows");self.assertEqual(updater.check()["asset"],"SATMACHINE-Setup-9.9.9.exe")
    def test_up_to_date(self):
        self.use(FakeGitHub(),version="9.9.9");self.assertFalse(updater.check()["newer"])
        self.use(FakeGitHub(),version="10.0.0");self.assertFalse(updater.check()["newer"])
    def test_prerelease_ignored(self):
        f=self.use(FakeGitHub());f.release["prerelease"]=True
        self.assertRaises(updater.UpdateError,updater.check)
    def test_network_failure_is_update_error(self):
        def boom(url):raise OSError("offline")
        self.use(boom);self.assertRaises(updater.UpdateError,updater.latest_release)
    def test_foreign_host_refused(self):
        self.assertRaises(updater.UpdateError,updater._open,"https://example.com/evil.exe")
        self.assertRaises(updater.UpdateError,updater._open,"http://github.com/rickedtt/satmachine")

class StillBuilding(Base):
    """The release page exists minutes before CI attaches the installer, wheel and checksums."""
    def setUp(self):
        updater._settings_path().unlink(missing_ok=True)
        p=patch.dict(os.environ);p.start();self.addCleanup(p.stop);os.environ.pop("SATMACHINE_NO_UPDATE_CHECK",None)
    def without(self,*names,kind="pipx"):
        f=self.use(FakeGitHub(),kind=kind);self.all=f.release["assets"];f.release["assets"]=[a for a in self.all if a["name"] not in names];return f
    def test_missing_files_are_reported_as_not_attached_yet(self):
        wheel="satmachine-9.9.9-py3-none-any.whl";exe="SATMACHINE-Setup-9.9.9.exe"
        for kind,names in (("pipx",(wheel,exe,"SHA256SUMS.txt")),("windows",(exe,)),("pip",("SHA256SUMS.txt",))):
            self.without(*names,kind=kind);info=updater.check();self.assertTrue(info["building"])
            self.assertIn("not attached yet",updater.cannot_install(info))
            self.assertRaisesRegex(updater.UpdateError,"not attached yet",updater.install,info,None,lambda m:None)
        with patch("builtins.print") as out:self.assertEqual(updater.cli(yes=True),1)
        text=" ".join(str(a) for c in out.call_args_list for a in c[0])
        self.assertIn("not attached yet",text);self.assertNotIn("not available",text)
    def test_complete_release_and_other_installs(self):
        self.without();info=updater.check();self.assertFalse(info["building"]);self.assertEqual(updater.cannot_install(info),"")
        self.without(kind="source");self.assertIn("git pull",updater.cannot_install(updater.check()))
        self.without(kind="frozen");self.assertIn("not available",updater.cannot_install(updater.check()))
    def test_daily_check_waits_an_hour_then_notifies(self):
        f=self.without("SHA256SUMS.txt")
        self.assertIsNone(updater.periodic_check(now=1e9));self.assertFalse(updater.due(now=1e9+1800))
        f.release["assets"]=self.all
        self.assertEqual(updater.periodic_check(now=1e9+3601)["latest"],"9.9.9");self.assertFalse(updater.due(now=1e9+7300))

class Download(Base):
    def setUp(self):self.dir=Path(tempfile.mkdtemp(dir=TMP.name))
    def test_verified_download(self):
        self.use(FakeGitHub());rel=updater.latest_release()
        path=updater.download(rel,"satmachine-9.9.9-py3-none-any.whl",self.dir)
        self.assertEqual(path.read_bytes(),WHEEL)
    def test_checksum_mismatch_rejected(self):
        self.use(FakeGitHub(listed_wheel=b"something else"));rel=updater.latest_release()
        with self.assertRaisesRegex(updater.UpdateError,"SHA-256"):updater.download(rel,"satmachine-9.9.9-py3-none-any.whl",self.dir)
        self.assertEqual(list(self.dir.iterdir()),[])
    def test_size_mismatch_rejected(self):
        self.use(FakeGitHub());rel=updater.latest_release();rel["assets"]["satmachine-9.9.9-py3-none-any.whl"]["size"]+=1
        with self.assertRaisesRegex(updater.UpdateError,"size"):updater.download(rel,"satmachine-9.9.9-py3-none-any.whl",self.dir)
        self.assertEqual(list(self.dir.iterdir()),[])
    def test_missing_checksum_file_rejected(self):
        self.use(FakeGitHub(sums=False));rel=updater.latest_release()
        with self.assertRaisesRegex(updater.UpdateError,"unverified"):updater.download(rel,"SATMACHINE-Setup-9.9.9.exe",self.dir)

class Install(Base):
    def setUp(self):
        for name,value in (("stop_engine",lambda wait=20:True),("_restart_engine",lambda:self.calls.append("restart"))):
            p=patch.object(updater,name,value);p.start();self.addCleanup(p.stop)
        self.calls=[]
    def test_pip_upgrade_and_engine_restart(self):
        self.use(FakeGitHub(),kind="pipx");info=updater.check()
        with patch.object(updater.subprocess,"run") as run,patch("shutil.which",return_value="/usr/bin/pipx"):
            run.return_value.returncode=0
            self.assertEqual(updater.install(info,log=lambda m:None),"restart")
        argv=run.call_args[0][0];self.assertEqual(argv[:5],["/usr/bin/pipx","runpip","satmachine","install","--upgrade"])
        self.assertEqual(Path(argv[5]).read_bytes(),WHEEL);self.assertEqual(self.calls,["restart"])
    def test_pip_failure_restarts_engine_and_reports(self):
        self.use(FakeGitHub(),kind="pip");info=updater.check()
        with patch.object(updater.subprocess,"run") as run:
            run.return_value.returncode=1;run.return_value.stderr="no space";run.return_value.stdout=""
            with self.assertRaisesRegex(updater.UpdateError,"no space"):updater.install(info,log=lambda m:None)
        self.assertEqual(run.call_args[0][0][:4],[sys.executable,"-m","pip","install"]);self.assertEqual(self.calls,["restart"])
    def test_wheel_without_the_engine_is_refused_before_anything_stops(self):
        self.use(FakeGitHub(wheel=wheel("satmachine/__init__.py","satmachine/_root/LICENSE")),kind="pipx");info=updater.check()
        with patch.object(updater.subprocess,"run") as run,patch.object(updater,"stop_engine") as stop:
            self.assertRaisesRegex(updater.UpdateError,"incomplete",updater.install,info,None,lambda m:None)
        run.assert_not_called();stop.assert_not_called()
    def test_windows_runs_verified_installer_silently(self):
        self.use(FakeGitHub(),kind="windows");info=updater.check()
        with patch.object(updater.subprocess,"Popen") as popen:
            self.assertEqual(updater.install(info,log=lambda m:None),"exit")
        argv=popen.call_args[0][0];self.assertEqual(Path(argv[0]).read_bytes(),EXE)
        for flag in ("/SILENT","/SUPPRESSMSGBOXES","/NORESTART","/relaunch=1"):self.assertIn(flag,argv)
    def test_tampered_installer_never_runs(self):
        f=self.use(FakeGitHub(),kind="windows");f.files["SATMACHINE-Setup-9.9.9.exe"]=b"X"*len(EXE);info=updater.check()
        with patch.object(updater.subprocess,"Popen") as popen,patch.object(updater,"stop_engine") as stop:
            self.assertRaises(updater.UpdateError,updater.install,info,None,lambda m:None)
        popen.assert_not_called();stop.assert_not_called()
    def test_source_checkout_refused(self):
        self.use(FakeGitHub(),kind="source")
        self.assertRaisesRegex(updater.UpdateError,"git pull",updater.install,updater.check(),None,lambda m:None)
    def test_real_install_kind_of_this_checkout(self):
        self.assertEqual(updater.install_kind(),"source")      # tests run from a checkout, never an install

class Periodic(Base):
    def setUp(self):
        updater._settings_path().unlink(missing_ok=True)
        p=patch.dict(os.environ);p.start();self.addCleanup(p.stop);os.environ.pop("SATMACHINE_NO_UPDATE_CHECK",None)
    def test_daily_and_skip(self):
        self.use(FakeGitHub())
        self.assertTrue(updater.due(now=1e9));info=updater.periodic_check(now=1e9);self.assertEqual(info["latest"],"9.9.9")
        self.assertFalse(updater.due(now=1e9+3600));self.assertIsNone(updater.periodic_check(now=1e9+3600))
        updater.save_settings(skip="9.9.9");self.assertIsNone(updater.periodic_check(now=1e9+2*86400))
    def test_off_and_env_switch(self):
        updater.save_settings(auto_check=False);self.assertFalse(updater.due(now=1e12))
        updater.save_settings(auto_check=True);os.environ["SATMACHINE_NO_UPDATE_CHECK"]="1";self.assertFalse(updater.due(now=1e12))
    def test_settings_file_in_station_folder(self):
        updater.save_settings(auto_check=False);self.assertTrue((Path(TMP.name)/"config/updates.json").exists())

class Cli(Base):
    def test_check_only(self):
        self.use(FakeGitHub())
        with patch("builtins.print") as out:self.assertEqual(updater.cli(check_only=True),0)
        self.assertIn("9.9.9 is available"," ".join(str(a) for c in out.call_args_list for a in c[0]))
    def test_command_registered(self):
        from satmachine import __main__ as entry
        with patch.object(updater,"cli",return_value=0) as cli:self.assertEqual(entry.main(["update","--check"]),0)
        cli.assert_called_once_with(check_only=True,yes=False)

class Gui(unittest.TestCase):
    def test_controls(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        try:
            from PySide6.QtWidgets import QApplication,QVBoxLayout,QWidget
            from satmachine.gui import updates
        except ImportError as exc:self.skipTest("PySide6 unavailable: "+str(exc))
        app=QApplication.instance() or QApplication([])
        w=QWidget();updates.add_controls(w,QVBoxLayout(w))
        w.update_auto.setChecked(False);self.assertFalse(updater.settings()["auto_check"])
        w.update_auto.setChecked(True);self.assertTrue(updater.settings()["auto_check"])
        release={"assets":{},"notes":""}
        info={"current":"0.3.0","latest":"9.9.9","newer":True,"url":"https://github.com/x","kind":"pipx","asset":None,"building":True,"release":release}
        with patch.object(updates.QMessageBox,"information") as box:updates.offer(w,info)
        self.assertIn("not attached yet",box.call_args[0][2]);self.assertNotIn("not available",box.call_args[0][2])

if __name__=="__main__":
    try:unittest.main(verbosity=2)
    finally:TMP.cleanup()
