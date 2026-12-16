# PyInstaller spec: SATMACHINE.exe (windowed) and satmachine-cli.exe (console) in one folder.
# Build on Windows from the repository root:  pyinstaller packaging/windows/satmachine.spec
import glob,os
from PyInstaller.utils.hooks import collect_data_files,collect_submodules

REPO=os.path.abspath(os.path.join(SPECPATH,"..",".."))
PATHEX=[os.path.join(REPO,p) for p in ("src","vendor/sstv","vendor/open-sstv-rx/src")]+[REPO]
station_modules=[os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(REPO,"src","*.py"))]
import sys;sys.path[:0]=PATHEX
hidden=station_modules+collect_submodules("sstv")+collect_submodules("open_sstv")+collect_submodules("satmachine")+["tzdata"]
datas=[(os.path.join(REPO,"config",f),"satmachine/config") for f in os.listdir(os.path.join(REPO,"config")) if not f.endswith((".bak",)) and f not in ("station.toml","mail.toml")]
datas+=[(os.path.join(REPO,"static","globe",f),"satmachine/static/globe") for f in os.listdir(os.path.join(REPO,"static","globe"))]
datas+=[(os.path.join(REPO,"static",f),"satmachine/static") for f in os.listdir(os.path.join(REPO,"static")) if f.endswith(".js")]
datas+=[(os.path.join(REPO,"satmachine","gui","icon.png"),"satmachine/gui"),(os.path.join(REPO,"LICENSE"),"satmachine")]
datas+=collect_data_files("skyfield")+collect_data_files("tzdata")
ICON=os.path.join(SPECPATH,"satmachine.ico")

a=Analysis([os.path.join(SPECPATH,"entry.py")],pathex=PATHEX,datas=datas,hiddenimports=hidden,excludes=["tkinter","matplotlib","IPython"],noarchive=False)
pyz=PYZ(a.pure)
# UTF-8 mode: text files and pipes default to UTF-8, not the Windows code page (cp1252).
UTF8=[("X utf8_mode=1",None,"OPTION")]
gui=EXE(pyz,a.scripts,UTF8,exclude_binaries=True,name="SATMACHINE",icon=ICON,console=False,upx=False)
cli=EXE(pyz,a.scripts,UTF8,exclude_binaries=True,name="satmachine-cli",icon=ICON,console=True,upx=False)
COLLECT(gui,cli,a.binaries,a.datas,name="SATMACHINE",upx=False)
