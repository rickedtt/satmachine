"""Render README screenshots of the desktop window offscreen, from synthetic sample data.

Receive-only and offline: control.* is replaced by fixtures, so no SDR, audio device, engine,
network or real station data is touched. The location, call sign and images are made up.
    pip install PySide6-Essentials && python tools/make_screenshots.py docs/screenshots
"""
import math,os,random,sys,tempfile
from pathlib import Path
REPO=Path(__file__).resolve().parents[1]
OUT=Path(sys.argv[1] if len(sys.argv)>1 else REPO/"docs/screenshots").resolve();OUT.mkdir(parents=True,exist_ok=True)
TMP=tempfile.TemporaryDirectory();HOME=Path(TMP.name);os.environ["SATMACHINE_HOME"]=str(HOME);os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path[:0]=[str(REPO),str(REPO/"src"),str(REPO/"vendor/sstv")]
import station
station.ensure_home()
cfg=HOME/"config/station.toml";txt=cfg.read_text(encoding="utf-8") if cfg.exists() else ""
cfg.write_text('[station]\ncallsign="N0CALL"\nplace="Sample station · fixed antenna"\nlatitude=45.0\nlongitude=-100.0\nlocation_configured=true\n'+txt[txt.find("[receiver]"):] if "[receiver]" in txt else '[station]\ncallsign="N0CALL"\nplace="Sample station · fixed antenna"\nlatitude=45.0\nlongitude=-100.0\nlocation_configured=true\n',encoding="utf-8")
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor,QImage,QPainter
from PySide6.QtWidgets import QApplication
import control
qa=QApplication([])
random.seed(4)
img=HOME/"latest";img.mkdir(exist_ok=True)
def pattern(path,hue,w=320,h=256):
    im=QImage(w,h,QImage.Format_RGB32);p=QPainter(im)
    for y in range(h):
        c=QColor.fromHsv((hue+y//4)%360,170,60+y*150//h);p.fillRect(0,y,w,1,c)
    p.setPen(QColor("white"));p.setBrush(QColor(255,255,255,70));p.drawEllipse(w//2-70,h//2-70,140,140);p.drawText(10,20,"SAMPLE");p.end();im.save(str(path))
for i,hue in enumerate((200,20,120,300,60,250)):pattern(img/f"sample_pass_{i+1}.png",hue)
live=HOME/"live.png";pattern(live,180,320,160)
spec=[-92+random.random()*7+(55*math.exp(-((i-110)/7)**2) if 70<i<150 else 0)+(22*math.exp(-((i-60)/3)**2)) for i in range(256)]
STATUS={"state":"tracking","engine_running":True,"spectrum_kind":"Satellite 145.800 MHz NFM","satellite":"ISS (ZARYA)","norad_id":25544,
 "tuned_frequency_hz":145799412,"nominal_frequency_hz":145800000,"doppler_hz":-588,"elevation_degrees":23.4,"above_horizon":True,"signal_rms_dbfs":-38.2,
 "spectrum_dbfs":spec,"spectrum_span_hz":48000,"next_pass_local":"Tue 16 Dec 18:42 (ISS, max el 61°)","email_status":"off","free_gib":212.4,"timezone":"UTC",
 "station_volume":.7,"engine":{"children":{"tracker":{"running":True},"decoder":{"running":True},"discovery":{"running":True},"notifier":{"running":True}}}}
pts=[(-120+i*3,40*math.sin(i/9.5)) for i in range(81)]
GLOBE={"satellite":"ISS (ZARYA)","latitude_deg":28.4,"longitude_deg":-76.0,"altitude_km":418,"station_elevation_deg":23.4,"station_azimuth_deg":112,"tle_fresh":True,
 "footprint_angular_radius_deg":21,"station":{"latitude_deg":45.0,"longitude_deg":-100.0},"ground_track":{"past":pts[:34],"future":pts[34:]}}
CONTROLS={"satellites":[{"name":n,"norad_id":i,"orbit_fresh":True,"orbit_epoch_utc":"2026-12-16T09:12:00Z","orbit_check":{"checked_utc":"2026-12-16T12:00Z","outcome":"ok"}} for n,i in (("ISS (ZARYA)",25544),("Sample-SAT 2",90002),("Sample-SAT 3",90003))],
 "presets":[{"id":"iss","name":"ISS SSTV","kind":"satellite","frequency_hz":145800000,"modulation":"NFM","notes":""}]+[{"id":f"h{f}","name":b,"band":b,"kind":"ham","frequency_hz":f,"modulation":m,"notes":""} for b,f,m in (("20 m",14230000,"USB"),("15 m",21340000,"USB"),("10 m",28680000,"USB"),("2 m",145500000,"NFM"),("70 cm",433400000,"NFM"))],
 "decoder_modes":[{"id":"Robot36","name":"Robot 36","backend":"built-in"},{"id":"PD120","name":"PD 120","backend":"built-in"},{"id":"Martin1","name":"Martin M1","backend":"built-in"}],"candidates":[],
 "sources":[{"checked_utc":"2026-12-16T12:00Z","outcome":"ok","detail":"Public event calendar checked, nothing new"}]}
SETTINGS={"station":{"latitude":45.0,"longitude":-100.0,"elevation_m":300,"location_configured":True,"callsign":"N0CALL","place":"Sample station · fixed antenna","timezone":"","radio_horizon_degrees":5},
 "receiver":{"shared_stream":True,"continuous_norad_id":25544,"device_serial":"0","gain_mode":"auto","gain_db":28,"ppm":0,"iq_sample_rate":240000,"audio_sample_rate":48000,"minimum_free_gib":5},"archive":{"root":str(HOME/"archive"),"latest":str(img)}}
control.start_engine=lambda:None;control.engine_running=lambda:True;control.status=lambda:STATUS;control.decode=lambda:{"status":"Decoding","mode":"Robot 36","progress_percent":62,"_path":str(live)}
control.globe=lambda:GLOBE;control.controls=lambda:CONTROLS;control.load_settings=lambda:SETTINGS;control.email_settings=lambda:{"enabled":False}
control.images=lambda n=12:sorted(img.glob("sample_pass_*.png"))
from satmachine.gui import app as gui
from satmachine.gui.widgets import STYLE
qa.setStyleSheet(STYLE)
w=gui.MainWindow();w.statusBar().showMessage("Sample data (not a real station)");w.show()
def pump(ms):
    from PySide6.QtCore import QEventLoop
    l=QEventLoop();QTimer.singleShot(ms,l.quit);l.exec()
pump(2500)
names={0:"main-window",1:"received-images",2:"satellites",3:"ham-bands",6:"settings",7:"station"}
for idx,name in names.items():
    w.tabs.setCurrentIndex(idx);pump(900);w.grab().save(str(OUT/f"{name}.png"))
w.player.stop();w.hide()
print("wrote",sorted(p.name for p in OUT.glob("*.png")))
os._exit(0)
