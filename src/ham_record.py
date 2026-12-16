"""Manual ham audio is archived only on an explicit, session-bound request."""
import json, os, shutil, wave, tempfile
from pathlib import Path

def control_path():
    from platform_support import runtime_dir
    return runtime_dir() / 'sstv-ham-record.json'

def request(live, session, enabled, now, path=None):
    from datetime import datetime
    if type(enabled) is not bool or not session or session!=live.get('ham_session'):
        raise ValueError('Select the current ham session')
    if not live.get('terrestrial') or live.get('state') not in ('monitoring','recording'):
        raise ValueError('Manual recording is available only during ham reception')
    age=(now-datetime.fromisoformat(live['updated_utc'].replace('Z','+00:00'))).total_seconds()
    if not -2<=age<=5:
        raise ValueError('Ham session has ended')
    path=path or control_path()
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(dict(session=session,enabled=enabled),f)
    os.replace(f.name,path)

def wanted(session,path=None):
    try:
        cmd=json.loads((path or control_path()).read_text(encoding="utf-8"))
        return cmd['session']==session and cmd['enabled'] is True
    except (OSError,ValueError,KeyError,TypeError):
        return False

class Recorder:
    def __init__(self,root,name,metadata,rate,save):
        self.root,self.name,self.meta,self.rate,self.save=root,name,metadata,rate,save
        self.wav=None
        self.error=''
        self.folder=None

    def switch(self,on,now):
        if not on:
            self.finish(now)
            self.error=''
            return
        if self.error:return
        try:
            if shutil.disk_usage(self.root).free<2*1024**3+10*self.rate*2:
                self.error='Recording off · preserving satellite storage reserve'
                self.finish(now)
                return
            if self.wav:return
            folder=self.root/now.strftime('%Y-%m-%d')/(self.name+'_'+now.strftime('%Y%m%dT%H%M%S%fZ'))
            (folder/'images').mkdir(parents=True,exist_ok=False)
            self.folder=folder
            self.frames=0
            self.manifest=dict(self.meta,state='recording',archive=str(folder),actual_start_utc=now.isoformat(),errors=[])
            self.wav=wave.open(str(folder/'original.wav'),'wb')
            self.wav.setparams((1,2,self.rate,0,'NONE','not compressed'))
            self.heartbeat(now)
        except OSError as exc:
            self.error='Recording unavailable · '+type(exc).__name__
            self.finish(now)

    def write(self,raw):
        if self.wav:
            self.wav.writeframes(raw)
            self.frames+=len(raw)//2

    def heartbeat(self,now):
        if self.wav:
            self.manifest.update(heartbeat_utc=now.isoformat(),audio_frames=self.frames)
            self.save(self.folder/'manifest.json',self.manifest)

    def finish(self,now):
        if not self.wav:return
        wav,self.wav=self.wav,None
        wav.close()
        self.manifest.update(state='partial' if self.error else 'recorded',actual_end_utc=now.isoformat(),
                             audio_frames=self.frames,audio_duration_seconds=self.frames/self.rate,
                             errors=[self.error] if self.error else [])
        self.save(self.folder/'manifest.json',self.manifest)
        self.folder=None
