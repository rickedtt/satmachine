"""Installed decoder capabilities and aliases, shared by controls and workers."""
import json,re
from station import ROOT
def modes():
 return json.loads((ROOT/"config/decoder-modes.json").read_text(encoding="utf-8"))
def key(value):return re.sub(r"[^a-z0-9]","",str(value).lower())
def resolve(value):
 k=key(value)
 if k in ("auto","autodetect","eventdependent",""):return {"id":"Auto","name":"Auto","backend":"qsstv"}
 if k in ("drm","drmdigitalsstv","easypal","hamdrm","dsstv"):return {"id":"DRM","name":"DRM / digital SSTV","backend":"qsstv"}
 if k=="imgdrop":return {"id":"IMGDROP","name":"IMGDROP","backend":"imgdrop"}
 aliases={"martin3":"martin_m3","martin4":"martin_m4","scottie3":"scottie_s3","scottie4":"scottie_s4","robot36":"R36","robot72":"R72","robot24":"R24","scottiedx":"SDX","martinm1":"M1","martinm2":"M2","scotties1":"S1","scotties2":"S2","wraasesc2120":"SC2-120","wraasesc2180":"SC2-180","pasokonp3":"P3","pasokonp5":"P5","pasokonp7":"P7"}
 value=aliases.get(k,value);k=key(value)
 result=next((m for m in modes() if k in (key(m["id"]),key(m["name"]))),None)
 if not result:raise ValueError("Decoder mode unavailable: "+str(value))
 return result
