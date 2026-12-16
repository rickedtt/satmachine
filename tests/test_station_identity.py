"""Offline: station call sign/place come from config and are HTML-escaped. No network/devices.
    PYTHONPATH=src:vendor/sstv python tests/test_station_identity.py
"""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import dashboard
from station import station_identity

class Identity(unittest.TestCase):
    def test_configured_identity(self):
        html=dashboard.page({"station":{"callsign":"N0CALL","place":"Springfield · fixed antenna"}})
        self.assertIn("<title>SATMACHINE · N0CALL</title>",html)
        self.assertIn("N0CALL / Ground station",html)
        self.assertIn("N0CALL · SPRINGFIELD · FIXED ANTENNA",html)
        self.assertNotIn("{{",html);self.assertNotIn("KN4EWT",html)
    def test_unset_identity_is_generic(self):
        html=dashboard.page({"station":{}})
        self.assertIn("<title>SATMACHINE</title>",html);self.assertIn("RECEIVE-ONLY GROUND STATION",html)
        self.assertNotIn("{{",html);self.assertNotIn("KN4EWT",html)
    def test_values_are_escaped(self):
        html=dashboard.page({"station":{"callsign":"<script>x</script>"}})
        self.assertNotIn("<script>x",html);self.assertIn("&lt;script&gt;",html)
    def test_helper(self):
        self.assertEqual(station_identity({"station":{"callsign":" K1ABC ","place":"Town"}}),("K1ABC","Town"))
        self.assertEqual(station_identity({}),("",""))

if __name__=="__main__":unittest.main(verbosity=2)
