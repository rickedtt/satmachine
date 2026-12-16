"""Play only live receiver PCM through the station's default PipeWire sink."""
import base64,json,os,subprocess,time
import datetime as dt
from pathlib import Path
import numpy as np
from audio_monitor import chunk
from station import ROOT,HOME,config

def level_file():
    from platform_support import runtime_dir
    return runtime_dir()/'sstv-speaker-level'

DEFAULT_LEVEL=.7
TARGET_RMS=.3
STARTUP_GRACE=90.  # receiver hand-off: tracker stop + SDR open can take well over 12 s
STALL_GRACE=30.    # brief gaps while the receiver is still running

def level():
    try:return min(1.,max(0.,float(level_file().read_text(encoding="utf-8"))))
    except (OSError,ValueError):return DEFAULT_LEVEL

def render(raw,volume):
    samples=np.frombuffer(raw,dtype='<i2').astype(float)/32768
    if not len(samples):return b''
    samples-=samples.mean()
    rms=float(np.sqrt(np.mean(samples*samples)))
    boost=min(160.,TARGET_RMS/max(.0001,rms))
    return (np.tanh(samples*boost)*32767*volume).astype('<i2').tobytes()

def stereo441(raw,rate,volume):
    """Convert monitor samples only. Preserve duration and duplicate mono to both speakers."""
    mono=np.frombuffer(render(raw,volume),dtype='<i2')
    if rate!=44100 and len(mono):
        positions=np.arange(round(len(mono)*44100/rate))*rate/44100
        mono=np.interp(positions,np.arange(len(mono)),mono).astype('<i2')
    return (np.repeat(mono,2).astype('<f4')/32768).tobytes()

def receiver_active(live_file):
    """True while a fresh live status says the receiver is monitoring or recording."""
    try:
        live=json.loads(Path(live_file).read_text(encoding="utf-8"))
        age=time.time()-dt.datetime.fromisoformat(live['updated_utc'].replace('Z','+00:00')).timestamp()
        return live.get('state') in ('monitoring','recording') and -2<=age<=STALL_GRACE
    except (OSError,ValueError,KeyError,TypeError):
        return False

class AplayPlayer:
    def __init__(self):
        self.proc=subprocess.Popen(['aplay','-q','-D','default','-t','raw','-f','FLOAT_LE',
            '-r','44100','-c','2','--buffer-time=500000'],stdin=subprocess.PIPE)
    def write(self,data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()
    def close(self):
        self.proc.terminate()
        try:self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()

class SoundDevicePlayer:
    """Default output through PortAudio (used on Windows, and where aplay is missing)."""
    def __init__(self):
        import sounddevice
        self.stream=sounddevice.RawOutputStream(samplerate=44100,channels=2,dtype='float32',latency=.3)
        self.stream.start()
    def write(self,data):
        self.stream.write(data)
    def close(self):
        self.stream.stop();self.stream.close()

def open_player():
    from platform_support import IS_WIN
    if IS_WIN or os.environ.get('SSTV_SPEAKER_PLAYER')=='sounddevice':
        try:return SoundDevicePlayer()
        except (ImportError,OSError) as exc:raise RuntimeError('No audio output: '+str(exc)) from exc
    if os.environ.get('SSTV_SPEAKER_PLAYER')=='cliamp':
        from cliamp_output import LocalPlayer
        return LocalPlayer()
    return AplayPlayer()

def play():
    """Follow the receiver for as long as it runs; exit only once it has stopped."""
    live=HOME/'data/live-status.json'
    archive=config()['archive']['root']
    session='';cursor=0;player=None;heard=False;last=time.monotonic()
    try:
        while True:
            data=chunk(live,archive,cursor,session)
            raw=base64.b64decode(data.get('pcm') or '') if data['state']=='recording' else b''
            if data['state']=='recording':
                session,cursor=data['session'],data['cursor']
            if not raw:
                idle=time.monotonic()-last
                if heard and not receiver_active(live):return
                if idle>(STALL_GRACE if heard else STARTUP_GRACE):return
                time.sleep(.04 if data['state']=='recording' else .2)
                continue
            try:
                if player is None:player=open_player()
                player.write(stereo441(raw,data['sample_rate'],level()))
            except (OSError,RuntimeError):
                # Output died (device change, PipeWire restart): reopen on the next chunk.
                if player is not None:
                    try:player.close()
                    except Exception:pass
                player=None;time.sleep(.5);continue
            heard=True;last=time.monotonic()
    finally:
        if player is not None:player.close()

if __name__=='__main__':play()
