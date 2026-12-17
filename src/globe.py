"""Cached orbit position and approximate geometric radio footprint for the dashboard."""
import datetime as dt,json,math,sqlite3,threading,time
from skyfield.api import load,EarthSatellite,wgs84
from station import ROOT,HOME,DB_PATH,config,iso
RADIUS_KM=6371.0088
_guard=threading.Lock()
_cache={"until":0,"payload":None,"identity":None,"satellite":None}
_ts=load.timescale(builtin=True)

def footprint_angle(altitude_km,minimum_elevation_degrees=0):
    if altitude_km<=0:return 0.
    e=math.radians(max(0.,min(90.,minimum_elevation_degrees)))
    return max(0.,math.acos(max(-1.,min(1.,RADIUS_KM/(RADIUS_KM+altitude_km)*math.cos(e))))-e)

def position_payload():
    with _guard:
        mono=time.monotonic()
        if _cache["payload"] is not None and mono<_cache["until"]:return _cache["payload"]
        cfg=config();norad=int(cfg["receiver"].get("continuous_norad_id",57172))
        try:
            current=json.loads((HOME/"data/tracking-status.json").read_text(encoding="utf-8"))
            norad=int(current.get("norad_id",norad))
        except (OSError,ValueError,TypeError):pass
        c=sqlite3.connect("file:"+str(DB_PATH)+"?mode=ro",uri=True,timeout=3);c.row_factory=sqlite3.Row
        try:tle=c.execute("SELECT * FROM tle WHERE norad_id=?",(norad,)).fetchone()
        finally:c.close()
        if not tle:raise RuntimeError("No orbital elements yet: they download when the engine starts (Keps tab shows progress)")
        identity=(norad,tle["line1"],tle["line2"])
        if identity!=_cache["identity"]:
            _cache["satellite"]=EarthSatellite(tle["line1"],tle["line2"],tle["name"],_ts);_cache["identity"]=identity
        satellite=_cache["satellite"];now=dt.datetime.now(dt.timezone.utc);t=_ts.from_datetime(now)
        point=satellite.at(t);lat,lon=wgs84.latlon_of(point);height=float(wgs84.height_of(point).km)
        site=cfg["station"];from station import station_identity;_call,_place=station_identity(cfg);observer=wgs84.latlon(site["latitude"],site["longitude"],elevation_m=site["elevation_m"])
        elevation,azimuth,distance=(satellite-observer).at(t).altaz()
        minimum=float(site.get("radio_horizon_degrees",0));angle=footprint_angle(height,minimum)
        name=next((s["name"] for s in cfg["satellites"] if int(s["norad_id"])==norad),tle["name"])
        age=(now-satellite.epoch.utc_datetime()).total_seconds()/3600
        payload={"satellite":name,"norad_id":norad,"updated_utc":iso(now),"latitude_deg":float(lat.degrees),"longitude_deg":float(lon.degrees),"altitude_km":height,"footprint_angular_radius_deg":math.degrees(angle),"footprint_radius_km":RADIUS_KM*angle,"footprint_minimum_elevation_deg":minimum,"footprint_model":"Approximate geometric footprint on a mean-radius Earth","station":{"latitude_deg":site["latitude"],"longitude_deg":site["longitude"],"name":" · ".join(x for x in (_call,_place.split("·")[0].strip()) if x) or "Station","call":_call or "Station"},"station_elevation_deg":float(elevation.degrees),"station_azimuth_deg":float(azimuth.degrees),"range_km":float(distance.km),"above_station_horizon":float(elevation.degrees)>=minimum,"tle_epoch_utc":satellite.epoch.utc_iso(),"tle_age_hours":age,"tle_fresh":abs(age)<168}
        offsets=list(range(-15*60,30*60+1,30))
        track_times=_ts.from_datetimes([now+dt.timedelta(seconds=value) for value in offsets])
        track_lat,track_lon=wgs84.latlon_of(satellite.at(track_times))
        coordinates=[[round(float(lon),6),round(float(lat),6)] for lon,lat in zip(track_lon.degrees,track_lat.degrees)]
        present=offsets.index(0)
        payload["ground_track"]={"past_minutes":15,"future_minutes":30,"step_seconds":30,"past":coordinates[:present+1],"future":coordinates[present:]}
        _cache.update(payload=payload,until=mono+5)
        return payload
