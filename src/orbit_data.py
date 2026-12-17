"""Validated orbit downloads with independent public sources; no control of radios."""
import datetime as dt,json,urllib.parse,urllib.request,time
from pathlib import Path
from skyfield.api import EarthSatellite,load
from station import ROOT,HOME,utcnow
CACHE={};FAILED={}
# CelesTrak blocks addresses that download too often. One refresh asks CelesTrak once, for its
# whole amateur group, and AMSAT once; only satellites missing from both are asked for one by
# one (SatNOGS first). A host that fails once is not asked again in the same refresh.
CELESTRAK_GROUP="https://celestrak.org/NORAD/elements/gp.php?GROUP=amateur&FORMAT=tle"
AMSAT_BARE="https://www.amsat.org/tle/current/nasabare.txt"
def download(url):
 if url in CACHE:return CACHE[url]
 host=urllib.parse.urlparse(url).hostname
 if host in FAILED:raise OSError(f"{host} already failed in this refresh: {FAILED[host]}")
 try:
  with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"SATMACHINE (receive-only; daily orbit refresh)"}),timeout=15) as response:
   data=response.read(2_000_001)
 except Exception as exc:
  FAILED[host]=type(exc).__name__+" "+str(exc)[:80];raise
 if len(data)>2_000_000:raise ValueError("Orbital source too large")
 CACHE[url]=data
 return data
def validate(norad,name,line1,line2):
 for line in (line1,line2):
  if len(line)!=69:raise ValueError("TLE must have 69 columns")
  if int(line[2:7])!=norad:raise ValueError("NORAD mismatch")
  checksum=(sum(int(c) for c in line[:68] if c.isdigit())+line[:68].count("-"))%10
  if checksum!=int(line[68]):raise ValueError("Invalid TLE checksum")
 if not line1.startswith("1 ") or not line2.startswith("2 "):raise ValueError("Invalid TLE line numbers")
 sat=EarthSatellite(line1,line2,name,load.timescale(builtin=True))
 if abs((utcnow()-sat.epoch.utc_datetime()).total_seconds())>7*86400:raise ValueError("Orbital epoch older than seven-day limit")
 return name.removeprefix("0 "),line1,line2
def fetch(norad):
 sources=[CELESTRAK_GROUP,AMSAT_BARE,f"https://db.satnogs.org/api/tle/?norad_cat_id={norad}",f"https://celestrak.org/NORAD/elements/gp.php?CATNR={norad}&FORMAT=TLE"];errors=[]
 for url in sources:
  try:
   data=download(url)
   if "api/tle/" in url:
    rows=json.loads(data);row=next(r for r in rows if int(r["norad_cat_id"])==norad);values=validate(norad,row["tle0"],row["tle1"],row["tle2"])
   else:
    lines=[line.rstrip() for line in data.decode().splitlines() if line.strip()]
    index=next(i for i,l in enumerate(lines) if l.startswith("1 ") and l[2:7].strip().isdigit() and int(l[2:7])==norad)
    values=validate(norad,lines[index-1] if index else str(norad),lines[index],lines[index+1])
   cache=HOME/"data/orbit-sources";cache.mkdir(exist_ok=True)
   (cache/(str(norad)+".json")).write_text(json.dumps({"norad_id":norad,"source_url":url,"checked_utc":utcnow().isoformat(),"name":values[0],"line1":values[1],"line2":values[2]},indent=2),encoding="utf-8")
   return *values,url
  except Exception as exc:errors.append(url+": "+type(exc).__name__+" "+str(exc)[:120])
 raise RuntimeError("; ".join(errors))
