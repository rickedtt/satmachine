"""Run a suite at the date of the public orbit snapshot (review/public-orbits.json).

The snapshot ages past the seven-day freshness limit, which must stay strict, so the suites that
use it import this module before the station modules: station.utcnow() then starts at NOW."""
import datetime as dt,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import station
NOW=dt.datetime(2026,12,18,12,tzinfo=dt.timezone.utc);_began=time.monotonic()
station.utcnow=lambda:NOW+dt.timedelta(seconds=time.monotonic()-_began)
