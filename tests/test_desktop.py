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
"""),encoding="utf-8")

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
        self.assertEqual(Path(str(registry.log_path("alpha"))+".graceful").read_text(encoding="utf-8"),"ok")
        self.assertFalse(registry.pid_file("alpha").exists())
    def test_crash_exit_code_recorded(self):
        registry.start("beta","crash")
        self.assertTrue(wait(lambda:not registry.running("beta")))
        self.assertEqual(registry.exit_code("beta"),3)
    def test_stale_pid_file_is_not_running(self):
        registry.pid_file("ghost").write_text(json.dumps({"pid":2**22+12345,"module":"x"}),encoding="utf-8")
        self.assertFalse(registry.running("ghost"));self.assertFalse(registry.stop("ghost"))

class ChildFailures(unittest.TestCase):
    """A failing child logs its error and exits 1; it never raises out (a dialog on Windows)."""
    def test_child_exception_is_logged_reported_and_exits_1(self):
        from satmachine import __main__ as cli
        stop=registry.stop_file("tracker");registry.clear_error("tracker")
        with patch.dict(os.environ,{"SATMACHINE_STOP":str(stop)}),patch("runpy.run_module",side_effect=RuntimeError("No receiver connected: test")),\
             patch.object(registry,"watch_stop_file"),patch("sys.stderr",new_callable=__import__("io").StringIO) as err:
            with self.assertRaises(SystemExit) as end:cli.run_module("continuous",[])
        self.assertEqual(end.exception.code,1);self.assertIn("Traceback",err.getvalue())
        self.assertEqual(registry.last_error("tracker")["message"],"No receiver connected: test")
        registry.clear_error("tracker");self.assertIsNone(registry.last_error("tracker"))
    def test_status_says_no_receiver(self):
        eng={"fresh":True,"children":{"tracker":{"running":False,"retry_in":20,"last_error":{"message":"No receiver connected: rtl_tcp did not start"}}}}
        with patch.object(control,"engine_status",return_value=eng):s=control.status()
        self.assertEqual(s["state"],"no receiver");self.assertIn("retry in 20 s",s["receiver_note"])
        eng["children"]["tracker"]["running"]=True
        with patch.object(control,"engine_status",return_value=eng):self.assertNotIn("receiver_error",control.status())
    def test_selection_shows_without_receiver(self):
        import features
        features.preset(preset_id=features.all_presets()[0]["id"])
        chosen=features.all_presets()[0]
        with patch.object(control,"engine_status",return_value={"fresh":True,"children":{}}):s=control.status()
        self.assertEqual((s["satellite"],s["planned_frequency_hz"]),(chosen["name"],chosen["frequency_hz"]))
    def test_fresh_install_fetches_keps_at_once(self):
        for have,delay in ((False,0),(True,engine.FIRST_JOBS)):
            with patch.object(engine,"have_orbits",return_value=have):e=engine.Engine({},timers=True,tick=False,clock=lambda:500.)
            self.assertEqual(e.next_job["refresh"],500.+delay)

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
        status=json.loads((station.HOME/"data/engine-status.json").read_text(encoding="utf-8"))
        self.assertTrue(status["children"]["decoder"]["running"]);self.assertEqual(status["pid"],os.getpid())
    def test_listening_waits_for_a_receiver(self):
        self.e.listening=True;self.e.state["manual"].wall_started=time.time()-5
        stop=registry.stop_file("manual")
        with patch.dict(os.environ,{"SATMACHINE_STOP":str(stop)}):registry.report_error(RuntimeError("No receiver connected: test"))
        self.assertTrue(self.e.waiting_for_receiver("manual"))
        self.step();self.assertTrue(self.e.listening)                    # kept, and the child is retried
        self.assertTrue(registry.running("manual") or self.e.state["manual"].next_try>0)
        registry.clear_error("manual");self.e.halt("manual")
        self.step();self.assertFalse(self.e.listening)                   # any other end stops listening
    def test_restart_after_child_dies(self):
        self.step();pid=registry.pid("decoder");ps.kill_pid(pid)
        self.assertTrue(wait(lambda:not registry.running("decoder")));self.step();self.step(advance=6)
        self.assertTrue(registry.running("decoder"));self.assertNotEqual(registry.pid("decoder"),pid)
    def test_listen_hands_receiver_from_tracker(self):
        self.step();self.assertTrue(registry.running("tracker"))
        self.e.command("listen",self.me())
        self.assertFalse(registry.running("tracker"));self.assertTrue(registry.running("manual"));self.assertTrue(registry.running("speaker"))
        self.step();self.assertFalse(registry.running("tracker"))         # held off while listening
        with self.assertRaises(RuntimeError):self.e.command("listen",self.me())
        self.e.command("stop_listen",self.me());self.step()
        self.assertFalse(registry.running("manual"));self.assertTrue(registry.running("tracker"))
    def me(self):return {"instance_id":self.e.instance_id}
    def queue(self,*rows):
        c=control.engine_db();ids=[c.execute("INSERT INTO commands(name,args) VALUES(?,?)",row).lastrowid for row in rows];c.commit();c.close()
        return ids
    def results(self,ids):
        c=control.engine_db();rows={r["id"]:(r["state"],json.loads(r["result"] or "{}")) for r in c.execute("SELECT id,state,result FROM commands").fetchall()};c.close()
        return [rows[i] for i in ids]
    def test_commands_through_database(self):
        me=json.dumps(self.me())
        ids=self.queue(("speaker_on",me),("bogus",me))
        self.step()
        self.assertEqual([state for state,_ in self.results(ids)],["done","error"])
        self.assertTrue(registry.running("speaker"))
    def test_external_commands_need_this_engine_instance(self):
        old=engine.Engine(self.children,timers=False,tick=False,clock=lambda:self.clock[0])   # an earlier generation
        self.assertNotEqual(old.instance_id,self.e.instance_id);self.assertEqual(len(self.e.instance_id),32)
        refused=(None,"","null","{}","[]",'"x"','{"instance_id":null}','{"instance_id":""}','{"instance_id":0}','{"instance_id":[]}',
                 '{"instance_id":%s}'%json.dumps(old.instance_id),'{"instance_id":%s}'%json.dumps(self.e.instance_id.upper()),
                 '{"instance_id":%s}'%json.dumps(self.e.instance_id+" "),'{"instance_id":%s}'%json.dumps(self.e.instance_id[:-1]))
        for name in control.ENGINE_COMMANDS:
            with self.subTest(name):
                ids=self.queue(*[(name,args) for args in refused]);self.step()
                for (state,result),args in zip(self.results(ids),refused):
                    self.assertEqual(state,"error",args);self.assertIn("not for this station engine instance",result["error"])
                for args in (None,{},[],{"instance_id":None},{"instance_id":""},{"instance_id":old.instance_id}):
                    with self.assertRaises(PermissionError):self.e.command(name,args)
        self.assertFalse(self.e.stop.is_set());self.assertFalse(self.e.listening)          # no refused shutdown/listen ran
        self.assertFalse(registry.running("speaker"));self.assertFalse(registry.running("manual"))
        ids=self.queue(("speaker_on",json.dumps(self.me())));self.step()                 # the current ID is accepted
        self.assertEqual(self.results(ids)[0][0],"done");self.assertTrue(registry.running("speaker"))
        status=json.loads((station.HOME/"data/engine-status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["instance_id"],self.e.instance_id)
    def test_send_names_the_running_instance(self):
        self.step()
        with patch.object(control,"engine_running",return_value=True):
            self.assertEqual(control.current_instance_id(),self.e.instance_id)
            with self.assertRaises(ValueError):control.send("refresh",wait=.1,instance_id=self.e.instance_id)   # callers cannot choose it
            control.send("speaker_on",wait=.1)
        c=control.engine_db();args=json.loads(c.execute("SELECT args FROM commands ORDER BY id DESC LIMIT 1").fetchone()[0]);c.close()
        self.assertEqual(args,{"instance_id":self.e.instance_id})
        self.step();self.assertTrue(registry.running("speaker"))
        for bad in ({},{"instance_id":None},{"instance_id":""}):
            with patch.object(control,"engine_running",return_value=True),patch.object(control,"engine_status",return_value=dict(bad,fresh=True)),\
                 patch.object(control,"start_engine",return_value=False):
                self.assertIsNone(control.current_instance_id())
                with self.assertRaises(RuntimeError):control.send("refresh",wait=.1)            # never queued without an ID
                self.assertEqual(control.send("shutdown",wait=.1)["message"],"Station engine is not running")
    def test_adopts_running_children(self):
        self.step();pid=registry.pid("decoder")
        registry._procs.clear()                                         # as if the engine restarted
        again=engine.Engine(self.children,timers=False,tick=False,clock=lambda:self.clock[0])
        self.assertIn("decoder",again.adopted);again.step()
        self.assertEqual(registry.pid("decoder"),pid)
        registry.stop("decoder",5)
    def test_shutdown_stops_everything(self):
        self.step();self.e.command("listen",self.me());self.e.shutdown()
        self.assertEqual([n for n in self.children if registry.running(n)],[])

class StopEngine(unittest.TestCase):
    """A real engine loop in a thread with dummy children: stop returns only when nothing holds the SDR."""
    def setUp(self):
        p=patch.object(registry,"command",side_effect=fake_command);p.start();self.addCleanup(p.stop)
        self.addCleanup(lambda:[registry.stop(n,2) for n in registry.names()])
    def test_stop_engine_waits_for_the_children(self):
        import threading
        e=engine.Engine({"decoder":("sleepy",),"tracker":("sleepy",)},timers=False,tick=False)
        t=threading.Thread(target=e.run,args=(.05,));t.start();self.addCleanup(t.join);self.addCleanup(e.stop.set)
        self.assertTrue(wait(lambda:control.engine_running() and registry.running("tracker")))
        self.assertTrue(control.engine_present())
        self.assertIn("SDR is free",control.stop_engine(20)["message"])
        self.assertFalse(registry.running("tracker"));self.assertFalse(registry.running("decoder"));self.assertFalse(control.engine_present())
        self.assertEqual(control.stop_engine(5)["message"],"Station engine is not running")
    def test_children_of_a_dead_engine_are_stopped(self):
        registry.start("tracker","sleepy")
        self.assertTrue(wait(lambda:Path(str(registry.log_path("tracker"))+".ready").exists()))
        self.assertFalse(control.engine_present())
        self.assertIn("SDR is free",control.stop_engine(5)["message"]);self.assertFalse(registry.running("tracker"))
    def test_busy_engine_is_not_reported_as_stopped(self):
        stale={"pid":os.getpid(),"updated":time.time()-20,"fresh":False,"children":{}}
        with patch.object(control,"engine_status",return_value=stale):
            self.assertFalse(control.engine_running());self.assertTrue(control.engine_present())
            with self.assertRaises(RuntimeError):control.stop_engine(.5)
        from satmachine.__main__ import main
        with patch.object(control,"stop_engine",side_effect=RuntimeError("still busy")):self.assertEqual(main(["stop"]),1)

class Locks(unittest.TestCase):
    def test_exclusive_lock_excludes_second_holder(self):
        path=Path(TMP.name)/"x.lock"
        with open(path,"a",encoding="utf-8") as a,open(path,"a",encoding="utf-8") as b:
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
        path=Path(TMP.name)/"t.toml";path.write_text('top=1\n[station]\ncallsign="A"\n[[satellites]]\nname="X"\nnorad_id=5\n',encoding="utf-8")
        control.update_toml(path,{"station":{"callsign":"N0CALL","place":'Q "town"'}})
        import tomllib
        data=tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["station"],{"callsign":"N0CALL","place":'Q "town"'});self.assertEqual(data["satellites"],[{"name":"X","norad_id":5}]);self.assertEqual(data["top"],1)
        self.assertIn('callsign="A"',path.with_suffix(".toml.bak").read_text(encoding="utf-8"))
    def test_save_settings_validates(self):
        for bad in ({"station":{"latitude":"91"}},{"station":{"nope":1}},{"receiver":{"gain_mode":"loud"}},{"station":{"timezone":"Mars/Base"}},
                    {"receiver":{"iq_sample_rate":250000}},{"station":{"location_configured":"yes"}},{"receiver":{"bias_tee":"true"}},{"bogus":{}}):
            with self.assertRaises(ValueError,msg=bad):control.save_settings(bad)
        control.save_settings({"station":{"latitude":"35.5","callsign":" N0CALL ","timezone":"Europe/Berlin","location_configured":True}})
        s=control.load_settings()["station"]
        self.assertEqual((s["latitude"],s["callsign"],s["timezone"],s["location_configured"]),(35.5,"N0CALL","Europe/Berlin",True))
        self.assertEqual(str(station.local_zone()),"Europe/Berlin")
        self.assertTrue(station.config()["satellites"])                # catalog entries still merge
        self.assertIs(control.load_settings()["receiver"].get("bias_tee",False),False)  # off unless switched on
        control.save_settings({"receiver":{"bias_tee":True}});self.assertIs(control.load_settings()["receiver"]["bias_tee"],True)
        control.save_settings({"receiver":{"bias_tee":False}});self.assertIs(control.load_settings()["receiver"]["bias_tee"],False)
    def test_email_password_kept_out_of_toml(self):
        control.setup_email("a@example.invalid","b@example.invalid","smtp.example.invalid",465,"secret-test-only",True)
        text=control.MAIL_PATH.read_text(encoding="utf-8");self.assertNotIn("secret-test-only",text)
        secret=Path(control.email_settings()["password_file"]);self.assertEqual(secret.read_text(encoding="utf-8"),"secret-test-only")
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
        (a/"manifest.json").write_text(json.dumps({"state":"recorded","actual_start_utc":"2026-12-16T00:00:00Z","sstv_mode":"DRM","satellite":"T","norad_id":1,"nominal_frequency_hz":1,"test":True}),encoding="utf-8")
        with wave.open(str(a/"original.wav"),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(12000);w.writeframes(bytes(48000))
        with patch.object(general_decoder,"qsstv_available",return_value=False),patch.object(general_decoder.subprocess,"run") as run:
            general_decoder.scan_general(a,final=True)
        run.assert_not_called()
        state=json.loads((a/"decode-state.json").read_text(encoding="utf-8"));self.assertIn("not installed",state["note"]);self.assertTrue((a/"original.wav").exists())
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

class GridSquare(unittest.TestCase):
    """Maidenhead locator -> station location (installers call `satmachine location GRID`)."""
    def setUp(self):control.save_settings({"station":{"location_configured":False,"grid_square":""}})
    def test_conversion_matches_reference_squares(self):
        import maidenhead as m
        for grid,lat,lon in (("JN58td",48.14583,11.625),("FN31pr",41.72917,-72.70833),("IO91",51.5,-1.0),("AA00aa",-89.97917,-179.95833),("RR99xx",89.97917,179.95833)):
            self.assertEqual(m.to_latlon(grid),(lat,lon),grid);self.assertEqual(m.from_latlon(lat,lon,len(grid)),grid)
        la,lo=m.to_latlon("JN58td25");self.assertEqual(m.from_latlon(la,lo,8),"JN58td25")
        self.assertEqual(m.normalize(" jn58TD "),"JN58td")
        for bad in ("","JN5","JN58t","SN58","JN58yd","JN58td2","JN58tdab","JN58td253",None):
            with self.assertRaises(ValueError,msg=bad):m.normalize(bad)
    def test_set_grid_writes_location(self):
        self.assertFalse(control.location()[0])
        r=control.set_grid("fn31PR")
        self.assertEqual(control.location(),(True,41.72917,-72.70833,"FN31pr"));self.assertIn("FN31pr",r["message"])
        with self.assertRaises(ValueError):control.set_grid("ZZ99")
        self.assertEqual(control.location()[3],"FN31pr")                    # a bad entry changes nothing
        with self.assertRaises(ValueError):control.save_settings({"station":{"grid_square":"nope"}})
    def test_cli_location_command(self):
        from satmachine.__main__ import main
        self.assertEqual(main(["location"]),1)                               # not set yet
        self.assertEqual(main(["location","XX00"]),2)                        # invalid
        self.assertEqual(main(["location","JN58td"]),0);self.assertEqual(control.location()[3],"JN58td")
        self.assertEqual(main(["location","--if-unset","FN31pr"]),0);self.assertEqual(control.location()[3],"JN58td")
        self.assertEqual(main(["location"]),0)
    def test_gui_first_start_prompt(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        try:
            from PySide6.QtWidgets import QApplication,QInputDialog
            from satmachine.gui.app import MainWindow
        except ImportError as exc:self.skipTest("PySide6 unavailable: "+str(exc))
        app=QApplication.instance() or QApplication([])
        with patch.object(control,"start_engine",return_value=False):
            w=MainWindow()
            with patch.object(QInputDialog,"getText",return_value=("",False)):self.assertFalse(w.ask_location())   # skip
            self.assertFalse(control.location()[0])
            answers=iter([("bogus",True),("JN58td",True)])
            with patch.object(QInputDialog,"getText",side_effect=lambda *a,**k:next(answers)):self.assertTrue(w.ask_location())
            self.assertEqual(control.location()[3],"JN58td");self.assertEqual(w.fields[("station","grid_square")].text(),"JN58td")
            with patch.object(QInputDialog,"getText",side_effect=AssertionError("asked again")):self.assertFalse(w.ask_location())
            w.close()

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
    def test_closing_offers_to_release_the_sdr(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        try:
            from PySide6.QtWidgets import QApplication,QMessageBox
            from satmachine.gui.app import MainWindow
        except ImportError as exc:self.skipTest("PySide6 unavailable: "+str(exc))
        app=QApplication.instance() or QApplication([]);self.addCleanup(control.WINDOW_PATH.unlink,missing_ok=True)
        def pump(cond):
            end=time.monotonic()+5
            while time.monotonic()<end and not cond():app.processEvents();time.sleep(.02)
            return cond()
        def answer(text,remember=False):
            def run(box):
                if remember:box.checkBox().setChecked(True)
                next(b for b in box.buttons() if b.text().replace("&","")==text).click()
            return patch.object(QMessageBox,"exec",run)
        never=patch.object(QMessageBox,"exec",side_effect=AssertionError("asked"))
        self.assertEqual(control.on_close(),"ask")
        with patch.object(control,"start_engine",return_value=False),patch.object(control,"engine_present",return_value=True),\
             patch.object(control,"stop_engine",return_value={"message":"ok"}) as stop:
            w=MainWindow();w.show()
            with answer("Cancel"):self.assertFalse(w.close())
            self.assertTrue(w.isVisible())
            with answer("Keep receiving"):self.assertTrue(w.close())           # unattended reception goes on
            stop.assert_not_called()
            w=MainWindow();w.show()
            with answer("Stop and release SDR",remember=True):w.close()
            self.assertTrue(w.isVisible())                                     # open until the SDR is free
            self.assertTrue(pump(lambda:not w.isVisible()));stop.assert_called_once()
            self.assertEqual(control.on_close(),"stop")
            w=MainWindow();w.show()
            with never:w.close();self.assertTrue(pump(lambda:not w.isVisible()))   # remembered
            self.assertEqual(stop.call_count,2)
            w=MainWindow();w.show();w.session_ending()
            with never:self.assertTrue(w.close())                              # logout is not held up
            self.assertEqual(stop.call_count,2)
            stop.side_effect=RuntimeError("busy");w=MainWindow();w.show()
            with patch.object(QMessageBox,"warning") as warn:
                w.close();self.assertTrue(pump(lambda:not w.isVisible()));warn.assert_called_once()
        with self.assertRaises(ValueError):control.set_on_close("maybe")

if __name__=="__main__":
    try:unittest.main(verbosity=2)
    finally:
        for n in registry.names():registry.stop(n,2)
        TMP.cleanup()
