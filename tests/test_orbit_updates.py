import sys,tempfile,sqlite3,datetime as dt,argparse,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()/"src"))
import station,orbit_data,reliability,features
class OrbitChecks(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/"data/tle").mkdir(parents=True)
  self.db=self.root/"station.sqlite3";s=sqlite3.connect(station.DB_PATH);b=sqlite3.connect(self.db);s.backup(b);b.close();s.close()
  self.patches=[patch.object(station,"DB_PATH",self.db),patch.object(reliability,"ROOT",self.root),patch.object(orbit_data,"ROOT",self.root)]
  for p in self.patches:p.start()
  self.c=features.connection();self.good=dict(self.c.execute("SELECT * FROM tle WHERE norad_id=57172").fetchone())
 def tearDown(self):
  self.c.close()
  for p in reversed(self.patches):p.stop()
  self.temp.cleanup()
 def test_reject_wrong_norad_checksum_and_stale_epoch(self):
  row=self.good
  with self.assertRaises(ValueError):orbit_data.validate(25544,row["name"],row["line1"],row["line2"])
  bad=row["line1"][:-1]+str((int(row["line1"][-1])+1)%10)
  with self.assertRaises(ValueError):orbit_data.validate(57172,row["name"],bad,row["line2"])
  with patch.object(orbit_data,"utcnow",return_value=station.utcnow()+dt.timedelta(days=10)):
   with self.assertRaises(ValueError):orbit_data.validate(57172,row["name"],row["line1"],row["line2"])
 def test_secondary_source_used_if_primary_fails(self):
  row=self.good;body=(row["name"]+"\n"+row["line1"]+"\n"+row["line2"]+"\n").encode()
  def download(url):
   if "celestrak" in url:raise OSError("offline")
   return body
  with patch.object(orbit_data,"download",side_effect=download):
   result=orbit_data.fetch(57172)
  self.assertIn("amsat.org",result[3]);self.assertEqual(result[1],row["line1"])
 def test_offline_retains_valid_cache(self):
  before=self.good.copy()
  with patch.object(station,"fetch_tle",side_effect=OSError("offline")):reliability.refresh_tle(argparse.Namespace(norad=57172))
  after=dict(self.c.execute("SELECT * FROM tle WHERE norad_id=57172").fetchone());self.assertEqual(after,before)
  self.assertEqual(self.c.execute("SELECT outcome FROM orbital_checks WHERE norad_id=57172").fetchone()[0],"cached")
 def test_newer_cache_not_replaced_with_older_epoch(self):
  row=self.good;l1=row["line1"];day=float(l1[20:32])-1;l1=l1[:20]+f"{day:012.8f}"+l1[32:68];l1+=str((sum(int(c) for c in l1 if c.isdigit())+l1.count("-"))%10)
  with patch.object(station,"fetch_tle",return_value=(row["name"],l1,row["line2"],"https://example.org/older")):reliability.refresh_tle(argparse.Namespace(norad=57172))
  self.assertEqual(dict(self.c.execute("SELECT * FROM tle WHERE norad_id=57172").fetchone()),row)
 def test_unavailable_optional_satellite_does_not_block_other_refreshes(self):
  def fetch(norad):
   row=self.c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()
   if not row:raise OSError("optional target unavailable")
   return row["name"],row["line1"],row["line2"],row["source_url"]
  with patch.object(station,"fetch_tle",side_effect=fetch):reliability.refresh_tle(argparse.Namespace(norad=None))
  self.assertEqual(self.c.execute("SELECT outcome FROM orbital_checks WHERE norad_id=40931").fetchone()[0],"unavailable")
  self.assertTrue(reliability.fresh(self.c.execute("SELECT * FROM tle WHERE norad_id=57172").fetchone()))
if __name__=="__main__":unittest.main()
