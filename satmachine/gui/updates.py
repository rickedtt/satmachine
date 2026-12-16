"""'Check for updates' for the desktop window (see satmachine/updater.py)."""
import subprocess,sys,time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QCheckBox,QHBoxLayout,QLabel,QMessageBox,QPushButton
from satmachine import updater

FIRST_CHECK_MS=30_000            # let the window settle before the daily check
RECHECK_MS=6*3600*1000           # re-test whether a daily check is due while the window stays open

def add_controls(win,layout):
    """Station tab row: 'Check for updates' button and the daily-check switch."""
    row=QHBoxLayout();button=QPushButton("Check for updates");button.clicked.connect(lambda:check_now(win))
    auto=QCheckBox("Check for updates daily");auto.setChecked(bool(updater.settings()["auto_check"]))
    auto.toggled.connect(lambda on:updater.save_settings(auto_check=on))
    win.update_status=QLabel("");row.addWidget(button);row.addWidget(auto);row.addWidget(win.update_status);row.addStretch()
    layout.addLayout(row);win.update_auto=auto

def start_periodic(win):
    def tick():win.act(updater.periodic_check,then=lambda info:info and offer(win,info),quiet=True)
    QTimer.singleShot(FIRST_CHECK_MS,win,tick)
    t=QTimer(win);t.timeout.connect(tick);t.start(RECHECK_MS)

def check_now(win):
    win.update_status.setText("Checking…")
    def done(info):
        updater.save_settings(last_check=time.time())
        if info["newer"]:win.update_status.setText(f"{info['latest']} available");offer(win,info)
        else:win.update_status.setText(f"Up to date ({info['current']})")
    win.act(updater.check,then=done)

def offer(win,info):
    if info["kind"] in ("source","frozen") or not info["asset"]:
        QMessageBox.information(win,"SATMACHINE update",f"SATMACHINE {info['latest']} is available (you have {info['current']}).\n\n"
                                f"Automatic install is not available for this copy. Download it from:\n{info['url']}");return
    box=QMessageBox(win);box.setWindowTitle("SATMACHINE update");box.setIcon(QMessageBox.Information)
    box.setText(f"SATMACHINE {info['latest']} is available (you have {info['current']}).")
    box.setInformativeText("Install it now? The download is checked against the release's SHA-256 list, the station engine is stopped "
                           "for the update, and your settings, images and recordings are kept.")
    if info["release"].get("notes"):box.setDetailedText(info["release"]["notes"][:4000])
    install=box.addButton("Install now",QMessageBox.AcceptRole);skip=box.addButton("Skip this version",QMessageBox.RejectRole);box.addButton("Later",QMessageBox.RejectRole)
    box.exec()
    if box.clickedButton() is skip:updater.save_settings(skip=info["latest"])
    elif box.clickedButton() is install:run_install(win,info)

def run_install(win,info):
    def log(msg):win.bridge.deliver.emit(win.update_status.setText,msg)
    def done(result):
        if result=="exit":QApplication.quit();return
        if QMessageBox.question(win,"SATMACHINE update",f"Updated to {info['latest']}. Restart the window now?")==QMessageBox.Yes:
            subprocess.Popen([sys.executable,"-m","satmachine","gui"],start_new_session=True);QApplication.quit()
    win.update_status.setText("Updating…");win.act(updater.install,(info,None,log),then=done)
