"""Bounded post-recording ham monitor. Runtime files live in the user tmpfs."""
import os, struct, tempfile, time, base64, json, sqlite3, datetime as dt
from pathlib import Path

def ring_path():
    return Path(os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}')) / 'sstv-ham-monitor.pcm'

def publish(path, session, rate, frames, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(struct.pack('<24sIQ',session.encode(),rate,frames))
        temp.write(data[-4*rate:])
    os.replace(temp.name,path)

def read_ring(path, identity, session, cursor, satellite):
    with path.open('rb') as handle:
        key,rate,total=struct.unpack('<24sIQ',handle.read(36))
        if key!=identity.encode() or rate not in (24000,48000):
            return {'state':'waiting'}
        data=handle.read(4*rate)
    first=total-len(data)//2
    reset=session!=identity or not first<=cursor<=total
    start=max(first,total-rate//2) if reset else cursor
    pcm=data[(start-first)*2:(start-first+rate)*2]
    return dict(state='recording',session=identity,cursor=start+len(pcm)//2,
                sample_rate=rate,pcm=base64.b64encode(pcm).decode(),reset=reset,
                satellite=satellite,terrestrial=True,monitor_only=True)

def due(db, now):
    with sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True,timeout=1) as c:
        row=c.execute("""SELECT min(p.record_start_utc) FROM passes p JOIN events e ON e.id=p.event_id
            WHERE e.status='active' AND p.status IN ('scheduled','retry','running')
            AND p.record_end_utc>?""",(now.isoformat().replace('+00:00','Z'),)).fetchone()
    return bool(row[0] and dt.datetime.fromisoformat(row[0].replace('Z','+00:00'))<=now+dt.timedelta(seconds=30))
