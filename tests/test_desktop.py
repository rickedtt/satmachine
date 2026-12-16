"""Offline tests for the desktop program: engine supervisor, process registry, locks, settings, GUI.

FILE-ONLY: a temporary station folder and dummy child processes; no SDR, audio device,
network, SMTP or systemd. The engine's refresh/discovery timers and pass scheduler are off.
    PYTHONPATH=src:vendor/sstv python tests/test_desktop.py
"""
import json,os,subprocess,sys,tempfile,textwrap,time,unittest
from pathlib import Path
from unittest.mock import patch
TMP=tempfile.TemporaryDirectory();os.environ["SATMACHINE_HOME"]=TMP.name
REPO=Path(__file__).resolve().parents[1];sys.path[:0]=[str(REPO),str(REPO/"src")]
import station
station.ensure_home()
import control,engine,platform_support as ps,process_registry as registry

DUMMY=Path(TMP.name)/"dummy_child.py"
DUMMY.write_text(textwrap.dedent(f"""
    import os,sys,time
    sys.path.insert(0,{str(REPO/'src')!r})
    import process_registry
    process_registry.watch_stop_file(interval=.05)
    if sys.argv[1]=="crash":sys.exit(3)
    try:
        open(os.environ["SATMACHINE_LOG"]+".ready","w").close()
        while True:time.sleep(.05)
    except KeyboardInterrupt:
        open(os.environ["SATMACHINE_LOG"]+".graceful","w").write("ok")
"""))

def fake_command(module,*args):return [sys.executable,str(DUMMY),module,*args]

def wait(cond,timeout=10):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if cond():return True
        time.sleep(.05)
    return False

class Registry(unittest.TestCase):
    def setUp(self):
        p=patch.object(registry,"command",side_effect=fake_command);p.start();self.addCleanup(p.stop)
        self.addCleanup(lambda:[registry.stop(n,2) for n in registry.names()])
    def test_start_stop_uses_stop_file(self):
        proc=registry.start("alpha","sleepy")
        self.assertTrue(registry.running("alpha"));self.assertEqual(registry.pid("alpha"),proc.pid)
        self.assertIsNone(registry.start("alpha","sleepy"))               # already running: not doubled
        self.assertTrue(wait(lambda:Path(str(registry.log_path("alpha"))+".ready").exists()))
        self.assertTrue(registry.stop("alpha",5));self.assertFalse(registry.running("alpha"))
        self.assertEqual(Path(str(registry.log_path("alpha"))+".graceful").read_text(),"ok")
        self.assertFalse(registry.pid_file("alpha").exists())
    def test_crash_exit_code_recorded(self):
        registry.start("beta","crash")
        self.assertTrue(wait(lambda:not registry.running("beta")))
        self.assertEqual(registry.exit_code("beta"),3)
    def test_stale_pid_file_is_not_running(self):
        registry.pid_file("ghost").write_text(json.dumps({"pid":2**22+12345,"module":"x"}))
        self.assertFalse(registry.running("ghost"));self.assertFalse(registry.stop("ghost"))

