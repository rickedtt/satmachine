"""Create a sanitized, explicit-allowlist review export without touching running services."""
from pathlib import Path
import datetime as dt,json,shutil,sqlite3,zipfile,hashlib,re,subprocess,importlib.metadata as metadata,sys,os
ROOT=Path(__file__).resolve().parents[1]
stamp=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
DEST=ROOT/"exports"/("claude-review-"+stamp);DEST.mkdir(parents=True)
changes=[]
live_hashes={}
def clean(text,name):
 replacements={"operator@example.invalid":"operator@example.invalid","0.0":"[latitude omitted]" if name.endswith(".md") else "0.0","0.0":"[longitude omitted]" if name.endswith(".md") else "0.0","[device identifier omitted]":"[device identifier omitted]"}
 for old,new in replacements.items():
  if old in text:text=text.replace(old,new);changes.append({"file":name,"redaction":"operator contact/location/device identity"})
 return text
def put(name,data,text=False):
 path=DEST/name;path.parent.mkdir(parents=True,exist_ok=True)
 if text:path.write_text(clean(data,name),encoding="utf-8")
 else:path.write_bytes(data)
def copy(path,name=None):
 if path.is_symlink():raise RuntimeError("Refusing symlink: "+str(path))
 name=name or str(path.relative_to(ROOT))
 if name.startswith(("src/","static/","bin/","tools/")):live_hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
 if path.suffix in (".py",".js",".cjs",".md",".toml",".json",".txt",".lock",".sql",".service",".timer",".sh",".conf") or path.name in ("LICENSE","NOTICE.md","COPYING","Cargo.lock"):
  put(name,path.read_text(encoding="utf-8"),True)
 else:put(name,path.read_bytes())
for p in sorted((ROOT/"src").glob("*.py")):copy(p)
for p in sorted((ROOT/"static").rglob("*")):
 if p.is_file() and p.suffix in (".js",".json"):copy(p)
for name in ["README.md","OPERATIONS.md","requirements-features.txt","config/presets.json","config/decoder-modes.json","config/decoder-fonts.conf","bin/satstation","bin/setup-email","bin/receive-hf-test.py","bin/receive-ht-test.py","tools/decoder-bridge/Cargo.toml","tools/decoder-bridge/Cargo.lock","tools/decoder-bridge/src/main.rs","tools/package_review.py"]:
 p=ROOT/name
 if p.exists():copy(p)
for p in sorted((ROOT/"tests").glob("*")):
 if p.is_file() and p.suffix in (".py",".cjs"):copy(p)
# Public parsing fixtures only; no authenticated pages or browser profiles.
for name in ["ariss.txt","r4uab-article.html"]:
 p=ROOT/"tests/discovery-live"/name
 if p.exists():put("tests/discovery-live/"+name,p.read_text(encoding="utf-8"),True)
logs=["compact-menu-results.log","expanded-browser-results-final.log","expanded-decoder-results-final.log","extended-header-results-final.log","drm-integration-results-final.log","manual-listen-results.log","orbit-update-tests.log","expanded-reliability-final.log","expanded-features-final.log","expanded-discovery-final.log","continuous-recording-final.log","automatic-launch-features.log","pd120-results-final.log","pd120-multi-results.log","robot-fm-feature-results.log","robot-preview-feature-results.log"]
for name in logs:
 p=ROOT/"tests"/name
 if p.exists():put("evidence/"+name,p.read_text(encoding="utf-8"),True)
p=ROOT/"tests/qsstv-mode-validation/results-final.json"
if p.exists():copy(p,"evidence/qsstv-mode-results.json")
p=ROOT/"tests/SATMACHINE_Compact_Dashboard.png"
if p.exists():copy(p,"review/dashboard.png")
# Source-only third-party dependencies with attribution. No executable bundles/caches.
for dirname in ["vendor/sstv","vendor/slowrx-0.9.0","vendor/open-sstv-rx"]:
 for p in sorted((ROOT/dirname).rglob("*")):
  if not p.is_file() or p.is_symlink():continue
  if any(part in (".git","__pycache__","target","sstv.egg-info") for part in p.parts):continue
  if p.suffix in (".py",".rs",".toml",".md",".txt",".lock") or p.name in ("LICENSE","COPYING"):
   copy(p)
units=Path("/home/kn4ewt/.config/systemd/user")
for p in sorted(units.glob("satellite-sstv*")):
 if p.is_file() and p.suffix in (".service",".timer"):put("systemd/"+p.name,p.read_text(encoding="utf-8"),True)
