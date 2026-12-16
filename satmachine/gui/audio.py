"""Listen on this computer: plays live receiver audio through sounddevice (aplay as fallback).

It reads the same bounded PCM snapshots as the web page's "Listen to pass"; it never opens
the radio or a microphone.
"""
import base64,shutil,subprocess,threading,time

class LivePlayer:
    def __init__(self,volume=.5):
        self.volume=volume;self.stop_event=threading.Event();self.thread=None;self.status="Sound off"
    @property
    def playing(self):return bool(self.thread and self.thread.is_alive())
    def start(self):
        if self.playing:return
        self.stop_event.clear();self.thread=threading.Thread(target=self.run,name="live-audio",daemon=True);self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=3)
        self.status="Sound off"
    def _open(self):
        try:
            import sounddevice
            stream=sounddevice.RawOutputStream(samplerate=44100,channels=2,dtype="float32",latency=.3);stream.start()
            return stream.write,lambda:(stream.stop(),stream.close())
        except Exception:
            if not shutil.which("aplay"):raise
            proc=subprocess.Popen(["aplay","-q","-t","raw","-f","FLOAT_LE","-r","44100","-c","2"],stdin=subprocess.PIPE)
            return (lambda b:(proc.stdin.write(b),proc.stdin.flush())),(lambda:(proc.terminate(),proc.wait()))
    def run(self):
        import control
        from station_speaker import stereo441
        session="";cursor=0;write=close=None
        try:
            while not self.stop_event.is_set():
                data=control.audio_chunk(cursor,session)
                if data.get("state")!="recording":
                    self.status="Waiting for a pass or ham listening";time.sleep(.5);continue
                session,cursor=data["session"],data["cursor"];raw=base64.b64decode(data.get("pcm") or "")
                if not raw:time.sleep(.05);continue
                if write is None:write,close=self._open()
                self.status="Playing "+str(data.get("satellite",""))
                write(stereo441(raw,data["sample_rate"],self.volume))
        except Exception as exc:
            self.status="Audio output failed: "+type(exc).__name__
        finally:
            if close:
                try:close()
                except Exception:pass