class Supervisor(unittest.TestCase):
    def setUp(self):
        p=patch.object(registry,"command",side_effect=fake_command);p.start();self.addCleanup(p.stop)
        self.children={"decoder":("sleepy",),"notify":("crash",),"tracker":("sleepy",),"manual":("sleepy",),"speaker":("sleepy",)}
        self.clock=[1000.];self.e=engine.Engine(self.children,timers=False,tick=False,clock=lambda:self.clock[0])
        self.addCleanup(self.e.shutdown)
    def step(self,n=1,advance=0):
        for _ in range(n):self.clock[0]+=advance;self.e.step();time.sleep(.1)
    def test_supervises_and_backs_off(self):
        self.step()
        self.assertTrue(registry.running("decoder"));self.assertTrue(registry.running("tracker"))
        self.assertTrue(wait(lambda:not registry.running("notify")));self.step()
        st=self.e.state["notify"];self.assertEqual(st.last_exit,3);self.assertEqual(st.failures,1)
        self.step();self.assertEqual(st.restarts,1)                    # still backing off (5 s)
        self.step(advance=6);self.assertEqual(st.restarts,2)
        status=json.loads((station.HOME/"data/engine-status.json").read_text())
        self.assertTrue(status["children"]["decoder"]["running"]);self.assertEqual(status["pid"],os.getpid())
    def test_restart_after_child_dies(self):
        self.step();pid=registry.pid("decoder");ps.kill_pid(pid)
        self.assertTrue(wait(lambda:not registry.running("decoder")));self.step();self.step(advance=6)
        self.assertTrue(registry.running("decoder"));self.assertNotEqual(registry.pid("decoder"),pid)
    def test_listen_hands_receiver_from_tracker(self):
        self.step();self.assertTrue(registry.running("tracker"))
        self.e.command("listen",{})
        self.assertFalse(registry.running("tracker"));self.assertTrue(registry.running("manual"));self.assertTrue(registry.running("speaker"))
        self.step();self.assertFalse(registry.running("tracker"))         # held off while listening
        with self.assertRaises(RuntimeError):self.e.command("listen",{})
        self.e.command("stop_listen",{});self.step()
        self.assertFalse(registry.running("manual"));self.assertTrue(registry.running("tracker"))
    def test_commands_through_database(self):
        c=control.engine_db();c.execute("INSERT INTO commands(name,args) VALUES('speaker_on','{}'),('bogus','{}')");c.commit();c.close()
        self.step()
        c=control.engine_db();rows=c.execute("SELECT name,state,result FROM commands ORDER BY id").fetchall();c.close()
        self.assertEqual([(r["name"],r["state"]) for r in rows][-2:],[("speaker_on","done"),("bogus","error")])
        self.assertTrue(registry.running("speaker"))
    def test_adopts_running_children(self):
        self.step();pid=registry.pid("decoder")
        registry._procs.clear()                                         # as if the engine restarted
        again=engine.Engine(self.children,timers=False,tick=False,clock=lambda:self.clock[0])
        self.assertIn("decoder",again.adopted);again.step()
        self.assertEqual(registry.pid("decoder"),pid)
        registry.stop("decoder",5)
    def test_shutdown_stops_everything(self):
        self.step();self.e.command("listen",{});self.e.shutdown()
        self.assertEqual([n for n in self.children if registry.running(n)],[])

class Locks(unittest.TestCase):
    def test_exclusive_lock_excludes_second_holder(self):
        path=Path(TMP.name)/"x.lock"
        with open(path,"a") as a,open(path,"a") as b:
            ps.lock(a,blocking=False)
            with self.assertRaises(BlockingIOError):ps.lock(b,blocking=False)
            ps.unlock(a);ps.lock(b,blocking=False);ps.unlock(b)
    @unittest.skipIf(ps.IS_WIN,"shared locks are exclusive on Windows")
    def test_shared_locks_coexist(self):
        path=Path(TMP.name)/"s.lock"
        with ps.locked(path,exclusive=False),ps.locked(path,exclusive=False,blocking=False):pass
    def test_runtime_dir_follows_environment(self):
        with patch.dict(os.environ,XDG_RUNTIME_DIR=TMP.name):self.assertEqual(ps.runtime_dir(),Path(TMP.name))

class Settings(unittest.TestCase):
    def test_update_toml_round_trip_with_backup(self):
        path=Path(TMP.name)/"t.toml";path.write_text('top=1\n[station]\ncallsign="A"\n[[satellites]]\nname="X"\nnorad_id=5\n')
        control.update_toml(path,{"station":{"callsign":"N0CALL","place":'Q "town"'}})
        import tomllib
        data=tomllib.loads(path.read_text())
        self.assertEqual(data["station"],{"callsign":"N0CALL","place":'Q "town"'});self.assertEqual(data["satellites"],[{"name":"X","norad_id":5}]);self.assertEqual(data["top"],1)
        self.assertIn('callsign="A"',path.with_suffix(".toml.bak").read_text())
    def test_save_settings_validates(self):
        for bad in ({"station":{"latitude":"91"}},{"station":{"nope":1}},{"receiver":{"gain_mode":"loud"}},{"station":{"timezone":"Mars/Base"}},
                    {"receiver":{"iq_sample_rate":250000}},{"station":{"location_configured":"yes"}},{"bogus":{}}):
            with self.assertRaises(ValueError,msg=bad):control.save_settings(bad)
        control.save_settings({"station":{"latitude":"35.5","callsign":" N0CALL ","timezone":"Europe/Berlin","location_configured":True}})
        s=control.load_settings()["station"]
        self.assertEqual((s["latitude"],s["callsign"],s["timezone"],s["location_configured"]),(35.5,"N0CALL","Europe/Berlin",True))
        self.assertEqual(str(station.local_zone()),"Europe/Berlin")
        self.assertTrue(station.config()["satellites"])                # catalog entries still merge
    def test_email_password_kept_out_of_toml(self):
        control.setup_email("a@example.invalid","b@example.invalid","smtp.example.invalid",465,"secret-test-only",True)
        text=control.MAIL_PATH.read_text();self.assertNotIn("secret-test-only",text)
        secret=Path(control.email_settings()["password_file"]);self.assertEqual(secret.read_text(),"secret-test-only")
        if os.name=="posix":self.assertEqual(secret.stat().st_mode&0o777,0o600)
        with self.assertRaises(ValueError):control.setup_email("bad","b@example.invalid")

