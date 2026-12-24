"""Build hook: copy the station engine (src/), program data and vendored decoders into
satmachine/_root/ so an installed package has the same layout as a source checkout."""
import shutil
from pathlib import Path
from setuptools import setup
from setuptools.command.build_py import build_py

HERE=Path(__file__).resolve().parent
PARTS=["src","config","static","vendor/sstv/sstv","vendor/sstv/LICENSE","vendor/open-sstv-rx/src","vendor/open-sstv-rx/LICENSE",
       "vendor/slowrx-0.9.0/LICENSE","vendor/slowrx-0.9.0/NOTICE.md","LICENSE"]
SKIP=shutil.ignore_patterns("__pycache__","*.pyc","station.toml","mail.toml","*.bak")

class BuildWithRoot(build_py):
    def run(self):
        super().run()
        target=Path(self.build_lib)/"satmachine/_root"
        for part in PARTS:
            src=HERE/part;dst=target/part
            if src.is_dir():shutil.copytree(src,dst,dirs_exist_ok=True,ignore=SKIP)
            elif not src.exists():raise SystemExit(f"{part} is missing: a package built without it would not start (see MANIFEST.in)")
            else:dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)

setup(cmdclass={"build_py":BuildWithRoot})
