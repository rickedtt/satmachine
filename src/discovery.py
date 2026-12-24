"""Public-source discovery. Evidence is staged; this module never activates events."""
import datetime as dt,hashlib,json,re,urllib.request,urllib.parse,xml.etree.ElementTree as ET
from pathlib import Path
from bs4 import BeautifulSoup
from dateutil import parser
from features import connection,satellites
from station import ROOT,HOME,utcnow,iso
SOURCES=[
 ("ARISS announcements","https://www.ariss.org/press-releases.html"),
 ("ARISS SSTV","https://www.ariss.org/upcoming-sstv-events.html"),
 ("AMSAT News","https://www.amsat.org/feed/"),
 ("R4UAB SSTV","https://r4uab.ru/category/sstv/feed/"),
 ("OscarWatch","https://oscarwatch.org/sstv/events")]
MONTHS={"january":1,"february":2,"march":3,"april":4,"may":5,"june":6,"july":7,"august":8,"september":9,"october":10,"november":11,"december":12,"января":1,"февраля":2,"марта":3,"апреля":4,"мая":5,"июня":6,"июля":7,"августа":8,"сентября":9,"октября":10,"ноября":11,"декабря":12}
def fetch(url):
 req=urllib.request.Request(url,headers={"User-Agent":"SATMACHINE/0.3 (receive-only event review)"})
 with urllib.request.urlopen(req,timeout=18) as r:
  if urllib.parse.urlparse(r.url).hostname!=urllib.parse.urlparse(url).hostname:raise ValueError("Unexpected cross-site redirect")
  data=r.read(2_000_001)
  if len(data)>2_000_000:raise ValueError("Source exceeds 2 MB limit")
  return data
def windows(text):
 """Extract explicit timestamp pairs, or separate calendar ranges without inventing boundaries."""
 out=[]
 text=re.sub(r"\b("+"|".join(list(MONTHS)[:12])+r")\s+(\d{1,2})\s*[-–—]\s*(\d{1,2}),?\s+(20\d\d)",lambda m:m[2]+" — "+m[3]+" "+m[1]+" "+m[4],text,flags=re.I)
 # ISO dates with explicit offsets are unambiguous.
 stamps=re.findall(r"\b20\d\d-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)",text)
 for i in range(0,len(stamps)-1,2):
  a=parser.isoparse(stamps[i]);b=parser.isoparse(stamps[i+1])
  if b>a:out.append((iso(a),iso(b),stamps[i]+" — "+stamps[i+1],[]))
 if out:return out
 # Month-first English with published UTC/GMT, including ARISS prose.
 months="|".join(list(MONTHS)[:12])
 pattern=r"\b("+months+r")\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?\s*(?:beginning at|at|@)?\s*(\d{1,2}:\d{2})\s*(UTC|GMT)"
 matches=list(re.finditer(pattern,text,re.I))
 yearmatch=re.search(r"\b(20\d\d)\b",text);year=int(yearmatch.group(1)) if yearmatch else None
 for i in range(0,len(matches)-1,2):
  ts=[]
  for m in matches[i:i+2]:
   y=int(m[3]) if m[3] else year
   if y:ts.append(dt.datetime(y,MONTHS[m[1].lower()],int(m[2]),*map(int,m[4].split(":")),tzinfo=dt.timezone.utc))
  if len(ts)==2 and ts[1]>ts[0]:out.append((iso(ts[0]),iso(ts[1]),matches[i][0]+" — "+matches[i+1][0],["Year inferred from article; review"] if not all(m[3] for m in matches[i:i+2]) else []))
 if out:return out
 # Calendar-only ranges. A shared month/year may follow two day ranges.
 pattern=r"(\d{1,2})\s*[-–—]\s*(\d{1,2})(?:\s+("+ "|".join(MONTHS)+r"))?(?:\s*,?\s*(20\d\d))?"
 for m in re.finditer(pattern,text,re.I):
  context=text[m.end():m.end()+45].split(".")[0]
  prefix=text[max(0,m.start()-30):m.start()].split(".")[-1]
  if re.search(r"technical break|no sstv|перерыв",prefix,re.I):continue
  if re.search(r"technical break|no sstv|перерыв",context,re.I):continue
  tail=text[m.end():m.end()+75]
  month=m[3] or next((name for name in MONTHS if re.search(r"\b"+name+r"\b",tail,re.I)),None)
  ym=m[4] or (re.search(r"20\d\d",tail).group(0) if re.search(r"20\d\d",tail) else None)
  if not month or not ym:continue
  try:
   a=dt.date(int(ym),MONTHS[month.lower()],int(m[1]));b=dt.date(int(ym),MONTHS[month.lower()],int(m[2]))
   if b<a:continue
   label=f"{a.isoformat()} through {b.isoformat()}"
   if not any(x[2]==label for x in out):out.append((None,None,label,["Calendar dates only: enter clock times and an explicit timezone offset before approval"]))
  except ValueError:continue
 return out
