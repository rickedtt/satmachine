"""Offline pass audio checks: temporary files and request fakes only; never plays audio."""
import base64,datetime as dt,hashlib,json,shutil,subprocess,sys,tempfile,unittest,wave
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from audio_monitor import chunk
import dashboard

class AudioMonitor(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.archive=self.root/"archive"/"pass";self.archive.mkdir(parents=True)
  self.wav=self.archive/"original.wav";self.live=self.root/"live.json";self.now=dt.datetime.now(dt.timezone.utc)
  self.pcm=b"\x01\x00\xff\x7f\x00\x80\xff\xff"*24000
  with wave.open(str(self.wav),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(self.pcm)
  self.status={"state":"recording","archive":str(self.archive),"updated_utc":self.now.isoformat(),"satellite":"SYNTHETIC"}
  self.write()
 def tearDown(self):self.tmp.cleanup()
 def write(self):self.live.write_text(json.dumps(self.status),encoding="utf-8")
 def read(self,**kw):return chunk(self.live,self.root/"archive",now=self.now,**kw)
 def test_ham_monitor_rollover(self):
  import ham_monitor as hm
  path=self.root/'monitor'
  d=self.read()
  self.status.update(state='monitoring',terrestrial=True);self.write()
  with patch.object(hm,'ring_path',return_value=path):
   hm.publish(path,d['session'],48000,108000,self.pcm+b'\x11\x22'*12000)
   n=self.read(cursor=d['cursor'],session=d['session'])
   self.assertEqual(base64.b64decode(n['pcm']),b'\x11\x22'*12000)
   self.assertTrue(n['monitor_only'])
   self.assertLessEqual(path.stat().st_size,192036)
   hm.publish(path,'x'*24,48000,200000,self.pcm)
   self.assertEqual(self.read()['state'],'waiting')
 def test_new_satellite_reservation_preempts_monitor(self):
  import ham_monitor as hm,sqlite3
  db=self.root/'test.db'
  with sqlite3.connect(db) as c:
   c.executescript("CREATE TABLE events(id,status);INSERT INTO events VALUES(1,'active');CREATE TABLE passes(event_id,status,record_start_utc,record_end_utc);")
   self.assertFalse(hm.due(db,self.now))
   c.execute("INSERT INTO passes VALUES(1,'scheduled',?,?)",tuple((self.now+dt.timedelta(seconds=i)).isoformat().replace('+00:00','Z') for i in (25,500)));c.commit()
   self.assertTrue(hm.due(db,self.now))
 def test_pass_switch_and_temporary_monitor(self):
  import pass_audio as pa
  (self.root/'data').mkdir()
  self.assertTrue(pa.saving(self.root))
  pa.set_saving(self.root,False);self.assertFalse(pa.saving(self.root))
  original=self.wav.read_bytes()
  with patch.object(pa,'runtime',return_value=self.root):
   self.status.update(save_pass_audio=False);self.write()
   temp=pa.source(self.archive,self.status);temp.write_bytes(original)
   self.assertTrue(self.read()['pcm'])
   pa.release(self.archive,self.status);self.assertTrue(temp.exists())
   self.status.update(state='recorded')
   state=self.archive/'decode-state.json'
   state.write_text('{}',encoding="utf-8");pa.release(self.archive,self.status);self.assertTrue(temp.exists())
   state.write_text('{"finished_duration_seconds":2}',encoding="utf-8");pa.release(self.archive,self.status)
   self.assertFalse(temp.exists());self.assertEqual(original,self.wav.read_bytes())
  pa.set_saving(self.root,True);self.assertTrue(pa.saving(self.root))
  self.assertEqual(pa.source(self.archive,{}),self.wav)
 def test_station_speaker_level_and_default_output(self):
  import station_speaker as speaker,numpy as np
  raw=np.array([40,10,70,50]*100,dtype='<i2').tobytes()
  self.assertEqual(speaker.render(raw,0),bytes(len(raw)))
  out=np.frombuffer(speaker.render(raw,.25),dtype='<i2')
  self.assertGreater(out.max(),100);self.assertLessEqual(abs(out).max(),8192)
  with patch.object(speaker,'config',return_value={'archive':{'root':str(self.root)}}),patch.object(speaker,'chunk',side_effect=[dict(state='recording',session='a',cursor=400,sample_rate=24000,pcm=base64.b64encode(raw)),dict(state='waiting')]),patch.object(speaker,'level',return_value=.25),patch.object(speaker.subprocess,'Popen') as player:
   speaker.play()
   cmd=player.call_args.args[0]
   self.assertEqual(cmd[cmd.index('-D')+1],'default')
   written=player.return_value.stdin.write.call_args.args[0]
   frames=np.frombuffer(written,dtype='<f4').reshape(-1,2)
   self.assertEqual(len(frames),round(44100*len(out)/24000))
   np.testing.assert_array_equal(frames[:,0],frames[:,1])
   self.assertEqual(frames[0,0],out[0]/32768.)
   self.assertLessEqual(abs(frames).max(),.25)
   self.assertEqual(len(speaker.stereo441(raw,48000,1)),round(len(out)*44100/48000)*8)
   self.assertEqual(speaker.stereo441(raw,24000,0),bytes(len(written)))
   player.return_value.terminate.assert_called_once()
 def test_isolated_cliamp_receiver(self):
  import station_speaker as speaker,cliamp_output as co
  env=co.isolated_environment('/run/user/42','/private')
  self.assertEqual(env['XDG_RUNTIME_DIR'],'/private')
  self.assertEqual(env['PIPEWIRE_RUNTIME_DIR'],'/run/user/42')
  with patch.dict('os.environ',SSTV_SPEAKER_PLAYER='cliamp'),patch.object(speaker,'config',return_value={'archive':{'root':str(self.root)}}),patch.object(speaker,'chunk',side_effect=[dict(state='recording',session='a',cursor=400,sample_rate=24000,pcm=base64.b64encode(self.pcm)),dict(state='waiting')]),patch.object(speaker,'level',return_value=.25),patch.object(co,'LocalPlayer') as player:
   speaker.play()
   player.return_value.write.assert_called_once_with(speaker.stereo441(self.pcm,24000,.25))
   player.return_value.close.assert_called_once()
 def test_optional_ham_recording(self):
  import ham_record as hr
  from types import SimpleNamespace
  path=self.root/'request';folder=self.root/'manual';folder.mkdir()
  live=dict(self.status,terrestrial=True,ham_session='a',state='monitoring')
  recorder=hr.Recorder(folder,'HAM',{},24000,lambda p,v:p.write_text(json.dumps(v),encoding="utf-8"))
  recorder.switch(hr.wanted('a',path),self.now);recorder.write(self.pcm)
  self.assertEqual(list(folder.iterdir()),[])
  with self.assertRaises(ValueError):hr.request(dict(live,terrestrial=False),'a',True,self.now,path)
  hr.request(live,'a',True,self.now,path)
  self.assertFalse(hr.wanted('b',path))
  with patch.object(hr.shutil,'disk_usage',return_value=SimpleNamespace(free=4*1024**3)):
   for i in range(2):
    recorder.switch(hr.wanted('a',path),self.now+dt.timedelta(seconds=i))
    recorder.write(self.pcm);recorder.switch(False,self.now);recorder.write(self.pcm)
  files=list(folder.rglob('original.wav'));self.assertEqual(len(files),2)
  for f in files:
   with wave.open(str(f)) as w:self.assertEqual(w.readframes(999999),self.pcm)
   self.assertEqual(json.loads((f.parent/'manifest.json').read_text(encoding="utf-8"))['state'],'recorded')
  hr.request(live,'a',False,self.now,path);self.assertFalse(hr.wanted('a',path))
  with patch.object(hr.shutil,'disk_usage',return_value=SimpleNamespace(free=123)):
   recorder.switch(True,self.now);self.assertFalse(recorder.wav);self.assertTrue(recorder.error)
 def test_listen_without_archive(self):
  import ham_monitor as hm
  path=self.root/'memory'
  self.status.update(state='monitoring',terrestrial=True,ham_session='a'*24)
  del self.status['archive'];self.write()
  hm.publish(path,'a'*24,24000,96000,self.pcm)
  with patch.object(hm,'ring_path',return_value=path):
   d=self.read();self.assertTrue(d['monitor_only']);self.assertTrue(d['pcm'])
 def test_join_near_live_with_bounded_pcm(self):
  d=self.read();self.assertEqual(d["state"],"recording");self.assertTrue(d["reset"]);self.assertEqual(len(base64.b64decode(d["pcm"])),48000)
 def test_append_continues_without_duplicates(self):
  d=self.read()
  with wave.open(str(self.wav),"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(self.pcm+b"\x01\x00"*12000)
  n=self.read(cursor=d["cursor"],session=d["session"]);self.assertFalse(n["reset"]);self.assertEqual(base64.b64decode(n["pcm"]),b"\x01\x00"*12000)
 def test_no_new_audio_empty_chunk(self):
  d=self.read();n=self.read(cursor=d["cursor"],session=d["session"]);self.assertEqual(n["pcm"],"")
 def test_session_change_resets_cursor(self):
  d=self.read(cursor=999999,session="old");self.assertTrue(d["reset"]);self.assertEqual(d["cursor"],len(self.pcm)//2)
 def test_stale_heartbeat_does_not_play_old_pass(self):
  self.status["updated_utc"]=(self.now-dt.timedelta(seconds=11)).isoformat();self.write();self.assertEqual(self.read()["state"],"waiting")
 def test_idle_waits(self):
  self.status["state"]="tracking";self.write();self.assertEqual(self.read()["state"],"waiting")
 def test_path_outside_archive_rejected(self):
  self.status["archive"]=str(self.root);self.write()
  with self.assertRaises(ValueError):self.read()
 def test_symlink_audio_rejected(self):
  other=self.root/"other.wav";self.wav.rename(other);self.wav.symlink_to(other)
  with self.assertRaises(ValueError):self.read()
 def test_bad_cursor_rejected(self):
  for cursor in [-1,"garbage",2**54]:
   with self.assertRaises(ValueError):self.read(cursor=cursor)
 def test_reads_never_change_recording(self):
  before=hashlib.sha256(self.wav.read_bytes()).digest();self.read();self.assertEqual(hashlib.sha256(self.wav.read_bytes()).digest(),before)
 def test_missing_recording_waits(self):
  self.wav.unlink();self.assertEqual(self.read()["state"],"waiting")
 def request(self,headers=None,client="127.0.0.1"):
  h=dashboard.Handler.__new__(dashboard.Handler);h.path="/api/audio";h.headers={"Host":"127.0.0.1:8765","X-Station-Token":dashboard.CONTROL_TOKEN};h.headers.update(headers or {});h.client_address=(client,1)
  result=[];h.send_bytes=lambda data,kind,status=200,**kw:result.append((status,data))
  with patch.object(dashboard,"config",return_value={"archive":{"root":str(self.root/"archive")}}),patch.object(dashboard,"ROOT",self.root),patch("audio_monitor.chunk",return_value={"state":"waiting"}):
   h.do_GET()
  return result[0][0]
 def test_endpoint_requires_token(self):self.assertEqual(self.request({"X-Station-Token":""}),403)
 def test_endpoint_rejects_cross_origin(self):self.assertEqual(self.request({"Origin":"https://example.invalid"}),403)
 def test_endpoint_rejects_remote_client_and_host(self):
  self.assertEqual(self.request(client="10.0.0.1"),403);self.assertEqual(self.request({"Host":"example.invalid"}),403)
 def test_endpoint_accepts_authorized_local_request(self):self.assertEqual(self.request(),200)
 def test_client_logic_with_fake_audio_context(self):
  if not shutil.which("node"):self.skipTest("Node unavailable")
  subprocess.run(["node",str(Path(__file__).with_name("audio_monitor_client.cjs"))],check=True)

if __name__=="__main__":unittest.main(verbosity=2)