class Behaviour(unittest.TestCase):
    def test_home_selection_order(self):
        with patch.dict(os.environ,SATMACHINE_HOME="/tmp/somewhere"):self.assertEqual(station.choose_home(),Path("/tmp/somewhere").resolve())
        env={k:v for k,v in os.environ.items() if k!="SATMACHINE_HOME"}
        with patch.dict(os.environ,env,clear=True),patch.object(station,"ROOT",Path(TMP.name)/"no-checkout"):
            home=station.choose_home()
            self.assertTrue(str(home).endswith("SATMACHINE" if os.name=="nt" else "satmachine"))
    def test_refresh_runs_every_step_even_after_a_failure(self):
        import refresh,reliability
        calls=[]
        def fail(_):calls.append("sources");raise OSError("offline")
        with patch.object(refresh.station,"refresh_sources",side_effect=fail),patch.object(refresh.reliability,"refresh_tle",side_effect=lambda a:calls.append("tle")),\
             patch.object(refresh.reliability,"rebuild_passes",side_effect=lambda a:calls.append("passes")):
            self.assertEqual(refresh.main(),1)
        self.assertEqual(calls,["sources","tle","passes"])
    def test_qsstv_only_mode_records_note_without_qsstv(self):
        import general_decoder,wave
        a=Path(TMP.name)/"archive/2026-12-16/drm";(a/"images").mkdir(parents=True,exist_ok=True)
        (a/"manifest.json").write_text(json.dumps({"state":"recorded","actual_start_utc":"2026-12-16T00:00:00Z","sstv_mode":"DRM","satellite":"T","norad_id":1,"nominal_frequency_hz":1,"test":True}))
        with wave.open(str(a/"original.wav"),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(12000);w.writeframes(bytes(48000))
        with patch.object(general_decoder,"qsstv_available",return_value=False),patch.object(general_decoder.subprocess,"run") as run:
            general_decoder.scan_general(a,final=True)
        run.assert_not_called()
        state=json.loads((a/"decode-state.json").read_text());self.assertIn("not installed",state["note"]);self.assertTrue((a/"original.wav").exists())
    def test_sandbox_falls_back_when_bwrap_blocked(self):
        ps._SANDBOX.clear()
        with patch.object(ps,"IS_WIN",False),patch.object(ps.shutil,"which",return_value="/usr/bin/bwrap"),\
             patch.object(ps.subprocess,"run",return_value=subprocess.CompletedProcess([],1)):
            self.assertEqual(ps.sandbox_prefix("/w"),[])
        ps._SANDBOX.clear()
        with patch.object(ps,"IS_WIN",False),patch.object(ps.shutil,"which",return_value="/usr/bin/bwrap"),\
             patch.object(ps.subprocess,"run",return_value=subprocess.CompletedProcess([],0)):
            args=ps.sandbox_prefix("/w");self.assertEqual(args[0],"/usr/bin/bwrap");self.assertIn("--unshare-net",args);self.assertEqual(args[-2:],["/w","/w"])
        ps._SANDBOX.clear()
    def test_doctor_never_raises(self):
        names=[n for n,_,_ in control.doctor()];self.assertIn("rtl_tcp",names);self.assertIn("Station settings",names)

class Gui(unittest.TestCase):
    def test_window_constructs_offscreen(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        try:
            from PySide6.QtWidgets import QApplication
            from satmachine.gui.app import MainWindow
        except ImportError as exc:self.skipTest("PySide6 unavailable: "+str(exc))
        app=QApplication.instance() or QApplication([])
        with patch.object(control,"start_engine",return_value=False):
            w=MainWindow();w.show()
            end=time.monotonic()+3
            while time.monotonic()<end:app.processEvents();time.sleep(.02)
            self.assertEqual(w.tabs.count(),8);self.assertNotEqual(w.cards["state"].value.text(),"—")
            w.close()

if __name__=="__main__":
    try:unittest.main(verbosity=2)
    finally:
        for n in registry.names():registry.stop(n,2)
        TMP.cleanup()
