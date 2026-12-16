"""Read-only, bounded PCM snapshots of the current pass. No receiver/audio device access."""
import base64
import datetime as dt
import hashlib
import json
import wave
from pathlib import Path

def chunk(live_file, archive_root, cursor=0, session="", now=None):
    cursor=int(cursor)
    if cursor<0 or cursor>2**53:raise ValueError("Invalid audio cursor")
    now=now or dt.datetime.now(dt.timezone.utc)
    try:
        live=json.loads(Path(live_file).read_text())
        age=(now-dt.datetime.fromisoformat(live["updated_utc"].replace("Z","+00:00"))).total_seconds()
        if live.get("state")!="recording" or not -2<=age<=10:
            return {"state":"waiting","session":"","cursor":0}
        root=Path(archive_root).resolve()
        archive=Path(live["archive"]).resolve()
        if root not in archive.parents:raise ValueError("Archive outside recording root")
        audio=archive/"original.wav"
        if audio.is_symlink() or audio.resolve().parent!=archive:raise ValueError("Invalid audio source")
        identity=hashlib.sha256((str(archive)+str(live.get("actual_start_utc",""))).encode()).hexdigest()[:24]
        with wave.open(str(audio),"rb") as wav:
            rate=wav.getframerate()
            if wav.getnchannels()!=1 or wav.getsampwidth()!=2 or not 8000<=rate<=96000:
                raise ValueError("Unsupported recording format")
            total=wav.getnframes()
            # Join near live time; drop backlog rather than increasing latency/memory.
            reset=session!=identity or cursor>total or total-cursor>rate*2
            start=max(0,total-rate//2) if reset else cursor
            wav.setpos(start)
            pcm=wav.readframes(min(rate,total-start))
        return {"state":"recording","session":identity,"cursor":start+len(pcm)//2,
                "sample_rate":rate,"pcm":base64.b64encode(pcm).decode(),
                "reset":reset,"satellite":live.get("satellite","Pass")}
    except (FileNotFoundError,KeyError,json.JSONDecodeError,wave.Error,EOFError):
        return {"state":"waiting","session":"","cursor":0}
