"""Cooperative original-audio access lock shared by decoding/redecode and cleanup."""
import contextlib
import platform_support as ps
from pathlib import Path
@contextlib.contextmanager
def audio_lock(archive,exclusive=False):
 target=(Path(archive)/"original.wav").resolve()
 target.parent.mkdir(parents=True,exist_ok=True)
 with (target.parent/".audio-access.lock").open("a",encoding="utf-8") as handle:
  ps.lock(handle,exclusive=exclusive,blocking=not exclusive)
  try:yield
  finally:ps.unlock(handle)
