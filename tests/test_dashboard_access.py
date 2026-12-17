"""Offline checks of who may read the dashboard control token and send controls.

Request fakes only: the handler is called directly with fake headers and a fake client
address. No socket is opened, port 8765 is never contacted and no engine command runs.
    PYTHONPATH=src:vendor/sstv python tests/test_dashboard_access.py
"""
import email.message,io,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import dashboard

LOCAL={"Host":"127.0.0.1:8765"}
HOSTILE=(
    ("remote client",{}, "192.168.1.50"),
    ("remote client, localhost Host",{"Host":"localhost:8765"},"10.0.0.7"),
    ("IPv6 client",{},"::1"),
    ("foreign Host (DNS rebinding)",{"Host":"evil.example:8765"},"127.0.0.1"),
    ("hostile Origin",{"Origin":"https://evil.example"},"127.0.0.1"),
    ("null Origin",{"Origin":"null"},"127.0.0.1"),
    ("empty Origin",{"Origin":""},"127.0.0.1"),
    ("other local port Origin",{"Origin":"http://127.0.0.1:8080"},"127.0.0.1"),
    ("https Origin",{"Origin":"https://127.0.0.1:8765"},"127.0.0.1"),
    ("hostile Referer",{"Referer":"https://evil.example/page"},"127.0.0.1"),
    ("lookalike Referer",{"Referer":"http://127.0.0.1:8765.evil.example/"},"127.0.0.1"),
    ("userinfo Referer",{"Referer":"http://127.0.0.1:8765@evil.example/"},"127.0.0.1"),
    ("empty Referer",{"Referer":""},"127.0.0.1"),
    ("cross-site fetch",{"Sec-Fetch-Site":"cross-site"},"127.0.0.1"),
    ("same-site fetch",{"Sec-Fetch-Site":"same-site"},"127.0.0.1"),
)
ALLOWED=(
    ("no browser headers",{}),
    ("localhost Host",{"Host":"localhost:8765"}),
    ("dashboard Origin",{"Origin":"http://127.0.0.1:8765"}),
    ("localhost Origin",{"Host":"localhost:8765","Origin":"http://localhost:8765"}),
    ("dashboard Referer",{"Referer":"http://127.0.0.1:8765/"}),
    ("same-origin fetch",{"Sec-Fetch-Site":"same-origin","Referer":"http://localhost:8765/?x=1"}),
    ("typed URL",{"Sec-Fetch-Site":"none"}),
)

def headers(values):
    msg=email.message.Message()            # case-insensitive, like the real request headers
    for k,v in values.items():msg[k]=v
    return msg

def call(method,path,extra=None,client="127.0.0.1",body=b"{}",token=True):
    h=dashboard.Handler.__new__(dashboard.Handler);h.path=path;h.client_address=(client,40000)
    values=dict(LOCAL)
    if token:values["X-Station-Token"]=dashboard.CONTROL_TOKEN
    values.update(extra or {});values["Content-Length"]=str(len(body))
    h.headers=headers(values);h.rfile=io.BytesIO(body)
    out=[];h.send_bytes=lambda data,kind,status=200,**kw:out.append((status,data))
    with patch.object(dashboard,"config",return_value={"archive":{"root":"/nonexistent","latest":"/nonexistent"}}),\
         patch("features.payload",return_value={"presets":[]}),\
         patch("control.refresh",return_value={"message":"ok"}) as refresh,\
         patch("audio_monitor.chunk",return_value={"state":"waiting"}):
        getattr(h,"do_"+method)()
    return out[0][0],out[0][1],refresh

class ControlsToken(unittest.TestCase):
    def test_refuses_remote_clients_and_hostile_pages(self):
        for name,extra,client in HOSTILE:
            with self.subTest(name):
                status,data,_=call("GET","/api/controls",extra,client)
                self.assertEqual(status,403);self.assertNotIn(dashboard.CONTROL_TOKEN.encode(),data)
    def test_local_dashboard_gets_token(self):
        for name,extra in ALLOWED:
            with self.subTest(name):
                status,data,_=call("GET","/api/controls",extra)
                self.assertEqual(status,200);self.assertEqual(json.loads(data)["token"],dashboard.CONTROL_TOKEN)

class SamePolicyEverywhere(unittest.TestCase):
    """The token-bearing routes (/api/controls, /api/audio, every POST) share one policy."""
    def test_audio_and_post_refuse_the_same_requests(self):
        for name,extra,client in HOSTILE:
            with self.subTest(name):
                self.assertEqual(call("GET","/api/audio",extra,client)[0],403)
                status,_,refresh=call("POST","/api/refresh-orbits",extra,client)
                self.assertEqual(status,403);refresh.assert_not_called()
    def test_audio_and_post_accept_the_local_dashboard(self):
        for name,extra in ALLOWED:
            with self.subTest(name):
                self.assertEqual(call("GET","/api/audio",extra)[0],200)
                status,_,refresh=call("POST","/api/refresh-orbits",extra)
                self.assertEqual(status,200);refresh.assert_called_once()
    def test_post_still_needs_the_token(self):
        status,_,refresh=call("POST","/api/refresh-orbits",token=False)
        self.assertEqual(status,403);refresh.assert_not_called()
        status,_,refresh=call("POST","/api/refresh-orbits",{"X-Station-Token":"wrong"})
        self.assertEqual(status,403);refresh.assert_not_called()

if __name__=="__main__":unittest.main(verbosity=2)
