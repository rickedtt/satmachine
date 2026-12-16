"""Play only live receiver PCM through the station's default PipeWire sink."""
import base64,json,os,subprocess,time
from pathlib import Path
import numpy as np
from audio_monitor import chunk
from station import ROOT,config

def level_file():
    return Path(os.environ['XDG_RUNTIME_DIR'])/'sstv-speaker-level'

def level():
    try:return min(1.,max(0.,float(level_file().read_text())))
    except (OSError,ValueError):return .25

def render(raw,volume):
    samples=np.frombuffer(raw,dtype='<i2').astype(float)/32768
    if not len(samples):return b''
    samples-=samples.mean()
    rms=float(np.sqrt(np.mean(samples*samples)))
    boost=min(160.,.12/max(.0001,rms))
    return (np.tanh(samples*boost)*32767*volume).astype('<i2').tobytes()

def stereo441(raw,rate,volume):
    """Convert monitor samples only. Preserve duration and duplicate mono to both speakers."""
    mono=np.frombuffer(render(raw,volume),dtype='<i2')
    if rate!=44100 and len(mono):
        positions=np.arange(round(len(mono)*44100/rate))*rate/44100
        mono=np.interp(positions,np.arange(len(mono)),mono).astype('<i2')
    return (np.repeat(mono,2).astype('<f4')/32768).tobytes()

def play():
    live=ROOT/'data/live-status.json'
    archive=config()['archive']['root']
    session='';cursor=0;player=None;last=time.monotonic()
    use_cliamp=os.environ.get('SSTV_SPEAKER_PLAYER')=='cliamp'
    try:
        while True:
            data=chunk(live,archive,cursor,session)
            if data['state']!='recording':
                if session or time.monotonic()-last>12:return
                time.sleep(.2)
                continue
            if session and data['session']!=session:return
            session,cursor=data['session'],data['cursor']
            raw=base64.b64decode(data['pcm'])
            if not raw:
                if time.monotonic()-last>5:return
                time.sleep(.04)
                continue
            if use_cliamp:
                from cliamp_output import LocalPlayer
                if player is None:player=LocalPlayer()
                player.write(stereo441(raw,data['sample_rate'],level()))
                last=time.monotonic()
                continue
            if player is None:
                player=subprocess.Popen(['aplay','-q','-D','default','-t','raw','-f','FLOAT_LE',
                    '-r','44100','-c','2','--buffer-time=500000'],stdin=subprocess.PIPE)
            player.stdin.write(stereo441(raw,data['sample_rate'],level()))
            player.stdin.flush()
            last=time.monotonic()
    finally:
        if player is not None and use_cliamp:player.close()
        elif player is not None:
            player.terminate()
            try:player.wait(timeout=2)
            except subprocess.TimeoutExpired:player.kill();player.wait()

if __name__=='__main__':play()
