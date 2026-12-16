"""Local CLIamp output for the live receiver only. No audio files or external listeners."""
import os,secrets,subprocess,tempfile,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def isolated_environment(runtime,private):
    env=dict(os.environ,HOME=private,XDG_CONFIG_HOME=private,XDG_CACHE_HOME=private,
             XDG_DATA_HOME=private,XDG_STATE_HOME=private,XDG_RUNTIME_DIR=private,
             PIPEWIRE_RUNTIME_DIR=runtime,PULSE_SERVER='unix:'+runtime+'/pulse/native')
    return env

class LocalPlayer:
    def __init__(self):
        runtime=os.environ['XDG_RUNTIME_DIR']
        self.temp=tempfile.TemporaryDirectory(dir=runtime)
        private=self.temp.name
        for name in ('pipewire-0','pulse'):
            (Path(private)/name).symlink_to(Path(runtime)/name)
        route='/'+secrets.token_hex(24)+'.mp3'
        self.connected=threading.Event()
        self.failed=threading.Event()
        self.encoder=subprocess.Popen(['ffmpeg','-nostdin','-loglevel','error','-f','f32le','-ar','44100',
            '-ac','2','-i','pipe:0','-codec:a','libmp3lame','-b:a','160k','-flush_packets','1',
            '-f','mp3','pipe:1'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_HEAD(self):
                if self.path!=route:
                    self.send_error(404)
                    return False
                self.send_response(200)
                self.send_header('Content-Type','audio/mpeg')
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                return True
            def do_GET(self):
                if not self.do_HEAD():return
                owner.connected.set()
                try:
                    while block:=owner.encoder.stdout.read1(4096):
                        self.wfile.write(block)
                except OSError:pass
                finally:owner.failed.set()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        url='http://127.0.0.1:'+str(self.server.server_port)+route
        self.client=subprocess.Popen(['cliamp','--daemon','--auto-play','--low-power',url],
            cwd=private,env=isolated_environment(runtime,private),stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if not self.connected.wait(6):
            self.close()
            raise RuntimeError('CLIamp did not open the local receiver stream')
    def write(self,data):
        if self.failed.is_set() or self.client.poll() is not None:
            raise RuntimeError('CLIamp disconnected')
        self.encoder.stdin.write(data)
        self.encoder.stdin.flush()
    def close(self):
        self.server.shutdown()
        self.server.server_close()
        for proc in (self.client,self.encoder):
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=2)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
        self.temp.cleanup()
