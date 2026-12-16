"""Satellite WAV preference and transient decoder input. Never removes archived audio."""
import hashlib,json,os,shutil,tempfile,wave
from pathlib import Path

def saving(root):
    try:
        return json.loads((root/'data/save-pass-audio.json').read_text(encoding="utf-8"))['enabled'] is not False
    except FileNotFoundError:
        return True

def set_saving(root,enabled):
    if type(enabled) is not bool:
        raise ValueError('Expected a recording switch value')
    with tempfile.NamedTemporaryFile(mode='w',dir=root/'data',delete=False) as f:
        json.dump(dict(enabled=enabled),f)
    os.replace(f.name,root/'data/save-pass-audio.json')

def runtime():
    from platform_support import runtime_dir
    return runtime_dir()

def source(archive,manifest):
    if manifest.get('save_pass_audio') is not False:
        return archive/'original.wav'
    key=hashlib.sha256(os.fsencode(archive.resolve())).hexdigest()
    return runtime()/('satellite-decode-'+key+'.pcm.wav')

def check_capacity(archive_root,needed,reserve,save):
    if save:
        if shutil.disk_usage(archive_root).free<reserve+needed:
            raise RuntimeError('Insufficient capacity for full recording plus reserve')
    elif shutil.disk_usage(runtime()).free<needed+32*1024**2 or shutil.disk_usage(archive_root).free<128*1024**2:
        raise RuntimeError('Insufficient temporary memory or image storage')

def release(archive,m):
    if m.get('save_pass_audio') is not False or m.get('state') not in ('recorded','partial','failed'):
        return
    path=source(archive,m)
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink!=1:
        return
    state=json.loads((archive/'decode-state.json').read_text(encoding="utf-8"))
    with wave.open(str(path),'rb') as wav:
        duration=wav.getnframes()/wav.getframerate()
    if state.get('finished_duration_seconds')==duration and not state.get('last_error'):
        path.unlink()