example='''# REVIEW EXAMPLE ONLY — not the live station location.
[station]
latitude=0.0
longitude=0.0
elevation_m=0.0
location_configured=false
timezone="America/Chicago"
radio_horizon_degrees=0.0
[receiver]
shared_stream=true
continuous_norad_id=57172
device_serial="REVIEW_NO_DEVICE"
gain_mode="auto"
gain_db=28.0
ppm=0
iq_sample_rate=240000
audio_sample_rate=48000
minimum_free_gib=2.0
[archive]
root="REVIEW_ARCHIVE_NOT_CONFIGURED"
latest="REVIEW_LATEST_NOT_CONFIGURED"
[[satellites]]
name="UMKA-1"
aliases=["UMKA 1","RS40S"]
norad_id=57172
frequency_hz=437625000
modulation="NFM"
sstv_mode="Robot 36"
[[satellites]]
name="ISS"
aliases=["ARISS","ZARYA"]
norad_id=25544
frequency_hz=145800000
modulation="NFM"
sstv_mode="PD120"
'''
put("config/station.toml",example,True);put("config/station.example.toml",example,True)
mail='''# Disabled review template. No production SMTP settings or credential supplied.
enabled=false
sender="operator@example.invalid"
recipient="operator@example.invalid"
host="smtp.gmail.com"
port=465
password_file="REVIEW_NO_CREDENTIAL"
'''
put("config/mail.toml",mail,True);put("config/mail.example.toml",mail,True)
# Read-only schema and public orbital elements; never copy the live database.
c=sqlite3.connect("file:"+str(ROOT/"data/station.sqlite3")+"?mode=ro",uri=True);c.row_factory=sqlite3.Row
schemas=[r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY name")]
put("review/schema.sql",";\n".join(schemas)+";\n",True)
orbits=[dict(r) for r in c.execute("SELECT norad_id,name,line1,line2,fetched_utc,source_url FROM tle ORDER BY norad_id")]
put("review/public-orbits.json",json.dumps(orbits,indent=2),True)
nextpass=c.execute("SELECT e.satellite,p.aos_utc,p.los_utc,p.status FROM passes p JOIN events e ON p.event_id=e.id WHERE e.status='active' AND p.status IN ('scheduled','running','retry') AND p.record_end_utc>? ORDER BY p.aos_utc LIMIT 1",(dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00","Z"),)).fetchone()
running=c.execute("SELECT count(*) FROM passes WHERE status='running'").fetchone()[0];c.close()
put("review/STATION_SNAPSHOT.json",json.dumps({"captured_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"running_pass_count":running,"next_pass":dict(nextpass) if nextpass else None,"note":"Read-only packaging snapshot. No services restarted; not a readiness guarantee."},indent=2),True)
versions=sorted({(d.metadata.get("Name","unknown"),d.version) for d in metadata.distributions()})
put("review/python-installed-versions.txt","\n".join(f"{n}=={v}" for n,v in versions)+"\n",True)
for name in ["CLAUDE_REVIEW_PROMPT.md","START_HERE.md","TESTING.md","ARCHITECTURE.md"]:
 content=(ROOT/"review-handoff"/name).read_text(encoding="utf-8")
 put(name if name!="ARCHITECTURE.md" else "review/ARCHITECTURE.md",content,True)
put("review/init_offline_fixture.py",(ROOT/"review-handoff/init_offline_fixture.py").read_text(encoding="utf-8"),True)
put("review/SOURCE_HASHES.json",json.dumps(live_hashes,indent=2),True)
put("review/REDACTIONS.json",json.dumps({"changes":changes,"omitted":["Live SQLite databases and mail outbox","All original pass audio, IQ and received image archives","Credential files, live mail.toml and Desktop Commander launcher","Browser profiles, cookies, tokens and browser logs/HTML","Private station coordinates and receiver serial","Virtual environment, compiled binaries, AppImage extraction and Rust toolchains/build caches","Backups and arbitrary runtime data"],"note":"Only exported copies were sanitized. Live files were not altered."},indent=2),True)
# Validate included code syntax without executing it.
import ast
for p in DEST.rglob("*.py"):ast.parse(p.read_text(encoding="utf-8"),filename=str(p))
# Content inspection is confined to explicit allowlist copies, never the credential store.
for p in DEST.rglob("*"):
 if not p.is_file():continue
 if p.suffix in (".png",):continue
 text=p.read_text(errors="replace",encoding="utf-8")
 for marker in ("operator@example.invalid","0.0","0.0","[device identifier omitted]"):
  if marker in text:raise RuntimeError("Private marker remained in export: "+str(p.relative_to(DEST)))
 if re.search(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",text):raise RuntimeError("Private-key material in export")
names=[str(p.relative_to(DEST)) for p in DEST.rglob("*") if p.is_file()]
if any(n.startswith(("archive/","data/","latest/","backups/")) or n.endswith((".wav",".mp3",".ogg",".sqlite3",".db",".pyc")) for n in names):raise RuntimeError("Excluded payload entered export")
manifest={str(p.relative_to(DEST)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(DEST.rglob("*")) if p.is_file()}
put("MANIFEST.sha256","".join(v+"  "+k+"\n" for k,v in manifest.items()),True)
archive=ROOT/"exports"/"SATMACHINE_Claude_Code_Review.zip"
# Never overwrite an earlier export.
if archive.exists():archive=archive.with_name("SATMACHINE_Claude_Code_Review_"+stamp+".zip")
with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
 for p in sorted(DEST.rglob("*")):
  if p.is_file():z.write(p,arcname="Satellite-SSTV-Review/"+str(p.relative_to(DEST)))
with zipfile.ZipFile(archive) as z:
 assert z.testzip() is None
 for item in z.namelist():
  if ".." in Path(item).parts or item.startswith("/"):raise RuntimeError("Unsafe archive path")
digest=hashlib.sha256(archive.read_bytes()).hexdigest()
receipt={"archive":str(archive),"bytes":archive.stat().st_size,"sha256":digest,"files":len(manifest)+1,"staging":str(DEST),"private_data_check":"passed","code_syntax_check":"passed","zip_crc_check":"passed"}
(archive.with_suffix(".receipt.json")).write_text(json.dumps(receipt,indent=2),encoding="utf-8")
print(json.dumps(receipt),flush=True)
