#!/usr/bin/env python3
"""Local-only status, spectrum, and decoded-image display."""

from __future__ import annotations

import json
import mimetypes
import datetime as dt
import shutil
import wave
import numpy as np
from zoneinfo import ZoneInfo
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from station import DB_PATH, ROOT, config
import secrets
CONTROL_TOKEN=secrets.token_urlsafe(32)

HTML = '<!DOCTYPE html>\n\n<html lang="en"><head><meta charset="utf-8"/><meta content="width=device-width,initial-scale=1" name="viewport"/><meta content="dark" name="color-scheme"/><title>SATMACHINE{{STATION_TITLE}}</title>\n<style>\n:root{--bg:#050a10;--panel:#0b1520;--panel2:#08111b;--border:#1d3444;--muted:#819aaa;--text:#dcebf4;--cyan:#65e0ee;--green:#80e6b8;--amber:#f7bc69;--pink:#f58cb3}\n*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 15% 0,#102331 0,transparent 55%),var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}\nmain{max-width:1440px;margin:auto;padding:28px}.masthead{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:24px}.identity{display:flex;align-items:center;gap:15px}.mark{width:48px;height:48px;border:1px solid #315563;border-radius:14px;display:grid;place-items:center;color:var(--cyan);background:#0b1d29}.eyebrow,.label,.panel-kicker{font-size:10px;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}h1{font-size:27px;letter-spacing:.1em;line-height:1.2;margin:4px 0 5px;font-weight:650}.subtitle{color:var(--muted);font-size:12px}.header-right{text-align:right}.clock{font:13px ui-monospace,SFMono-Regular,Consolas,monospace;margin-top:8px;color:#9bb3c2}.badge{display:inline-flex;align-items:center;gap:7px;padding:5px 9px;border:1px solid #244c44;border-radius:5px;color:var(--green);background:#0b201b;font-size:10px;font-weight:650;letter-spacing:.12em}.badge-dot{width:5px;height:5px;background:var(--green);border-radius:50%}\n.cards{display:grid;grid-template-columns:1fr 1fr 1.5fr 1fr 1.2fr 1fr;gap:10px;margin-bottom:13px}.card{min-width:0;padding:14px 16px;background:linear-gradient(140deg,#10202d,#0a141e);border:1px solid var(--border);border-radius:9px}.value{font:clamp(15px,1.45vw,21px) ui-monospace,SFMono-Regular,Consolas,monospace;line-height:1.4;margin-top:7px;white-space:nowrap;color:#e4f1f7}.value.small{font-size:15px}.accent{color:var(--cyan)}.value.live{color:var(--green)}.meta{font-size:11px;color:var(--muted);margin-top:5px}.status-bar{display:flex;gap:15px;justify-content:space-between;align-items:center;padding:9px 13px;background:#08131b;border:1px solid #172d3c;border-radius:7px;color:#96afbd;font-size:11px;margin-bottom:20px}.status-bar strong{color:#c6e1ec;font-weight:550}.status-detail{white-space:nowrap}\nsection.panel{background:linear-gradient(150deg,#0d1c29,#09121c);border:1px solid var(--border);border-radius:12px;margin-bottom:18px;overflow:hidden}.panel-header{display:flex;justify-content:space-between;align-items:center;padding:15px 18px;border-bottom:1px solid #192f3f;gap:12px}h2{font-size:14px;margin:2px 0;letter-spacing:.035em;font-weight:600}.panel-meta{font-size:10px;letter-spacing:.08em;color:#7e9eaf;text-transform:uppercase}.visual-grid{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:0;align-items:stretch}.visual-box{min-width:0;padding:18px}.visual-box+.visual-box{border-left:1px solid #192f3f}.visual-title{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:30px;margin-bottom:12px}.visual-title h3{font-size:12px;font-weight:550;margin:0;color:#bdd6e3}.tiny{font-size:10px;color:var(--muted)}\ncanvas{display:block;width:100%;border-radius:7px}#spectrum{height:320px;background:#040c13}#globe{height:300px;background:#040c13;touch-action:none;cursor:grab}#globe:active{cursor:grabbing}.globe-controls{display:flex;gap:5px}button{border:1px solid #284454;background:#0b1c28;color:#b9d9e6;border-radius:5px;padding:5px 8px;font:10px system-ui;cursor:pointer}button:hover,button[aria-pressed=true]{border-color:#48818e;color:var(--cyan);background:#102b37}button:focus-visible{outline:2px solid var(--cyan);outline-offset:2px}.globe-info{white-space:pre-line;font:11px ui-monospace,SFMono-Regular,Consolas,monospace;color:#a3becd;margin-top:10px;min-height:32px}.legend{display:flex;gap:13px;flex-wrap:wrap;font-size:10px;color:var(--muted);margin-top:8px}.legend i{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:4px;background:var(--cyan)}.legend .track i{width:13px;height:0;background:transparent;border-top:1.5px dashed #7ce5e9;border-radius:0;transform:translateY(-2px)}.legend .past i{width:13px;height:0;background:transparent;border-top:1px solid #8ab1c1;border-radius:0;transform:translateY(-2px)}.legend .station i{background:var(--pink)}.legend .footprint i{background:transparent;border:1px solid var(--amber);width:8px;height:8px}.spectrum-foot{display:flex;justify-content:space-between;gap:10px;font-size:10px;color:#748f9f;margin-top:9px}.lower-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}.lower-grid .panel{margin:0}.panel-body{padding:18px}.decode-status{font-size:12px;color:#9bb9c9;margin:0 0 14px}.preview-frame{min-height:210px;background:#040c13;border:1px solid #152b3a;border-radius:8px;display:grid;place-items:center;overflow:hidden;position:relative}.placeholder{color:#526f81;text-align:center;font-size:12px;padding:35px}.placeholder-symbol{font:36px ui-monospace,monospace;color:#294b60;margin-bottom:8px}.preview-frame img{max-width:100%;max-height:390px;image-rendering:auto}.image-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.received-item{min-width:0;color:#a9c7d6;text-decoration:none;font-size:10px;overflow-wrap:anywhere}.received-item img{display:block;width:100%;height:auto;border:1px solid #274352;border-radius:5px;margin-bottom:5px}.empty{color:#617f91;font-size:12px;padding:12px 0}.footer{display:flex;justify-content:space-between;gap:12px;font-size:10px;color:#536f80;margin-top:18px;letter-spacing:.04em}.error{color:#edab81}.station-active{color:var(--green)}\n@media(max-width:1100px){.cards{grid-template-columns:repeat(3,minmax(0,1fr))}.value{font-size:18px}.visual-grid{grid-template-columns:minmax(0,1.2fr) minmax(0,1fr)}}\n@media(max-width:850px){main{padding:16px}.masthead{gap:10px}.header-right .badge{font-size:9px}.visual-grid,.lower-grid{grid-template-columns:1fr}.visual-box+.visual-box{border-left:0;border-top:1px solid #192f3f}.lower-grid{gap:18px}#globe{height:330px}.status-bar{flex-direction:column;align-items:flex-start;gap:4px}.footer{flex-direction:column;gap:4px}}\n@media(max-width:480px){.cards{grid-template-columns:repeat(2,minmax(0,1fr))}.identity{gap:10px}.mark{width:38px;height:38px}h1{font-size:21px}.header-right .clock{font-size:10px}.card{padding:11px}.value{font-size:16px}.panel-header{padding:13px}.visual-box,.panel-body{padding:13px}.header-right .badge{letter-spacing:.04em}.status-detail{white-space:normal}}\n.control-row{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}.event-review{margin:14px 0;padding:12px;border:1px solid #294553;border-radius:8px}.event-review label{display:inline-block;margin:7px;font-size:11px}.event-review input{display:block;background:#091821;color:#b8e7f2;border:1px solid #345367;padding:8px;width:250px}.event-review a{color:#61d7ec}.event-review p{font-size:12px;white-space:pre-wrap}#discovery-sources{white-space:pre-wrap}button{cursor:pointer}button:disabled{opacity:.5}\n.station-menu{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:-2px 0 16px;padding:9px 12px;background:#08151f;border:1px solid #203a4b;border-radius:9px}\n.menu-label{font:9px ui-monospace,monospace;letter-spacing:.14em;color:#607f91;margin-right:auto}\n.station-menu button,.sheet-tabs button{background:#0c202c;border:1px solid #294957;color:#bddce8;border-radius:5px;padding:7px 12px;font-size:11px}\n.station-menu button:hover,.sheet-tabs button:hover,.sheet-tabs button[aria-current="page"]{color:#77e5ed;border-color:#47808a;background:#102e39}\n.menu-count{font:9px ui-monospace,monospace;color:#77dcd9;margin-left:5px}\n.control-notice{margin:0 0 13px;padding:8px 12px;border-left:2px solid #61d8e7;background:#0a1d27;color:#badce5;font-size:11px}\n#station-menu-dialog{box-sizing:border-box;width:min(960px,calc(100vw - 28px));max-height:calc(100dvh - 80px);margin:65px auto auto;padding:0;border:1px solid #355567;border-radius:12px;background:#091923;color:#b8d6e4;box-shadow:0 24px 100px #0009;overflow:auto}\n#station-menu-dialog::backdrop{background:#0009;backdrop-filter:blur(3px)}\n.menu-sheet-header{display:flex;justify-content:space-between;align-items:center;padding:17px 20px;border-bottom:1px solid #213c4c}\n.menu-sheet-header h2{margin:5px 0 0;font-size:17px}.menu-sheet-header button{padding:7px 12px}\n.sheet-tabs{display:flex;flex-wrap:wrap;gap:6px;padding:12px 20px;background:#07141d;border-bottom:1px solid #1a3443}\n.menu-sheet-body{padding:17px 20px;max-height:calc(100dvh - 300px);overflow:auto}\n.menu-sheet-body h3{font-size:14px;margin:4px 0 10px}.menu-sheet-body .control-row{gap:8px;margin-bottom:18px}\n.menu-sheet-body button{padding:8px 10px}.menu-sheet-body details{margin:12px 0}.menu-sheet-body summary{font-size:12px}\n.menu-sheet-footer{padding:10px 20px;border-top:1px solid #213c4c;background:#07141d}.menu-sheet-footer p{font-size:11px;margin:0}\n#orbit-status p{padding:9px;border-bottom:1px solid #173140;line-height:1.6;margin:0}\n[hidden]{display:none!important}\n.masthead{margin-bottom:16px}.cards{gap:10px}.card{padding:13px}.status-bar{margin-bottom:15px}.lower-grid{margin-top:15px}\n@media(max-width:650px){.menu-label{width:100%;margin:0 0 3px}.station-menu button{flex:1;padding:7px}.station-menu{gap:5px}#station-menu-dialog{margin:15px auto;max-height:calc(100dvh - 30px)}.menu-sheet-body{max-height:calc(100dvh - 240px)}.menu-sheet-header,.menu-sheet-body,.sheet-tabs{padding-left:14px;padding-right:14px}}\n</style></head><body><main>\n<header class="masthead"><div class="identity"><div aria-hidden="true" class="mark"><svg fill="none" height="30" stroke="currentColor" stroke-width="1.2" viewbox="0 0 30 30" width="30"><circle cx="15" cy="15" r="10"></circle><ellipse cx="15" cy="15" rx="5" ry="10"></ellipse><path d="M5 15h20M15 5v20M7 8l16 14"></path><circle cx="24" cy="8" fill="currentColor" r="2.5" stroke="#0b1d29"></circle></svg></div><div><div class="eyebrow">{{STATION_EYEBROW}}</div><h1>SATMACHINE</h1><div class="subtitle">Automated satellite SSTV reception</div></div></div><div class="header-right"><div class="badge"><span class="badge-dot"></span> RECEIVE ONLY</div><div class="clock" id="station-clock">America/Chicago</div></div></header><nav aria-label="Station controls" class="station-menu"><span class="menu-label">STATION CONTROLS</span><button data-menu="satellites">Satellites</button><button data-menu="frequencies">Ham bands</button><button data-menu="decoder">Decoder</button><button data-menu="events">Events <span class="menu-count" id="menu-event-count">—</span></button><button data-menu="orbits">Keps <span class="menu-count" id="menu-orbit-count">—</span></button></nav><p class="control-notice" hidden="" id="control-message" role="status"></p>\n<div class="cards"><div class="card"><div class="label">Receiver</div><div class="value live" id="state">CONNECTING</div><div class="meta" id="gain-mode">Continuous tracking</div></div><div class="card"><div class="label">Target</div><div class="value" id="satellite">—</div><div class="meta" id="norad">NORAD —</div></div><div class="card"><div class="label" id="frequency-label">Tuned frequency</div><div class="value accent" id="frequency">—</div><div class="meta" id="nominal-frequency">Nominal downlink —</div></div><div class="card"><div class="label">Doppler correction</div><div class="value" id="doppler">—</div><div class="meta">Orbital range rate</div></div><div class="card"><div class="label">Elevation</div><div class="value" id="elevation">—</div><div class="meta" id="horizon-status">—</div></div><div class="card"><div class="label">Receiver RMS</div><div class="value" id="signal">—</div><div class="meta">dBFS · uncalibrated level</div></div></div>\n<div class="status-bar"><div><strong id="next-pass">Loading next pass…</strong></div><div class="status-detail" id="updated">Waiting for receiver data…</div></div>\n<section class="panel"><div class="panel-header"><div><div class="panel-kicker">Live reception &amp; orbital view</div><h2>Tracking console</h2></div><div class="panel-meta" id="tracking-mode">CONTINUOUS / RX ONLY</div></div>\n<div class="visual-grid"><div class="visual-box"><div class="visual-title"><h3 id="spectrum-title">RF spectrum</h3><span class="tiny">SMOOTHED DISPLAY</span></div><div class="control-row" aria-label="Pass audio"><button id="station-speaker" disabled>Station speakers</button><label class="tiny">Speaker level <input id="station-volume" type="range" min="0" max="1" step="0.05" value="0.7" style="width:80px"/></label><button id="pass-audio-toggle" aria-pressed="false">Listen to pass</button><button id="ham-record" hidden aria-pressed="false">Start recording</button><label class="tiny" style="display:flex;align-items:center;gap:6px">Browser level <input id="pass-audio-volume" type="range" min="0" max="1" step="0.05" value="0.5" aria-label="Pass audio volume" style="width:90px"/></label><span id="pass-audio-status" class="tiny" role="status">Sound off</span></div><canvas aria-label="Live receiver RF spectrum" id="spectrum" role="img"></canvas><div class="spectrum-foot"><span id="spectrum-span">Receiver bandwidth</span><button id="sat-save" aria-pressed="true" disabled>Save satellite WAV</button></div></div>\n<div class="visual-box"><div class="visual-title"><h3 id="globe-title">Orbital position</h3><div class="globe-controls"><button aria-pressed="true" id="follow-satellite">Follow satellite</button><button id="home-view">Station view</button></div></div><canvas aria-label="Live satellite globe, station marker and geometric footprint" id="globe" role="img"></canvas><div class="globe-info" id="globe-info">Loading orbital position…</div><div class="legend"><span><i></i>Satellite subpoint</span><span class="station"><i></i>{{STATION_CALL}}</span><span class="past"><i></i>Past 15 min</span><span class="track"><i></i>Next 30 min →</span><span class="footprint"><i></i><span id="footprint-label">0° geometric footprint</span></span></div></div></div></section>\n<div class="lower-grid"><section class="panel"><div class="panel-header"><div><div class="panel-kicker">SSTV decoder</div><h2>Live image</h2></div><span class="panel-meta" id="decode-badge">WAITING</span></div><div class="panel-body"><p class="decode-status" id="decode-status">Waiting for scheduled reception</p><div class="preview-frame"><div class="placeholder" id="preview-placeholder"><div class="placeholder-symbol">⌁</div>The next decoded image will build here</div><img alt="SSTV image decoded from incoming audio" id="live-preview" style="display:none"/></div></div></section>\n<section class="panel"><div class="panel-header"><div><div class="panel-kicker">Preserved captures</div><h2>Received images</h2></div><span class="panel-meta">LATEST FIRST</span></div><div class="panel-body"><div class="image-list" id="images"><div class="empty">No images yet.</div></div></div></section></div>\n<footer class="footer"><span>{{STATION_FOOTER}}</span><span>Map: Natural Earth · geometric footprint · local orbital data</span></footer>\n</main><dialog aria-labelledby="menu-title" id="station-menu-dialog">\n<div class="menu-sheet-header"><div><div class="panel-kicker">Receive-only station controls</div><h2 id="menu-title">Satellites</h2></div><button aria-label="Close station controls" id="close-station-menu">Close ×</button></div>\n<nav aria-label="Control sections" class="sheet-tabs"><button data-menu="satellites">Satellites</button><button data-menu="frequencies">Ham bands</button><button data-menu="decoder">Decoder</button><button data-menu="events">Events</button><button data-menu="orbits">Keps</button></nav>\n<div class="menu-sheet-body">\n<section data-menu-panel="satellites"><h3>Track &amp; arm</h3><p class="decode-status">Select a satellite to track now and arm its next visible pass.</p><div class="control-row" id="satellite-buttons"></div><h3>Satellite downlinks</h3><div class="control-row" id="satellite-presets"></div></section>\n<section data-menu-panel="frequencies" hidden=""><h3>Ham-band SSTV</h3><div class="control-row" id="frequency-presets"></div><details open=""><summary>More bands, regional frequencies &amp; digital SSTV</summary><div class="control-row" id="regional-presets"></div><p class="decode-status">Regional activity frequencies are labeled. Frequency alone does not determine the SSTV image mode.</p></details><div class="control-row"><button id="listen-ham">Start ham audio</button><button id="stop-listen">Return to satellite tracking</button></div><p class="decode-status">Sound continues until stopped or a satellite pass is due. Recording starts off.</p></section>\n<section data-menu-panel="decoder" hidden=""><h3>Receive decoder</h3><p class="decode-status">Select an image mode for the loaded preset, or use automatic analog VIS detection.</p><label class="decode-status">Decoder mode <select id="decoder-mode" style="background:#091821;color:#b8e7f2;padding:7px;border:1px solid #345367"></select></label><details open="" style="margin-top:10px"><summary>Installed decoder coverage</summary><p class="decode-status" id="decoder-coverage"></p></details></section>\n<section data-menu-panel="events" hidden=""><details open=""><summary>Discovered events <span id="pending-count">0</span> pending approval</summary><p class="decode-status">Discovery never activates an event. Review each date block separately. Times below are Central time; explicit UTC offsets are required.</p><button id="discover-now">Check public sources now</button><div class="decode-status" id="discovery-sources"></div><div id="pending-events"></div></details></section>\n<section data-menu-panel="orbits" hidden=""><details open="" style="margin-top:12px"><summary id="orbit-summary">Automatic Keps / TLE updates</summary><p class="decode-status">Automatic at boot and every six hours. Checked independently per satellite; valid cached data survives a download failure.</p><button id="refresh-orbits">Refresh Keps now</button><div class="decode-status" id="orbit-status"></div></details></section>\n</div><footer class="menu-sheet-footer"><p id="menu-feedback" class="control-notice" role="status" hidden></p><p class="decode-status" id="receiver-setup">Loading presets…</p></footer></dialog><script src="/assets/globe/d3.v7.min.js"></script><script src="/assets/globe/topojson-client.min.js"></script><script src="/assets/dashboard.js?v=ground-track-1"></script><script src="/assets/menus.js"></script><script src="/assets/controls.js"></script><script src="/assets/audio.js"></script></body></html>'

