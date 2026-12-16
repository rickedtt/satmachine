"""Cooperative original-audio access lock shared by decoding/redecode and cleanup."""
import contextlib,fcntl
from pathlib import Path
@contextlib.contextmanager
def audio_lock(archive,exclusive=False):
 target=(Path(archive)/"original.wav").resolve()
 target.parent.mkdir(parents=True,exist_ok=True)
 with (target.parent/".audio-access.lock").open("a") as handle:
  fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB if exclusive else fcntl.LOCK_SH)
  try:yield
  finally:fcntl.flock(handle,fcntl.LOCK_UN)
