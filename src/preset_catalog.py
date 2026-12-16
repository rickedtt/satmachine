"""Source-backed ham-band and satellite presets; no transmitter controls."""
import json
from station import ROOT,config
def catalog():
 return json.loads((ROOT/"config/presets.json").read_text(encoding="utf-8"))
def all_presets():
 data=catalog();result=list(data["terrestrial"])
 for sat in data["satellites"]:
  key="sat-"+str(sat["norad_id"]) if sat.get("norad_id") else "sat-jamx01"
  result.append(dict(sat,id=key,kind="satellite",mode=sat["sstv_mode"]))
  if sat["name"]=="ISS":
   result.append(dict(sat,id="sat-25544-uhf",kind="satellite",frequency_hz=437550000,mode="Robot 36",notes="Recent ARISS Robot 36 events use 437.550 MHz; announcement frequency is authoritative"))
  if sat["name"]=="JAMX01":
   result.append(dict(sat,id="sat-jamx01-alt",kind="satellite",frequency_hz=435175000,mode="Robot 36",notes="AMSAT alternate listing; IARU identifies this as FM digipeater downlink, not confirmed SSTV"))
 return result
def resolve(preset_id):
 result=next((p for p in all_presets() if p["id"]==preset_id),None)
 if not result:raise ValueError("Unknown preset")
 return result
