import unittest,sys,sqlite3,tempfile,datetime as dt,subprocess,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import numpy as np
import fixed_clock
import station,reliability,receive,workers

class TestConnection(sqlite3.Connection):
    def close(self): pass

class Checks(unittest.TestCase):
    def test_tuner_auto_gain_disables_digital_agc_and_does_not_force_manual_gain(self):
        import struct
        class Sock:
            def __init__(self):self.sent=[]
            def sendall(self,data):self.sent.append(struct.unpack(">BI",data))
        sock=Sock();self.assertEqual(receive.configure_gain(sock,{"gain_mode":"auto","gain_db":28}),"auto")
        self.assertEqual(sock.sent,[(8,0),(3,0)])
    def test_manual_gain_remains_available(self):
        import struct
        class Sock:
            def __init__(self):self.sent=[]
            def sendall(self,data):self.sent.append(struct.unpack(">BI",data))
        sock=Sock();receive.configure_gain(sock,{"gain_mode":"manual","gain_db":28})
        self.assertEqual(sock.sent,[(8,0),(3,1),(4,280)])
    def test_shared_feed_always_starts_on_an_iq_pair(self):
        from continuous import align_iq_bytes
        tail=b"";out=[];data=bytes(range(255))*7
        for i in range(0,len(data),17):
            raw,tail=align_iq_bytes(tail,data[i:i+17]);self.assertEqual(len(raw)%2,0);out.append(raw)
        self.assertEqual(b"".join(out),data[:len(data)//2*2]);self.assertEqual(tail,data[len(data)//2*2:])
    def test_continuous_tracking_has_a_target_without_visible_passes(self):
        from continuous import select_target
        class Empty:
            def execute(self,*a,**k):return self
            def fetchone(self):return None
        cfg={"receiver":{"continuous_norad_id":57172},"satellites":[{"norad_id":57172,"frequency_hz":437625000,"name":"UMKA-1"}]}
        self.assertEqual(select_target(Empty(),cfg,station.utcnow()),(57172,437625000,"UMKA-1"))
    def test_tcp_odd_reads_preserve_all_iq_pairs(self):
        data=bytes(range(256))*13;expected=receive.IQPairs().feed(data);p=receive.IQPairs();out=[]
        cuts=[1,7,2,99,3,655,1,111]
        i=0
        while i<len(data):
            n=cuts[len(out)%len(cuts)];out.append(p.feed(data[i:i+n]));i+=n
        np.testing.assert_array_equal(np.concatenate(out),expected);self.assertEqual(p.tail,b"")
    def test_fragmented_header(self):
        class Sock:
            def __init__(self):self.parts=[b"R",b"TL",b"0",b"1234",b"5678"]
            def recv(self,n):return self.parts.pop(0)
        self.assertEqual(receive.recv_exact(Sock(),12),b"RTL012345678")
    def test_orbit_epoch_rejected_even_if_fetched_today(self):
        c=sqlite3.connect("file:"+str(station.DB_PATH)+"?mode=ro",uri=True);c.row_factory=sqlite3.Row
        tle=dict(c.execute("SELECT * FROM tle WHERE norad_id=57172").fetchone());c.close()
        self.assertTrue(reliability.fresh(tle));tle["line1"]=tle["line1"][:18]+"26001.00000000"+tle["line1"][32:]
        self.assertFalse(reliability.fresh(tle))
    def test_refresh_is_idempotent_and_break_excluded(self):
        c=sqlite3.connect(":memory:",factory=TestConnection);c.row_factory=sqlite3.Row
        source=sqlite3.connect("file:"+str(station.DB_PATH)+"?mode=ro",uri=True);source.backup(c);source.close()
        with patch.object(reliability,"db",return_value=c):
            reliability.rebuild_passes(None);before=[tuple(r) for r in c.execute("SELECT * FROM passes ORDER BY id")]
            reliability.rebuild_passes(None);after=[tuple(r) for r in c.execute("SELECT * FROM passes ORDER BY id")]
        self.assertEqual(before,after)
        from zoneinfo import ZoneInfo
        for r in c.execute("SELECT p.aos_utc FROM passes p JOIN events e ON e.id=p.event_id WHERE e.status='active' AND p.status='scheduled'"):
            date=station.parse_time(r[0]).astimezone(ZoneInfo("America/Chicago")).strftime("%Y-%m-%d")
            self.assertNotIn(date,["2026-12-17","2026-12-18"])
    def test_dead_running_pass_retried_without_touching_real_services(self):
        c=sqlite3.connect(":memory:",factory=TestConnection);c.row_factory=sqlite3.Row
        s=sqlite3.connect("file:"+str(station.DB_PATH)+"?mode=ro",uri=True);s.backup(c);s.close()
        # Seed passes in the isolated in-memory fixture, never from live history.
        with patch.object(reliability,"db",return_value=c):reliability.rebuild_passes(None)
        row=c.execute("SELECT * FROM passes WHERE status='scheduled' ORDER BY aos_utc DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row,"offline fixture must contain a scheduled pass")
        c.execute("UPDATE passes SET status='running' WHERE id=?",(row["id"],));c.commit()
        now=station.parse_time(row["record_start_utc"])+dt.timedelta(seconds=5)
        import process_registry
        with patch.object(reliability,"db",return_value=c),patch.object(reliability,"utcnow",return_value=now),patch.object(reliability,"unit_active",return_value=False),patch.object(process_registry,"start") as start:
            reliability.tick(None)
        self.assertEqual(c.execute("SELECT status FROM passes WHERE id=?",(row["id"],)).fetchone()[0],"running")
        start.assert_called_once_with(f"pass-{row['id']}","receive","--pass-id",str(row["id"]))
        self.assertEqual(c.execute("SELECT attempts FROM pass_attempts WHERE pass_id=?",(row["id"],)).fetchone()[0],1)
    def test_email_retry_and_local_duplicate_prevention(self):
        with tempfile.TemporaryDirectory() as tmp:
            c=sqlite3.connect(":memory:",factory=TestConnection);c.row_factory=sqlite3.Row
            c.execute("CREATE TABLE messages(key TEXT PRIMARY KEY,kind TEXT,payload TEXT,attachment TEXT,state TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,next_utc TEXT,last_error TEXT,sent_utc TEXT)")
            p=Path(tmp)/"credential";p.write_text("fake-test-only",encoding="utf-8")
            cfg={"enabled":True,"password_file":str(p)}
            workers.enqueue(c,"one","test",{});workers.enqueue(c,"one","test",{})
            self.assertEqual(c.execute("SELECT count(*) FROM messages").fetchone()[0],1)
            with patch.object(workers,"mail_config",return_value=cfg):
                def fail(row,cfg):raise OSError("simulated offline")
                workers.mail_tick(c,fail)
                row=c.execute("SELECT * FROM messages").fetchone();self.assertEqual(row["state"],"pending");self.assertEqual(row["attempts"],1)
                c.execute("UPDATE messages SET next_utc='2000-01-01T00:00:00Z'");c.commit()
                sent=[];workers.mail_tick(c,lambda r,cfg:sent.append(r["key"]));workers.mail_tick(c,lambda r,cfg:sent.append(r["key"]))
                self.assertEqual(sent,["one"]);self.assertEqual(c.execute("SELECT state FROM messages").fetchone()[0],"sent")
if __name__=="__main__":unittest.main(verbosity=2)
