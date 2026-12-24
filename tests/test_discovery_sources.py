import sys,json,datetime as dt,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()/"src"));import fixed_clock
import discovery
class Sources(unittest.TestCase):
 def test_ariss_actual_article(self):
  data=Path("tests/discovery-live/ariss.txt").read_bytes();found=[]
  for title,url,text in discovery.documents(data,"https://www.ariss.org/press-releases.html"):
   found.extend(discovery.extract(text,url,title,dt.datetime(2026,11,1,tzinfo=dt.timezone.utc)))
  relevant=[e for e in found if e["frequency_hz"]==437550000]
  self.assertTrue(relevant,found);self.assertEqual(relevant[0]["mode"],"Robot 36");self.assertIn("2026-11-09T17:45",relevant[0]["start_utc"]);self.assertIn("2026-11-16T08:15",relevant[0]["end_utc"])
 def test_actual_umka_article_separate_blocks(self):
  from bs4 import BeautifulSoup
  text=BeautifulSoup(Path("tests/discovery-live/r4uab-article.html").read_bytes(),"html.parser").select_one("article").get_text(" ",strip=True)
  found=discovery.extract(text,"https://r4uab.ru/event","UMKA",dt.datetime(2026,12,14,tzinfo=dt.timezone.utc))
  self.assertEqual([x["date_text"] for x in found],["2026-12-15 through 2026-12-16","2026-12-19 through 2026-12-20"])
  self.assertTrue(all(e["start_utc"] is None for e in found))
 def test_english_calendar_and_ambiguity(self):
  found=discovery.extract("ISS SSTV December 20–21, 2026, 145.800 MHz or 437.550 MHz PD120","https://example.org","Test")
  self.assertEqual(len(found),1);self.assertIsNone(found[0]["start_utc"]);self.assertIn("ambiguous",found[0]["warnings"])
 def test_fetch_rejects_unexpected_redirect(self):
  class Response:
   url="https://evil.invalid/event"
   def __enter__(self):return self
   def __exit__(self,*a):pass
  with patch("urllib.request.urlopen",return_value=Response()):
   with self.assertRaises(ValueError):discovery.fetch("https://www.ariss.org/event")
if __name__=="__main__":unittest.main()
