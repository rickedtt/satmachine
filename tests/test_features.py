import sys,json,tempfile,sqlite3,datetime as dt,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()/"src"))
import fixed_clock
import station,features,discovery,continuous,reliability
class Features(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"station.sqlite3";source=sqlite3.connect(station.DB_PATH);dest=sqlite3.connect(self.path);source.backup(dest);source.close();dest.close()
  self.patch=patch.object(station,"DB_PATH",self.path);self.patch.start();self.c=features.connection()
  self.c.execute("DELETE FROM passes");self.c.execute("DELETE FROM events");self.c.execute("DELETE FROM receiver_control");self.c.execute("DELETE FROM receiver_setup");self.c.execute("DELETE FROM event_candidates");self.c.commit()
 def tearDown(self):self.c.close();self.patch.stop();self.tmp.cleanup()
 def test_discovery_pending_split_and_dedup(self):
  text="UMKA-1 SSTV 15 — 16 декабря и 19 — 20 декабря 2026. 17 — 18 декабря 2026 technical break. 437.625 MHz Robot 36"
  found=discovery.extract(text,"https://example.org/event","Test",dt.datetime(2026,12,14,tzinfo=dt.timezone.utc))
  self.assertEqual(len(found),2,found);self.assertTrue(all(x["start_utc"] is None for x in found));self.assertEqual(discovery.stage(self.c,found),2);self.assertEqual(discovery.stage(self.c,found),0)
  self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],0)
  with self.assertRaises(ValueError):features.review(1,"approve",{})
 def test_explicit_approval_scheduler(self):
  tomorrow=station.utcnow()+dt.timedelta(days=1);end=tomorrow+dt.timedelta(hours=12)
  text=f"ISS SSTV from {station.iso(tomorrow)} to {station.iso(end)} 145.800 MHz PD120"
  found=discovery.extract(text,"https://example.org/event","Future");self.assertEqual(len(found),1)
  discovery.stage(self.c,found);result=features.review(1,"approve",{});self.assertTrue(result["event_id"])
  self.assertGreater(self.c.execute("SELECT count(*) FROM passes WHERE status='scheduled'").fetchone()[0],0)
  features.review(1,"approve",{});self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],1)
 def test_preset_then_target_and_next_pass(self):
  features.preset(25544);self.assertFalse(self.c.execute("SELECT * FROM receiver_control").fetchone())
  result=features.track(25544);self.assertTrue(result["pass_id"])
  target=continuous.select_target(self.c,station.config(),station.utcnow());self.assertEqual(target,(25544,145800000,"ISS"))
  features.track(25544);self.assertEqual(self.c.execute("SELECT count(*) FROM passes").fetchone()[0],1)
 def test_running_priority_and_busy_guard(self):
  features.track(25544);self.c.execute("UPDATE passes SET status='running'");self.c.commit()
  with self.assertRaises(RuntimeError):features.track(57172)
  self.assertEqual(continuous.select_target(self.c,station.config(),station.utcnow())[0],25544)
 def test_approval_reuses_covering_manual_event(self):
  start=station.utcnow()+dt.timedelta(days=1);end=start+dt.timedelta(hours=12)
  self.c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,sstv_mode,source_url,source_title,source_checked_utc) VALUES(?,?,?,?,?,?,?,?,?)",("ISS",25544,station.iso(start-dt.timedelta(hours=1)),station.iso(end+dt.timedelta(hours=1)),145800000,"PD120","manual://test","Existing",station.iso(station.utcnow())));self.c.commit()
  found=discovery.extract(f"ISS SSTV {station.iso(start)} to {station.iso(end)} 145.800 MHz PD120","https://example.org/event","Future");discovery.stage(self.c,found)
  result=features.review(1,"approve",{});self.assertEqual(result["event_id"],1);self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],1)
 def test_dismiss_does_not_activate(self):
  text="ISS SSTV 2027-01-01T12:00:00Z to 2027-01-02T12:00:00Z 145.800 MHz PD120";discovery.stage(self.c,discovery.extract(text,"https://example.org","Test"))
  features.review(1,"dismiss",{});self.assertEqual(self.c.execute("SELECT count(*) FROM events").fetchone()[0],0)
 def test_old_and_untracked_not_staged(self):
  self.assertEqual(discovery.extract("ISS SSTV 2020-01-01T00:00:00Z to 2020-01-02T00:00:00Z","https://example.org","Old"),[])
  self.assertEqual(discovery.extract("SO-50 SSTV 2027-01-01T00:00:00Z to 2027-01-02T00:00:00Z","https://example.org","Unknown"),[])
if __name__=="__main__":unittest.main()
