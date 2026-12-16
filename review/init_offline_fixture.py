"""Initialize a disposable offline review fixture. Never connect to a radio or SMTP."""
from pathlib import Path
import sqlite3,json,sys
ROOT=Path(__file__).resolve().parents[1]
if ROOT==Path("/home/kn4ewt/Satellite-SSTV") or not (ROOT/"review/public-orbits.json").exists():
 raise SystemExit("Refusing production or incomplete review directory")
DB=ROOT/"data/station.sqlite3"
if DB.exists():raise SystemExit("Refusing to overwrite an existing database")
config=ROOT/"config/station.toml"
if not config.exists():config.write_text((ROOT/"config/station.example.toml").read_text(encoding="utf-8"),encoding="utf-8")
text=config.read_text(encoding="utf-8")
if "location_configured=false" not in text:raise SystemExit("Refusing to replace an enabled station configuration")
(ROOT/"data/tle").mkdir(parents=True);(ROOT/"archive").mkdir();(ROOT/"latest").mkdir()
text=text.replace("location_configured=false","location_configured=true").replace('root="REVIEW_ARCHIVE_NOT_CONFIGURED"','root='+json.dumps(str(ROOT/"archive"))).replace('latest="REVIEW_LATEST_NOT_CONFIGURED"','latest='+json.dumps(str(ROOT/"latest")))
config.write_text(text,encoding="utf-8")
c=sqlite3.connect(DB);c.executescript((ROOT/"review/schema.sql").read_text(encoding="utf-8"))
for row in json.loads((ROOT/"review/public-orbits.json").read_text(encoding="utf-8")):
 c.execute("INSERT INTO tle(norad_id,name,line1,line2,fetched_utc,source_url) VALUES(?,?,?,?,?,?)",tuple(row[k] for k in ["norad_id","name","line1","line2","fetched_utc","source_url"]))
for a,b in [("2026-12-15T06:00:00Z","2026-12-17T06:00:00Z"),("2026-12-19T06:00:00Z","2026-12-21T06:00:00Z")]:
 c.execute("INSERT INTO events(satellite,norad_id,start_utc,end_utc,frequency_hz,sstv_mode,source_url,source_title,source_checked_utc,notes) VALUES(?,?,?,?,?,?,?,?,?,?)",("UMKA-1",57172,a,b,437625000,"Robot 36","https://example.invalid/review-fixture","Synthetic schedule fixture","2026-12-16T00:00:00Z","Offline test fixture; dates with provisional Central boundaries"))
c.commit();c.close()
print("Disposable offline fixture initialized; no hardware/services/network accessed.")