def extract(text,url,title,now=None):
 now=now or utcnow()
 parsed_url=urllib.parse.urlparse(url)
 if parsed_url.scheme!="https" or not parsed_url.hostname:return []
 if not re.search(r"sstv|slow.scan",text,re.I):return []
 found=[s for s in satellites() if s.get("modulation","NFM")=="NFM" and any(re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",text,re.I) for n in [s["name"]]+s.get("aliases",[]))]
 # A bulletin mentioning multiple watch-list birds needs human separation.
 if len(found)!=1:return []
 sat=found[0];freqs={round(float(x.replace(",","."))*1e6) for x in re.findall(r"(\d{3}[.,]\d{1,6})\s*(?:MHz|МГц)",text,re.I)}
 modes=set()
 from decoder_registry import resolve as decode_mode
 for match in re.finditer(r"Robot\s*(?:24|36|72)|PD\s*-?\s*\d{2,3}|Martin\s*M?[1-4]|Scottie\s*(?:S?[1-4]|DX)|SC2[ -](?:60|120|180)|MP\d+(?:-N)?|MR\d+|ML\d+|MC\d+-N|AVT\d+|Pasokon\s*P[357]",text,re.I):
  try:modes.add(decode_mode(match[0])["name"])
  except ValueError:pass
 warnings=[]
 if re.search(r"cancelled|canceled|отмен",text,re.I):warnings.append("Possible cancellation/change notice: review existing events manually")
 if len(freqs)!=1:warnings.append("Frequency missing or ambiguous; standard watch-list frequency proposed for review")
 if len(modes)!=1:warnings.append("Mode missing or ambiguous; standard watch-list mode proposed for review")
 frequency=next(iter(freqs)) if len(freqs)==1 else sat["frequency_hz"]
 mode=next(iter(modes)) if len(modes)==1 else sat["mode"]
 result=[]
 for start,end,label,notes in windows(text):
  if end and parser.isoparse(end)<=now:continue
  if not end:
   dates=re.findall(r"20\d\d-\d\d-\d\d",label)
   if dates and dt.date.fromisoformat(dates[-1])<now.date()-dt.timedelta(days=1):continue
  result.append({"satellite":sat["name"],"norad_id":sat["norad_id"],"start_utc":start,"end_utc":end,"frequency_hz":frequency,"mode":mode,"date_text":label,"warnings":json.dumps(notes+warnings),"evidence":text[:18000],"source_url":url,"source_title":title})
 return result
def stage(c,items):
 count=0
 for item in items:
  # URL-independent dedup across identical reports; changed parameters remain reviewable.
  key=hashlib.sha256(json.dumps([item[k] for k in ("norad_id","date_text","frequency_hz","mode")],ensure_ascii=False).encode()).hexdigest()
  cols=list(item);now=iso(utcnow())
  cur=c.execute("INSERT OR IGNORE INTO event_candidates("+",".join(cols)+",fingerprint,discovered_utc,updated_utc) VALUES("+",".join("?" for _ in range(len(cols)+3))+")",[*item.values(),key,now,now]);count+=cur.rowcount
  row=c.execute("SELECT id FROM event_candidates WHERE fingerprint=?",(key,)).fetchone()
  c.execute("INSERT OR REPLACE INTO candidate_sources VALUES(?,?,?,?,?)",(row["id"],item["source_url"],item["source_title"],item["evidence"],now))
 c.commit();return count
def documents(data,url):
 if b"<rss" in data[:1000] or b"<feed" in data[:1000]:
  root=ET.fromstring(data)
  for item in root.findall(".//item")[:20]:
   title=item.findtext("title","");description=item.findtext("description","");link=item.findtext("link",url)
   soup=BeautifulSoup(description,"html.parser");text=title+" "+soup.get_text(" ",strip=True)
   if re.search("sstv",text,re.I):
    if urllib.parse.urlparse(link).hostname==urllib.parse.urlparse(url).hostname:
     try:
      article=BeautifulSoup(fetch(link),"html.parser");node=article.select_one("article .entry-content, article, main")
      if node:text=title+" "+node.get_text(" ",strip=True)
     except Exception as exc:print("Article fetch:",link,str(exc),flush=True)
    yield title,link,text
 else:
  soup=BeautifulSoup(data,"html.parser")
  for node in soup.select("script,style,nav,footer"):node.decompose()
  # ARISS press releases are separate blog entries. Never combine their dates.
  nodes=soup.select(".blog-post") or [soup.select_one("main,article,#content") or soup]
  for node in nodes:
   title=node.select_one("h1,h2,.blog-title")
   yield title.get_text(" ",strip=True) if title else "SSTV announcements",url,node.get_text(" ",strip=True)
def run():
 c=connection();cache=HOME/"data/discovery-cache";cache.mkdir(exist_ok=True);total=0
 for name,url in SOURCES:
  try:
   data=fetch(url);(cache/(hashlib.sha256(url.encode()).hexdigest()+".html")).write_bytes(data)
   found=[]
   for title,link,text in documents(data,url):found.extend(extract(text,link,title))
   added=stage(c,found);total+=added;outcome="ok";detail=f"{name}: {len(found)} parsed, {added} new pending candidates"
  except Exception as exc:outcome="error";detail=name+": "+str(exc)[:500]
  c.execute("INSERT INTO source_checks(checked_utc,url,outcome,detail) VALUES(?,?,?,?)",(iso(utcnow()),url,outcome,detail));c.commit();print(detail,flush=True)
 c.close();return total
if __name__=="__main__":run()