def page(cfg):
    """Dashboard HTML with the station identity from config (escaped; display only)."""
    import html
    from station import station_identity
    call,place=station_identity(cfg)
    e=lambda v:html.escape(v,quote=True)
    return (HTML.replace("{{STATION_TITLE}}",e(" · "+call) if call else "")
        .replace("{{STATION_EYEBROW}}",e(call+" / Ground station") if call else "Ground station")
        .replace("{{STATION_CALL}}",e(call or "Station"))
        .replace("{{STATION_FOOTER}}",e(" · ".join(x for x in (call,place) if x).upper() or "RECEIVE-ONLY GROUND STATION")))


def decode_payload():
    live=ROOT/"data/live-status.json"
    if not live.exists():return {"status":"Waiting for reception"}
    current=json.loads(live.read_text());archive=Path(current.get("archive","/nonexistent")).resolve();base=Path(config()["archive"]["root"]).resolve()
    if current.get("state")=="monitoring":return {"status":"Listening only · start recording to decode"}
    if base not in archive.parents:return {"status":"Tracking continuously; image decoding starts with scheduled pass recording" if current.get("state")=="tracking" else "Waiting for reception"}
    statefile=archive/"decode-state.json"
    state=json.loads(statefile.read_text()) if statefile.exists() else {}
    preview=dict(state.get("preview",{}))
    if not preview:return {"status":"Searching for SSTV header" if current.get("state")=="recording" else "No SSTV image detected in last recording","updated_utc":state.get("updated_utc"),"archive":str(archive)}
    path=Path(preview.pop("path","/nonexistent")).resolve()
    if base in path.parents and path.exists() and path.suffix==".png":
        preview["url"]="/preview.png?v="+str(path.stat().st_mtime_ns)
        preview["_path"]=str(path)
    preview["source"]=current.get("satellite","")
    preview["test"]="TEST" in current.get("satellite","")
    if preview["test"] and current.get("state")!="recording":preview["status"]="Archived local HT test image"
    return preview


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def send_bytes(self, data: bytes, content_type: str, status: int = 200, cache_control: str = "no-store"):
        self.send_response(status); self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)

    def do_POST(self):
        from features import preset,track,review,connection,guard
        from station import utcnow
        import hmac,subprocess
        host=self.headers.get("Host","")
        if host not in ("127.0.0.1:8765","localhost:8765") or self.client_address[0]!="127.0.0.1":
            return self.send_bytes(b'{"error":"Local dashboard only"}',"application/json",403)
        origin=self.headers.get("Origin")
        if origin and origin not in ("http://127.0.0.1:8765","http://localhost:8765"):
            return self.send_bytes(b'{"error":"Origin rejected"}',"application/json",403)
        if not hmac.compare_digest(self.headers.get("X-Station-Token",""),CONTROL_TOKEN):
            return self.send_bytes(b'{"error":"Control token required"}',"application/json",403)
        try:
            size=int(self.headers.get("Content-Length","0"))
            if size<0 or size>16384:raise ValueError("Request too large")
            body=json.loads(self.rfile.read(size) or b"{}")
            if self.path=="/api/preset":result=preset(body.get("norad_id"),body.get("preset_id"),body.get("mode"))
            elif self.path=="/api/track":
                result=track(body["norad_id"],body.get("preset_id"),body.get("mode"))
                subprocess.run(["systemctl","--user","start","--no-block","satellite-sstv-tracker.service"],check=True,timeout=5)
            elif self.path=="/api/satellite-audio":
                from pass_audio import set_saving
                set_saving(ROOT,body.get("enabled"))
                result={"message":"Starting next pass · "+("save WAV and decode" if body["enabled"] else "decode images without saving WAV")}
            elif self.path=="/api/station-speaker":
                from station_speaker import level_file
                if "volume" in body:
                    volume=float(body["volume"])
                    if not 0<=volume<=1:raise ValueError("Invalid speaker level")
                    level_file().write_text(str(volume))
                if "enabled" in body:
                    if type(body["enabled"]) is not bool:raise ValueError("Invalid speaker setting")
                    if body["enabled"] and json.loads((ROOT/"data/live-status.json").read_text()).get("state") not in ("monitoring","recording"):
                        raise ValueError("Select a ham frequency or wait for a pass")
                    subprocess.run(["systemctl","--user","start" if body["enabled"] else "stop","satellite-sstv-speaker.service"],check=True,timeout=5)
                result={"message":"Station speaker settings updated"}
            elif self.path=="/api/ham-record":
                from ham_record import request
                request(json.loads((ROOT/"data/live-status.json").read_text()),body.get("session"),body.get("enabled"),utcnow())
                result={"message":"Recording change requested"}
            elif self.path=="/api/listen":
                if subprocess.run(["systemctl","--user","is-active","--quiet","satellite-sstv-manual.service"]).returncode==0:raise RuntimeError("Ham-band reception is already active; stop it before starting another")
                c=connection();guard(c,utcnow());chosen=c.execute("SELECT payload FROM preset_selection WHERE id=1").fetchone();c.close()
                if not chosen or json.loads(chosen[0])["kind"]!="terrestrial":raise ValueError("Choose a ham-band preset first")
                from decoder_registry import resolve
                resolve(json.loads(chosen[0])["mode"])
                subprocess.run(["systemctl","--user","start","--no-block","satellite-sstv-manual.service"],check=True,timeout=5)
                subprocess.run(["systemctl","--user","start","--no-block","satellite-sstv-speaker.service"],timeout=5)
                result={"message":"Starting ham reception with station speakers"}
            elif self.path=="/api/stop-listen":
                subprocess.run(["systemctl","--user","stop","satellite-sstv-manual.service"],check=True,timeout=15)
                result={"message":"Ham listening stopped. Satellite tracking resuming"}
            elif self.path=="/api/review":result=review(body["id"],body["action"],body)
            elif self.path=="/api/refresh-orbits":
                subprocess.run(["systemctl","--user","start","--no-block","satellite-sstv-refresh.service"],check=True,timeout=5)
                result={"message":"Keps refresh queued for every catalog satellite and approved event; valid cache is retained on failures"}
            elif self.path=="/api/discover":
                subprocess.run(["systemctl","--user","start","--no-block","satellite-sstv-discovery.service"],check=True,timeout=5)
                result={"message":"Discovery queued; results appear as pending review"}
            else:return self.send_bytes(b'{"error":"Unknown action"}',"application/json",404)
            return self.send_bytes(json.dumps(result).encode(),"application/json")
        except RuntimeError as exc:return self.send_bytes(json.dumps({"error":str(exc)}).encode(),"application/json",409)
        except (ValueError,KeyError,TypeError) as exc:return self.send_bytes(json.dumps({"error":str(exc)}).encode(),"application/json",400)
        except Exception as exc:
            print("Control error:",repr(exc),flush=True)
            return self.send_bytes(b'{"error":"Action failed; inspect station log before retrying"}',"application/json",503)

    def do_GET(self):
        cfg = config()
        if self.path == "/api/controls":
            if self.headers.get("Host","") not in ("127.0.0.1:8765","localhost:8765"):
                return self.send_bytes(b'{}',"application/json",403)
            from features import payload
            data=payload();data["token"]=CONTROL_TOKEN
            return self.send_bytes(json.dumps(data).encode(),"application/json")
        if self.path == "/":
            return self.send_bytes(page(cfg).encode(), "text/html; charset=utf-8")
        request_path=self.path.split("?",1)[0]
        if request_path == "/api/audio":
            import hmac
            from urllib.parse import parse_qs, urlsplit
            from audio_monitor import chunk
            if self.client_address[0]!="127.0.0.1" or self.headers.get("Host","") not in ("127.0.0.1:8765","localhost:8765"):
                return self.send_bytes(b'{}',"application/json",403)
            if self.headers.get("Origin") not in (None,"http://127.0.0.1:8765","http://localhost:8765"):
                return self.send_bytes(b'{}',"application/json",403)
            if not hmac.compare_digest(self.headers.get("X-Station-Token",""),CONTROL_TOKEN):
                return self.send_bytes(b'{}',"application/json",403)
            try:
                query=parse_qs(urlsplit(self.path).query)
                data=chunk(ROOT/"data/live-status.json",cfg["archive"]["root"],query.get("cursor",[0])[0],query.get("session",[""])[0])
                return self.send_bytes(json.dumps(data).encode(),"application/json")
            except (ValueError,TypeError):return self.send_bytes(b'{"error":"Invalid audio request"}',"application/json",400)
            except OSError:return self.send_bytes(b'{"error":"Recording audio unavailable"}',"application/json",503)
        if request_path.startswith("/assets/"):
            base=(ROOT/"static").resolve();item=(base/unquote(request_path[len("/assets/"):])).resolve()
            if base in item.parents and item.is_file():
                kind="application/javascript" if item.suffix==".js" else "application/json" if item.suffix==".json" else "application/octet-stream"
                cache="private,max-age=86400" if "globe" in item.parts else "no-store"
                return self.send_bytes(item.read_bytes(),kind,cache_control=cache)
            return self.send_bytes(b"asset not found","text/plain",404)
        if request_path == "/api/globe":
            try:
                from globe import position_payload
                return self.send_bytes(json.dumps(position_payload()).encode(),"application/json")
            except Exception as exc:
                print("Globe API:",type(exc).__name__,str(exc),flush=True)
                return self.send_bytes(b'{"error":"Orbital position unavailable"}',"application/json",503)
        if self.path == "/api/status":
            live = ROOT / "data" / "live-status.json"
            data = json.loads(live.read_text()) if live.exists() else {"state": "idle"}
            now=dt.datetime.now(dt.timezone.utc)
            if data.get("state") in ("recording","tracking","monitoring"):
                age=(now-dt.datetime.fromisoformat(data["updated_utc"].replace("Z","+00:00"))).total_seconds()
                if age>10:data["state"]="stale — check receiver"
            else:
                data["last_tuned_frequency_hz"]=data.pop("tuned_frequency_hz",None)
                data.pop("doppler_hz",None);data["state"]="idle";data["signal_rms_dbfs"]=None;data["spectrum_dbfs"]=[];data["last_capture_satellite"]=data.get("satellite");data["satellite"]="None active"
            if data.get("satellite")=="HF 14.230 MHz USB" and data.get("state")=="recording":
                try:
                    with wave.open(str(Path(data["archive"])/"original.wav")) as w:
                        w.setpos(max(0,w.getnframes()-1024));audio=np.frombuffer(w.readframes(1024),dtype="<i2").astype(float)/32768
                    if len(audio):
                        spectrum=20*np.log10(np.maximum(np.abs(np.fft.rfft(audio*np.hanning(len(audio))))/len(audio),1e-9))
                        data["spectrum_dbfs"]=[float(x) for x in spectrum[::4]]
                        data["signal_rms_dbfs"]=float(20*np.log10(max(float(np.sqrt(np.mean(audio*audio))),1e-9)))
                        data["spectrum_kind"]="HF audio spectrum (USB)"
                except Exception:pass
            try:
                c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True)
                r=c.execute("SELECT e.satellite,p.aos_utc,e.frequency_hz FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status IN ('scheduled','retry') AND p.record_end_utc>? ORDER BY p.aos_utc LIMIT 1",(now.isoformat().replace("+00:00","Z"),)).fetchone();c.close()
                if r:
                    data["next_pass_local"]=r[0]+" "+dt.datetime.fromisoformat(r[1].replace("Z","+00:00")).astimezone(ZoneInfo("America/Chicago")).strftime("%b %d %I:%M %p %Z")
                    if data["state"]=="idle":
                        data["state"]="armed";data["satellite"]=r[0];data["planned_frequency_hz"]=r[2]

                import tomllib
                mail=tomllib.loads((ROOT/"config/mail.toml").read_text())
                data["email_status"]="enabled" if mail.get("enabled") and Path(mail["password_file"]).exists() else "waiting for Gmail setup"
            except Exception:pass
            from station_speaker import level
            import subprocess
            data["station_speaker"]=subprocess.run(["systemctl","--user","is-active","--quiet","satellite-sstv-speaker.service"],timeout=2).returncode==0
            data["station_volume"]=level()
            from pass_audio import saving
            data["next_pass_save_audio"]=saving(ROOT)
            data["free_gib"]=shutil.disk_usage(ROOT).free/1024**3
            return self.send_bytes(json.dumps(data).encode(), "application/json")
        if self.path.split("?")[0] == "/api/decode":
            payload=decode_payload();payload.pop("_path",None)
            return self.send_bytes(json.dumps(payload).encode(),"application/json")
        if self.path.split("?")[0] == "/preview.png":
            payload=decode_payload()
            if payload.get("_path"):return self.send_bytes(Path(payload["_path"]).read_bytes(),"image/png")
            return self.send_bytes(b"No preview yet","text/plain",404)
        if self.path == "/api/images":
            latest = Path(cfg["archive"]["latest"]); results = []
            if latest.exists():
                for item in sorted(latest.glob("*.png"), key=lambda p: p.lstat().st_mtime, reverse=True)[:12]:
                    results.append({"name": item.name, "url": "/image/" + item.name})
            return self.send_bytes(json.dumps(results).encode(), "application/json")
        if self.path.startswith("/image/"):
            name = Path(unquote(self.path[7:])).name
            item = Path(cfg["archive"]["latest"]) / name
            if item.exists() and item.suffix.lower() == ".png":
                return self.send_bytes(item.read_bytes(), "image/png")
        self.send_bytes(b"not found\n", "text/plain", 404)


if __name__ == "__main__":
    # Loopback-only by design; there is no public gallery or listener.
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
