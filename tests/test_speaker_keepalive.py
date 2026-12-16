"""Offline tests: station speaker survives a slow receiver hand-off and is audible by default.

FILE-ONLY: chunk(), the clock and the audio player are all fakes. No SDR, audio device,
systemd unit or dashboard is touched and nothing is played. Run from the package root:
    PYTHONPATH=src:vendor/sstv python tests/test_speaker_keepalive.py
"""
import base64,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import station_speaker as speaker

TONE=(np.sin(2*np.pi*800*np.arange(4800)/48000)*8000).astype('<i2').tobytes()
def audio(session='a',cursor=0):return dict(state='recording',session=session,cursor=cursor,sample_rate=48000,pcm=base64.b64encode(TONE).decode())
def empty(session='a'):return dict(state='recording',session=session,cursor=0,sample_rate=48000,pcm='')
WAIT=dict(state='waiting',session='',cursor=0)

class Player:
    def __init__(self,fail_first=0):self.writes=[];self.closed=0;self.fail=fail_first
    def write(self,data):
        if self.fail:self.fail-=1;raise BrokenPipeError()
        self.writes.append(data)
    def close(self):self.closed+=1

class Clock:
    def __init__(self):self.now=0.
    def monotonic(self):return self.now
    def sleep(self,s):self.now+=s
    def time(self):return 0.

def run(script,active=lambda:False,player=None):
    """script: list of chunk() results; each call advances the fake clock by 1 s."""
    clock=Clock();player=player or Player();calls=iter(script);opened=[]
    def fake_chunk(*_):
        clock.now+=1
        return next(calls,WAIT)
    def fake_open():opened.append(1);return player
    with patch.object(speaker,'time',SimpleNamespace(monotonic=clock.monotonic,sleep=clock.sleep,time=clock.time)),\
         patch.object(speaker,'config',return_value={'archive':{'root':'/nonexistent'}}),\
         patch.object(speaker,'chunk',side_effect=fake_chunk),\
         patch.object(speaker,'receiver_active',side_effect=lambda _:active()),\
         patch.object(speaker,'open_player',side_effect=fake_open),\
         patch.object(speaker,'level',return_value=speaker.DEFAULT_LEVEL):
        speaker.play()
    return player,clock,len(opened)

class Keepalive(unittest.TestCase):
    def test_slow_receiver_start_still_plays(self):
        # Old code gave up after 12 s; tracker stop + SDR open can take longer.
        player,_,_=run([WAIT]*30+[audio()])
        self.assertEqual(len(player.writes),1)
    def test_gives_up_if_receiver_never_starts(self):
        player,clock,_=run([])
        self.assertEqual(player.writes,[]);self.assertLess(clock.now,speaker.STARTUP_GRACE+5)
    def test_brief_gap_while_receiver_runs_does_not_exit(self):
        state={'on':True}
        script=[audio(),WAIT,WAIT,empty(),audio(cursor=4800)]
        player,_,_=run(script,active=lambda:state['on'])
        self.assertEqual(len(player.writes),2)
    def test_exits_promptly_when_receiver_stops(self):
        player,clock,_=run([audio()],active=lambda:False)
        self.assertEqual(len(player.writes),1);self.assertLess(clock.now,5);self.assertEqual(player.closed,1)
    def test_new_session_keeps_playing(self):
        player,_,opened=run([audio('a'),audio('b')],active=lambda:False)
        self.assertEqual(len(player.writes),2);self.assertEqual(opened,1)
    def test_output_failure_reopens_player(self):
        player,_,opened=run([audio(),audio(cursor=4800)],player=Player(fail_first=1))
        self.assertEqual(len(player.writes),1);self.assertEqual(opened,2)

class Loudness(unittest.TestCase):
    def test_default_level_is_clearly_audible(self):
        out=np.frombuffer(speaker.stereo441(TONE,48000,speaker.DEFAULT_LEVEL),dtype='<f4')
        self.assertGreater(np.abs(out).max(),.2)      # old default peaked near .04
        self.assertLessEqual(np.abs(out).max(),1.)
    def test_level_file_missing_uses_default(self):
        with patch.object(speaker,'level_file',return_value=Path('/nonexistent/level')):
            self.assertEqual(speaker.level(),speaker.DEFAULT_LEVEL)

if __name__=="__main__":unittest.main(verbosity=2)
