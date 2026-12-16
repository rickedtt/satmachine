"""SATMACHINE desktop program: receive-only satellite SSTV ground station.

Importing this package puts the station engine (the `src/` modules) and the vendored
decoders on sys.path for a source checkout, a pip/pipx install and the frozen Windows build.
"""
import os,sys
from pathlib import Path

__version__="0.3.2"

def _root():
    here=Path(__file__).resolve().parent
    candidates=[here/"_root",here.parent]
    if getattr(sys,"frozen",False):candidates.insert(0,Path(getattr(sys,"_MEIPASS",here))/"satmachine")
    for place in candidates:
        if (place/"src/station.py").exists() or (place/"config/presets.json").exists():return place
    return here.parent

ROOT=_root()
os.environ.setdefault("SATMACHINE_ROOT",str(ROOT))
for _p in ("vendor/open-sstv-rx/src","vendor/sstv","src"):
    _path=str(ROOT/_p)
    if (ROOT/_p).exists() and _path not in sys.path:sys.path.insert(0,_path)
