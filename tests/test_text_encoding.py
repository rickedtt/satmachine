"""Every text file read/write names its encoding (regression: Windows defaults to cp1252,
and a UTF-8 station.toml crashed the program at start). FILE-ONLY: parses source, runs nothing.
    PYTHONPATH=src python tests/test_text_encoding.py
"""
import ast,os,subprocess,sys,tempfile,unittest
from pathlib import Path
REPO=Path(__file__).resolve().parents[1]
NOT_FILES={"os","wave","sf","soundfile","Image","tarfile","zipfile","gzip","webbrowser","sd","sounddevice","subprocess","io","codecs"}

def unencoded(path):
    """Calls to open/Path.open/read_text/write_text in text mode without encoding=, and text=True subprocesses."""
    found=[]
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(n,ast.Call) or any(k.arg in ("encoding",None) for k in n.keywords):continue
        fn=n.func;name=fn.id if isinstance(fn,ast.Name) else fn.attr if isinstance(fn,ast.Attribute) else ""
        if name in ("read_text","write_text") and isinstance(fn,ast.Attribute):found.append(n.lineno)
        elif name=="open" and not (isinstance(fn,ast.Attribute) and isinstance(fn.value,ast.Name) and fn.value.id in NOT_FILES):
            args=n.args[1:] if isinstance(fn,ast.Name) else n.args
            mode=next((k.value for k in n.keywords if k.arg=="mode"),args[0] if args else None)
            if not (isinstance(mode,ast.Constant) and "b" in str(mode.value)):found.append(n.lineno)
        elif any(k.arg in ("text","universal_newlines") and getattr(k.value,"value",False) is True for k in n.keywords):found.append(n.lineno)
    return found

class TextEncoding(unittest.TestCase):
    def test_all_text_io_names_utf8(self):
        bad=[f"{p.relative_to(REPO)}:{line}" for d in ("src","satmachine") for p in sorted((REPO/d).rglob("*.py")) for line in unencoded(p)]
        self.assertEqual(bad,[],"text I/O without encoding=\"utf-8\"")
    def test_station_startup_reads_non_ascii_config_without_locale_default(self):
        """The crash itself: station.toml with non-ASCII text, read at start. EncodingWarning is an error,
        so any read that falls back to the locale code page (cp1252 on Windows) fails here on Linux too."""
        with tempfile.TemporaryDirectory() as home:
            env=dict(os.environ,SATMACHINE_HOME=home,PYTHONPATH=os.pathsep.join([str(REPO),str(REPO/"src")]))
            code=("import warnings,station,control\n"
                  "warnings.simplefilter('error',EncodingWarning)\n"
                  "station.ensure_home();p=station.CONFIG_PATH\n"
                  "p.write_text(p.read_text(encoding='utf-8').replace('place=\"\"','place=\"Z\\u00fcrich \\u00b7 \\u041c\\u043e\\u0441\\u043a\\u0432\\u0430\"'),encoding='utf-8')\n"
                  "print(ascii(station.station_identity()[1]));control.status();control.doctor()")
            out=subprocess.run([sys.executable,"-X","warn_default_encoding","-c",code],env=env,capture_output=True,encoding="utf-8",errors="replace")
            self.assertEqual(out.returncode,0,out.stderr[-3000:]);self.assertIn(ascii("Z\u00fcrich \u00b7 \u041c\u043e\u0441\u043a\u0432\u0430"),out.stdout)

if __name__=="__main__":unittest.main(verbosity=2)
