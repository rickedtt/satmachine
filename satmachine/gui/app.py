"""SATMACHINE main window. Receive only: there is no transmit control anywhere in this program."""
import datetime as dt,os,sys,time,traceback
from pathlib import Path
from PySide6.QtCore import QObject,QRunnable,Qt,QThreadPool,QTimer,QUrl,Signal
from PySide6.QtGui import QDesktopServices,QIcon,QPixmap
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QFormLayout,QGridLayout,QGroupBox,QHBoxLayout,QHeaderView,QInputDialog,QLabel,
    QLineEdit,QListWidget,QListWidgetItem,QMainWindow,QMessageBox,QPlainTextEdit,QProgressDialog,QPushButton,QScrollArea,QSlider,QSplitter,
    QTableWidget,QTableWidgetItem,QTabWidget,QVBoxLayout,QWidget)
import satmachine
import control
from station import HOME,ROOT,local_zone,parse_time,station_identity,config
from satmachine.gui.widgets import STYLE,SpectrumPlot,StatusCard,WorldMap
from satmachine.gui.audio import LivePlayer
from satmachine.gui import updates as update_ui

ICON=Path(__file__).with_name("icon.png")

class Bridge(QObject):
    """Carries results from worker threads back to the UI thread (queued signal)."""
    deliver=Signal(object,object)

class Task(QRunnable):
    """Run a control call off the UI thread (engine commands can wait several seconds)."""
    def __init__(self,bridge,fn,args,on_done,on_error):
        super().__init__();self.bridge,self.fn,self.args,self.on_done,self.on_error=bridge,fn,args,on_done,on_error
    def run(self):
        try:self.bridge.deliver.emit(self.on_done,self.fn(*self.args))
        except (ValueError,RuntimeError,KeyError,TypeError,OSError) as exc:self.bridge.deliver.emit(self.on_error,str(exc))
        except Exception as exc:traceback.print_exc();self.bridge.deliver.emit(self.on_error,f"{type(exc).__name__}: {exc}")

def grid(widgets,columns=4):
    """Buttons in a wrapping grid (no sideways scrolling)."""
    box=QWidget();g=QGridLayout(box);g.setContentsMargins(0,0,0,0)
    for i,w in enumerate(widgets):g.addWidget(w,i//columns,i%columns)
    return box

def scroll(widget):
    area=QScrollArea();area.setWidgetResizable(True);area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);area.setWidget(widget);return area

def mhz(hz):return "—" if hz in (None,"") else f"{float(hz)/1e6:.6f} MHz"

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__();self.pool=QThreadPool.globalInstance();self.bridge=Bridge();self.bridge.deliver.connect(self._deliver,Qt.QueuedConnection);self.player=LivePlayer();self.controls_data={};self.status_data={}
        self.close_mode=None;self.engine_starting=False;self.closing=False;self.session_end=0.   # see closeEvent
        call,place=station_identity()
        self.setWindowTitle("SATMACHINE"+(" · "+call if call else ""));self.resize(1360,900)
        if ICON.exists():self.setWindowIcon(QIcon(str(ICON)))
        root=QWidget();v=QVBoxLayout(root);self.setCentralWidget(root)
        head=QHBoxLayout();title=QLabel(f"<b style='font-size:22px;letter-spacing:4px'>SATMACHINE</b><br><span style='color:#819aaa'>{(call+' · ') if call else ''}{place or 'Automated satellite SSTV reception'}</span>")
        head.addWidget(title);head.addStretch();self.clock=QLabel();head.addWidget(self.clock);head.addWidget(QLabel("● RECEIVE ONLY",objectName="badge"));v.addLayout(head)
        self.cards={k:StatusCard(*a) for k,a in {"state":("Receiver","Continuous tracking"),"target":("Target","NORAD —"),"freq":("Tuned frequency","Nominal —"),
            "doppler":("Doppler correction","Orbital range rate"),"elev":("Elevation","—"),"rms":("Receiver RMS","dBFS · uncalibrated")}.items()}
        row=QHBoxLayout();[row.addWidget(c) for c in self.cards.values()];v.addLayout(row)
        self.statusline=QLabel("Loading…");self.statusline.setWordWrap(True);v.addWidget(self.statusline)
        split=QSplitter(Qt.Vertical);v.addWidget(split,1)
        top=QSplitter(Qt.Horizontal);split.addWidget(top)
        left=QWidget();lv=QVBoxLayout(left);lv.setContentsMargins(0,0,0,0)
        self.spectrum=SpectrumPlot();lv.addWidget(self.spectrum,1)
        audio=QHBoxLayout();self.listen_btn=QPushButton("Listen on this computer",checkable=True);self.listen_btn.toggled.connect(self.toggle_listen)
        self.volume=QSlider(Qt.Horizontal);self.volume.setRange(0,100);self.volume.setValue(50);self.volume.setMaximumWidth(140)
        self.volume.valueChanged.connect(lambda x:setattr(self.player,"volume",x/100));self.audio_status=QLabel("Sound off")
        for w in (self.listen_btn,QLabel("Level"),self.volume,self.audio_status):audio.addWidget(w)
        audio.addStretch();lv.addLayout(audio);top.addWidget(left)
        self.map=WorldMap(ROOT/"static/globe/land-110m.json");self.map_info=QLabel();self.map_info.setWordWrap(True)
        right=QWidget();rv=QVBoxLayout(right);rv.setContentsMargins(0,0,0,0);rv.addWidget(self.map,1);rv.addWidget(self.map_info);top.addWidget(right)
        top.setSizes([700,600])
        self.tabs=QTabWidget();split.addWidget(self.tabs);split.setSizes([420,420])
        for name,build in (("Live image",self.tab_live),("Received",self.tab_images),("Satellites",self.tab_satellites),("Ham bands",self.tab_ham),
                           ("Events",self.tab_events),("Keps",self.tab_keps),("Settings",self.tab_settings),("Station",self.tab_station)):
            self.tabs.addTab(build(),name)
        self.tabs.currentChanged.connect(lambda _:self.refresh_controls())
        self.statusBar().showMessage("Station folder: "+str(HOME))
        for ms,fn in ((1000,self.refresh_status),(5000,self.refresh_map),(15000,self.refresh_controls),(10000,self.refresh_images)):
            t=QTimer(self);t.timeout.connect(fn);t.start(ms)
        self.refresh_status();self.refresh_map();self.refresh_controls();self.refresh_images()
        if not control.engine_running():self.start_engine(quiet=True)
        QApplication.instance().commitDataRequest.connect(self.session_ending)
        update_ui.start_periodic(self)

    # ---- helpers -------------------------------------------------------------
    def _deliver(self,fn,value):fn(value)
    def act(self,fn,args=(),then=None,quiet=False):
        def done(result):
            if isinstance(result,dict) and result.get("message") and not quiet:self.statusBar().showMessage(result["message"],10000)
            if then:then(result)
        def failed(msg):
            if quiet:self.statusBar().showMessage(msg,10000)
            else:QMessageBox.warning(self,"SATMACHINE",msg)
        self.pool.start(Task(self.bridge,fn,args,done,failed))

    # ---- tabs ----------------------------------------------------------------
    def tab_live(self):
        w=QWidget();v=QVBoxLayout(w);self.decode_status=QLabel("Waiting for scheduled reception");self.preview=QLabel("The next decoded image will build here")
        self.preview.setAlignment(Qt.AlignCenter);self.preview.setMinimumHeight(200);v.addWidget(self.decode_status);v.addWidget(self.preview,1);return w
    def tab_images(self):
        w=QWidget();v=QVBoxLayout(w);self.image_list=QListWidget();self.image_list.setViewMode(QListWidget.IconMode);self.image_list.setIconSize(QPixmap(200,150).size())
        self.image_list.setResizeMode(QListWidget.Adjust);self.image_list.itemDoubleClicked.connect(lambda i:QDesktopServices.openUrl(QUrl.fromLocalFile(i.data(Qt.UserRole))))
        b=QPushButton("Open archive folder");b.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(config()["archive"]["root"])))
        v.addWidget(self.image_list,1);v.addWidget(b,0,Qt.AlignLeft);return w
    def tab_satellites(self):
        w=QWidget();self.sat_box=QVBoxLayout(w);self.sat_box.addWidget(QLabel("Select a satellite to track now and arm its next visible pass. Transmission is never guaranteed."))
        self.sat_buttons=QWidget();self.sat_box.addWidget(self.sat_buttons);self.sat_box.addWidget(QLabel("Downlink presets (load only):"))
        self.sat_presets=QWidget();self.sat_box.addWidget(self.sat_presets)
        mode=QHBoxLayout();mode.addWidget(QLabel("Decoder mode"));self.mode_combo=QComboBox();mode.addWidget(self.mode_combo,1);self.sat_box.addLayout(mode);self.sat_box.addStretch()
        return scroll(w)
    def tab_ham(self):
        w=QWidget();v=QVBoxLayout(w);v.addWidget(QLabel("Choose a ham-band SSTV frequency to listen. While listening, another choice retunes directly. Recording starts off."))
        self.ham_buttons=QWidget();v.addWidget(self.ham_buttons)
        row=QHBoxLayout()
        self.record_btn=QPushButton("Start recording",checkable=True);self.record_btn.clicked.connect(lambda on:self.act(control.set_recording,(on,)))
        for text,fn in (("Start listening",control.listen),("Return to satellite tracking",control.stop_listen)):
            b=QPushButton(text);b.clicked.connect(lambda _=False,f=fn:self.act(f));row.addWidget(b)
        row.addWidget(self.record_btn);row.addStretch();v.addLayout(row)
        v.addWidget(QLabel("Listening continues until stopped or a satellite pass is due."));v.addStretch();return scroll(w)
    def tab_events(self):
        w=QWidget();v=QVBoxLayout(w);top=QHBoxLayout();b=QPushButton("Check public sources now");b.clicked.connect(lambda:self.act(control.discover))
        top.addWidget(QLabel("Discovery never activates an event. Approve each date block separately; explicit UTC offsets are required."),1);top.addWidget(b);v.addLayout(top)
        self.events=QVBoxLayout();box=QWidget();box.setLayout(self.events);v.addWidget(box);self.sources=QLabel();self.sources.setWordWrap(True);v.addWidget(self.sources);v.addStretch()
        return scroll(w)
    def tab_keps(self):
        w=QWidget();v=QVBoxLayout(w);top=QHBoxLayout();b=QPushButton("Refresh Keps now");b.clicked.connect(lambda:self.act(control.refresh))
        top.addWidget(QLabel("Automatic once a day; each satellite is downloaded at most once a day. A valid cached orbit survives a download failure."),1);top.addWidget(b);v.addLayout(top)
        self.keps=QTableWidget(0,5);self.keps.setHorizontalHeaderLabels(["Satellite","NORAD","Fresh","Epoch (UTC)","Last check"]);self.keps.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.keps.setEditTriggers(QTableWidget.NoEditTriggers);v.addWidget(self.keps,1);return w
    def tab_settings(self):
        w=QWidget();v=QVBoxLayout(w);self.fields={}
        labels={"location_configured":"Location is set","grid_square":"Grid square (sets lat/lon)","radio_horizon_degrees":"Radio horizon (°)","elevation_m":"Elevation (m)","timezone":"Time zone (blank = computer's)",
                "shared_stream":"Shared tracker feed","continuous_norad_id":"Track when idle (NORAD)","device_serial":"Receiver serial (RTL-SDR: serial or index)","sdr_driver":"SDR receiver type","sdr_args":"Extra SoapySDR arguments","bias_tee":"Bias-T power (LNA on the coax)","gain_db":"Gain (dB)","ppm":"Frequency correction (ppm)"}
        for table,keys in control.SETTINGS.items():
            box=QGroupBox(table.title());form=QFormLayout(box)
            for key,(kind,*_) in keys.items():
                widget=QCheckBox() if kind is bool else QComboBox() if key in ("gain_mode","sdr_driver") else QLineEdit()
                if key=="gain_mode":widget.addItems(["auto","manual"])
                if key=="sdr_driver":
                    import sdr_devices;widget.addItems(sdr_devices.DRIVERS);widget.setEditable(True)
                    widget.setToolTip("auto picks the receiver that is plugged in (RTL-SDR first). Other types need SoapySDR and its module.")
                if key=="bias_tee":widget.setToolTip("Sends DC power up the antenna coax to an LNA or other inline gear while receiving. "
                    "Leave off unless something on the coax needs power: it can damage gear that shorts DC. Switched off when the receiver stops.")
                self.fields[(table,key)]=widget;form.addRow(labels.get(key,key.replace("_"," ").capitalize()),widget)
            if table=="receiver":
                row=QHBoxLayout();self.sdr_info=QLabel("Receiver: detecting…");self.sdr_info.setWordWrap(True)
                b=QPushButton("Detect receivers");b.clicked.connect(self.detect_sdr);row.addWidget(self.sdr_info,1);row.addWidget(b);form.addRow(row)
            v.addWidget(box)
        save=QPushButton("Save settings");save.clicked.connect(self.save_settings);v.addWidget(save,0,Qt.AlignLeft)
        mail=QGroupBox("Email notices");f=QFormLayout(mail);self.mail={k:QLineEdit() for k in ("sender","recipient","host","port","password")}
        self.mail["password"].setEchoMode(QLineEdit.Password);self.mail["password"].setPlaceholderText("leave blank to keep the saved password");self.mail_on=QCheckBox("Send email notices")
        for k,wid in self.mail.items():f.addRow(k.title() if k!="password" else "App password",wid)
        f.addRow(self.mail_on);b=QPushButton("Save email settings");b.clicked.connect(self.save_email);f.addRow(b);v.addWidget(mail);v.addStretch()
        self.load_settings();self.detect_sdr();return scroll(w)
    def tab_station(self):
        w=QWidget();v=QVBoxLayout(w)
        buttons=[];self.autostart=QCheckBox("Start station at login");self.save_wav=QCheckBox("Record pass audio (turn off to save space; images still decode)")
        for text,fn in (("Start engine",self.start_engine),
                        ("Stop engine (release SDR)",self.stop_engine),("Station speakers on",lambda:self.act(control.speaker,(True,))),
                        ("Station speakers off",lambda:self.act(control.speaker,(False,))),("Run checks",self.run_doctor),
                        ("Open station folder",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(HOME)))),
                        ("Open logs",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(HOME/"data/logs"))))):
            b=QPushButton(text);b.clicked.connect(fn);buttons.append(b)
        v.addWidget(grid(buttons,4))
        from satmachine import autostart
        self.autostart.setChecked(autostart.enabled());self.autostart.toggled.connect(lambda on:self.act(autostart.enable if on else autostart.disable,then=lambda r:self.statusBar().showMessage(str(r),8000)))
        self.save_wav.toggled.connect(lambda on:self.act(control.set_save_wav,(on,)))
        lvl=QHBoxLayout();self.speaker_level=QSlider(Qt.Horizontal);self.speaker_level.setRange(0,100);self.speaker_level.setMaximumWidth(200)
        self.speaker_level.sliderReleased.connect(lambda:self.act(control.speaker,(None,self.speaker_level.value()/100)))
        lvl.addWidget(QLabel("Station speaker level"));lvl.addWidget(self.speaker_level);lvl.addStretch()
        for x in (self.autostart,self.save_wav):v.addWidget(x)
        row=QHBoxLayout();self.on_close=QComboBox()
        for text,value in (("Ask me","ask"),("Keep receiving in the background","keep"),("Stop the station and release the SDR","stop")):self.on_close.addItem(text,value)
        self.on_close.setCurrentIndex(self.on_close.findData(control.on_close()))
        self.on_close.activated.connect(lambda _:self.act(control.set_on_close,(self.on_close.currentData(),)))
        row.addWidget(QLabel("When this window closes"));row.addWidget(self.on_close);row.addStretch();v.addLayout(row)
        v.addLayout(lvl);self.engine_info=QLabel();self.engine_info.setWordWrap(True);v.addWidget(self.engine_info)
        self.doctor=QPlainTextEdit(readOnly=True);self.doctor.setPlaceholderText("Run checks to test the installation (the radio is never opened).");v.addWidget(self.doctor,1)
        update_ui.add_controls(self,v)
        v.addWidget(QLabel(f"SATMACHINE {satmachine.__version__} · GPL-3.0-or-later · receive only · station folder {HOME}"));return w

    # ---- refreshers ------------------------------------------------------------
    def refresh_status(self):
        self.clock.setText(dt.datetime.now(local_zone()).strftime("%a %d %b %H:%M:%S %Z  "))
        self.audio_status.setText(self.player.status if self.player.playing else "Sound off")
        self.act(lambda:(control.status(),control.decode()),then=self.show_status,quiet=True)
    def show_status(self,pair):
        s,d=pair;self.status_data=s;state=s.get("state","idle")
        self.cards["state"].set(state.upper(),s.get("receiver_note") or s.get("spectrum_kind") or ("Station engine stopped" if not s.get("engine_running") else "Continuous tracking"),"#80e6b8" if state in ("tracking","recording","monitoring") else "#f0b070" if s.get("receiver_error") else None)
        self.cards["target"].set(s.get("satellite","—"),"NORAD "+str(s.get("norad_id") or "—"))
        self.cards["freq"].set(mhz(s.get("tuned_frequency_hz") or s.get("planned_frequency_hz") or s.get("last_tuned_frequency_hz")),"Nominal "+mhz(s.get("nominal_frequency_hz")))
        self.cards["doppler"].set("—" if s.get("doppler_hz") is None else f"{s['doppler_hz']:+,} Hz")
        el=s.get("elevation_degrees");self.cards["elev"].set("—" if el is None else f"{el:.1f}°","Above radio horizon" if s.get("above_horizon") else "Below horizon" if el is not None else "—")
        self.cards["rms"].set("—" if s.get("signal_rms_dbfs") is None else f"{s['signal_rms_dbfs']:.1f}")
        self.spectrum.set_data(s.get("spectrum_dbfs"),s.get("spectrum_span_hz"),s.get("spectrum_kind",""))
        self.statusline.setText(f"Next pass: {s.get('next_pass_local','none scheduled')}   ·   engine {'running' if s.get('engine_running') else 'STOPPED'}   ·   "
                                f"receiver {getattr(self,'sdr_receiver','…')}   ·   email {s.get('email_status')}   ·   {s.get('free_gib',0):.1f} GiB free   ·   time zone {s.get('timezone')}")
        self.record_btn.setChecked(state=="recording" and bool(s.get("terrestrial")));self.record_btn.setText("Stop recording" if self.record_btn.isChecked() else "Start recording")
        self.save_wav.blockSignals(True);self.save_wav.setChecked(bool(s.get("next_pass_save_audio")));self.save_wav.blockSignals(False)
        if not self.speaker_level.isSliderDown():self.speaker_level.setValue(round(100*s.get("station_volume",.7)))
        kids=s.get("engine",{}).get("children",{})
        self.engine_info.setText("Processes: "+", ".join(f"{n} {'✓' if c['running'] else '–'}" for n,c in sorted(kids.items())) if kids else "Station engine is not running.")
        self.decode_status.setText(" · ".join(str(x) for x in (d.get("status"),d.get("mode"),f"{d['progress_percent']}%" if d.get("progress_percent") is not None else None) if x))
        path=d.get("_path")
        if path and path!=getattr(self,"_preview_path",None) or (path and Path(path).stat().st_mtime!=getattr(self,"_preview_mtime",0)):
            pix=QPixmap(path)
            if not pix.isNull():
                self.preview.setPixmap(pix.scaled(self.preview.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation));self._preview_path=path;self._preview_mtime=Path(path).stat().st_mtime
    def refresh_map(self):
        def show(g):
            self.map.set_payload(g)
            if g and "latitude_deg" in g:
                self.map_info.setText(f"{g['satellite']}  ·  {g['latitude_deg']:.2f}°, {g['longitude_deg']:.2f}°  ·  alt {g['altitude_km']:.0f} km  ·  "
                                      f"from station el {g['station_elevation_deg']:.1f}° az {g['station_azimuth_deg']:.0f}°  ·  Keps {'fresh' if g['tle_fresh'] else 'STALE'}")
        def get():
            try:return control.globe()
            except Exception as exc:return {"error":"Orbital position unavailable: "+str(exc)}
        self.act(get,then=show,quiet=True)
    def refresh_images(self):
        def show(paths):
            names=[str(p) for p in paths]
            if names==getattr(self,"_images",None):return
            self._images=names;self.image_list.clear()
            for p in paths:
                item=QListWidgetItem(QIcon(str(p)),p.name[-40:]);item.setData(Qt.UserRole,str(p.resolve()));self.image_list.addItem(item)
        self.act(control.images,(24,),then=show,quiet=True)
    def refresh_controls(self):
        self.act(control.controls,then=self.show_controls,quiet=True)
    def show_controls(self,data):
        self.controls_data=data
        sats=[];pres=[];hams=[]
        for s in data.get("satellites",[]):
            b=QPushButton(f"{s['name']}\n{'Keps fresh' if s.get('orbit_fresh') else 'Keps stale'}");b.clicked.connect(lambda _=False,n=s["norad_id"]:self.act(control.track,(n,None,self.mode_combo.currentData())))
            b.setEnabled(bool(s.get("orbit_fresh")))
            if not s.get("orbit_fresh"):b.setToolTip("Needs fresh orbital elements: they download when the engine starts (Keps tab)")
            sats.append(b)
        for p in data.get("presets",[]):
            label=f"{p.get('band') or p['name']}\n{p['frequency_hz']/1e6:.3f} {p['modulation']}"
            b=QPushButton(label);b.setToolTip(p.get("notes",""))
            if p["kind"]=="satellite":b.clicked.connect(lambda _=False,i=p["id"]:self.act(control.preset,(None,i,self.mode_combo.currentData())));pres.append(b)
            else:b.clicked.connect(lambda _=False,i=p["id"]:self.act(control.tune_ham,(i,self.mode_combo.currentData())));hams.append(b)
        for holder,items,cols in ((self.sat_buttons,sats,4),(self.sat_presets,pres,4),(self.ham_buttons,hams,5)):
            old=holder.layout()
            if old is None:holder.setLayout(QVBoxLayout());old=holder.layout()
            while old.count():old.takeAt(0).widget().deleteLater()
            old.addWidget(grid(items,cols))
        if self.mode_combo.count()==0:
            self.mode_combo.addItem("Preset / event default",None);self.mode_combo.addItem("Auto (VIS detection)","Auto")
            for m in data.get("decoder_modes",[]):self.mode_combo.addItem(f"{m['name']} ({m['backend']})",m["id"])
        while self.events.count():self.events.takeAt(0).widget().deleteLater()
        for c in data.get("candidates",[]):
            box=QGroupBox(f"{c['satellite']} · {c['date_text']}");f=QFormLayout(box);edits={}
            for key in ("start_utc","end_utc","frequency_hz","mode"):
                edits[key]=QLineEdit("" if c.get(key) is None else str(c[key]));f.addRow(key,edits[key])
            f.addRow(QLabel(f"Source: <a href='{c['source_url']}'>{c.get('source_title') or c['source_url']}</a> · warnings: {c.get('warnings')}",openExternalLinks=True,wordWrap=True))
            row=QHBoxLayout();ok=QPushButton("Approve");no=QPushButton("Dismiss");row.addWidget(ok);row.addWidget(no);row.addStretch();f.addRow(row)
            ok.clicked.connect(lambda _=False,i=c["id"],e=edits:self.act(control.review,(i,"approve",{k:w.text().strip() or None for k,w in e.items()}),then=lambda r:self.refresh_controls()))
            no.clicked.connect(lambda _=False,i=c["id"]:self.act(control.review,(i,"dismiss"),then=lambda r:self.refresh_controls()))
            self.events.addWidget(box)
        if not data.get("candidates"):self.events.addWidget(QLabel("No discovered events waiting for review."))
        self.sources.setText("\n".join(f"{s['checked_utc']}  {s['outcome']}  {s.get('detail') or s['url']}" for s in data.get("sources",[])))
        sats=data.get("satellites",[]);self.keps.setRowCount(len(sats))
        for r,s in enumerate(sats):
            check=s.get("orbit_check") or {}
            for col,val in enumerate((s["name"],s["norad_id"],"yes" if s.get("orbit_fresh") else "NO",s.get("orbit_epoch_utc") or "—",f"{check.get('checked_utc','—')} {check.get('outcome','')}")):
                self.keps.setItem(r,col,QTableWidgetItem(str(val)))

    # ---- actions -------------------------------------------------------------
    def toggle_listen(self,on):
        if on:self.player.start();self.listen_btn.setText("Stop listening on this computer")
        else:self.player.stop();self.listen_btn.setText("Listen on this computer")
    def load_settings(self):
        try:cfg=control.load_settings()
        except Exception as exc:self.statusBar().showMessage("Settings unreadable: "+str(exc));return
        for (table,key),w in self.fields.items():
            value=cfg.get(table,{}).get(key,"")
            if isinstance(w,QCheckBox):w.setChecked(bool(value))
            elif isinstance(w,QComboBox):w.setCurrentText(str(value))
            else:w.setText(str(value))
        self.loaded_grid=str(cfg.get("station",{}).get("grid_square",""))
        mail=control.email_settings()
        for k in ("sender","recipient","host","port"):self.mail[k].setText(str(mail.get(k,"")))
        self.mail_on.setChecked(bool(mail.get("enabled")))
    def detect_sdr(self):
        """Runs at start (first run included) and on demand; never opens the radio."""
        self.sdr_info.setText("Receiver: detecting…")
        self.act(control.sdr_receivers,then=self.show_sdr,quiet=True)
    def show_sdr(self,s):
        c=s["choice"];found=", ".join(d["label"] for d in s["devices"]) or "none plugged in"
        self.sdr_receiver=c["label"]
        note="" if c["backend"]=="rtl" or s["soapysdr"] else "  ·  SoapySDR is not installed: see README"
        self.sdr_info.setText(f"Using: {c['label']} ({c['reason']})\nFound: {found}{note}")
    def save_settings(self):
        updates={}
        for (table,key),w in self.fields.items():
            updates.setdefault(table,{})[key]=w.isChecked() if isinstance(w,QCheckBox) else w.currentText() if isinstance(w,QComboBox) else w.text()
        grid=updates.get("station",{}).get("grid_square","").strip()
        if grid and grid.lower()!=getattr(self,"loaded_grid","").lower():   # a new grid square replaces lat/lon
            self.act(lambda:(control.save_settings(updates),control.set_grid(grid))[1],then=lambda r:(self.load_settings(),self.detect_sdr()))
        else:self.act(control.save_settings,(updates,),then=lambda r:(self.load_settings(),self.detect_sdr()))
    def ask_location(self):
        """First start with no location: ask for a grid square (Cancel skips until next start)."""
        try:
            if control.location()[0]:return False
        except Exception:return False
        prompt="Enter your Maidenhead grid square (4, 6 or 8 characters, e.g. EM10 or EM10dg).\nSATMACHINE uses its centre to predict passes and track satellites.\nCancel to skip; you can also enter latitude/longitude in Settings."
        text=""
        while True:
            text,ok=QInputDialog.getText(self,"Station location",prompt,text=text)
            if not ok or not text.strip():return False
            try:self.statusBar().showMessage(control.set_grid(text)["message"]);self.load_settings();return True
            except ValueError as exc:prompt=str(exc)+"\n\nTry again, or Cancel to skip."
    def save_email(self):
        m={k:w.text().strip() for k,w in self.mail.items()}
        self.act(control.setup_email,(m["sender"],m["recipient"],m["host"] or "smtp.gmail.com",m["port"] or 465,m["password"] or None,self.mail_on.isChecked()),then=lambda r:self.mail["password"].clear())
    def run_doctor(self):
        self.doctor.setPlainText("Checking…")
        self.act(control.doctor,then=lambda rows:self.doctor.setPlainText("\n".join(f"{'✓' if ok else '✗'}  {name}: {detail}" for name,ok,detail in rows)))
    def start_engine(self,quiet=False):
        self.engine_starting=True
        def boot():
            try:
                if control.start_engine():                # a cold start can outlast start_engine's own wait
                    end=time.monotonic()+30
                    while not self.closing and not control.engine_present() and time.monotonic()<end:time.sleep(.2)
            finally:self.engine_starting=False
        self.act(boot,then=lambda _:quiet or self.statusBar().showMessage("Engine running",5000),quiet=quiet)
    def stop_engine(self):
        self.statusBar().showMessage("Stopping the station and releasing the SDR…");self.act(control.stop_engine)

    # ---- closing: the engine is a separate process that holds the SDR --------
    def session_ending(self,*_):self.session_end=time.monotonic()
    def ask_close(self):
        """'keep', 'stop' or None (stay open)."""
        s=self.status_data;box=QMessageBox(self);box.setWindowTitle("Close SATMACHINE");box.setIcon(QMessageBox.Question)
        box.setText("Keep the station receiving after this window closes?")
        note="In the background it still receives scheduled passes, but no other program can use the SDR.\n\nStopping releases the SDR. Passes are not received until SATMACHINE is opened again"
        try:
            from satmachine import autostart
            if autostart.enabled():note+=" or you next log in"
        except OSError:pass
        note+="."
        if s.get("state")=="recording":note+="\n\nA reception is running now; stopping cuts it short."
        elif s.get("next_pass_local"):note+=f"\n\nNext pass: {s['next_pass_local']}."
        box.setInformativeText(note);remember=QCheckBox("Do this every time (change it in the Station tab)");box.setCheckBox(remember)
        keep=box.addButton("Keep receiving",QMessageBox.AcceptRole);stop=box.addButton("Stop and release SDR",QMessageBox.DestructiveRole)
        cancel=box.addButton(QMessageBox.Cancel);box.setDefaultButton(keep);box.setEscapeButton(cancel);box.exec()
        choice={keep:"keep",stop:"stop"}.get(box.clickedButton())
        if choice and remember.isChecked():
            try:control.set_on_close(choice)
            except OSError as exc:self.statusBar().showMessage("Choice not saved: "+str(exc),10000)
        return choice
    def stop_and_close(self):
        """Close only after the engine has really let go of the SDR."""
        self.closing=True;wait=QProgressDialog("Stopping the station and releasing the SDR…","",0,0,self)
        wait.setWindowTitle("SATMACHINE");wait.setCancelButton(None);wait.setWindowModality(Qt.WindowModal);wait.setMinimumDuration(0);wait.show()
        def finish(error=None):
            wait.close()
            if error:QMessageBox.warning(self,"SATMACHINE",error)
            self.close_mode="keep";self.close()
        self.pool.start(Task(self.bridge,control.stop_engine,(90,30 if self.engine_starting else 0),lambda _:finish(),finish))
    def closeEvent(self,event):
        mode=self.close_mode
        if mode is None:
            if self.closing:event.ignore();return            # already stopping
            if time.monotonic()-self.session_end<60 and self.session_end:mode="keep"      # logging out: never hold it up
            elif not (self.engine_starting or control.engine_present()):mode="keep"      # nothing holds the SDR
            else:
                mode=control.on_close()
                if mode=="ask":mode=self.ask_close()
            if mode!="keep":
                event.ignore()
                if mode=="stop":self.stop_and_close()
                return
        self.closing=True;self.player.stop();self.pool.waitForDone(3000);super().closeEvent(event)

def main(argv=None):
    if os.name=="nt":
        try:
            import ctypes;ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SATMACHINE.Station")
        except Exception:pass
    app=QApplication.instance() or QApplication(argv or sys.argv[:1])
    app.setApplicationName("SATMACHINE");app.setStyleSheet(STYLE)
    if ICON.exists():app.setWindowIcon(QIcon(str(ICON)))
    window=MainWindow();window.show()
    QTimer.singleShot(0,window.ask_location)
    return app.exec()
