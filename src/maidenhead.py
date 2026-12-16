"""Maidenhead grid locator (e.g. EM10, EM10dg, EM10dg42) to the latitude/longitude of the square's centre."""
import re

PATTERN=re.compile(r"[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?")


def normalize(grid):
    """Upper-case field letters, lower-case subsquare letters; ValueError unless 4, 6 or 8 characters."""
    text=str(grid or "").strip().replace(" ","")
    if not PATTERN.fullmatch(text.upper()):
        raise ValueError("Grid square must look like EM10, EM10dg or EM10dg42 (4, 6 or 8 characters)")
    return text[:4].upper()+text[4:6].lower()+text[6:]


def to_latlon(grid):
    """Centre of the given square as (latitude, longitude) in degrees, rounded to 5 decimals."""
    g=normalize(grid).upper()
    lon=(ord(g[0])-65)*20.0-180;lat=(ord(g[1])-65)*10.0-90
    lon+=int(g[2])*2.0;lat+=int(g[3])*1.0;w,h=2.0,1.0
    if len(g)>=6:
        w,h=w/24,h/24;lon+=(ord(g[4])-65)*w;lat+=(ord(g[5])-65)*h
    if len(g)==8:
        w,h=w/10,h/10;lon+=int(g[6])*w;lat+=int(g[7])*h
    return round(lat+h/2,5),round(lon+w/2,5)


def from_latlon(lat,lon,chars=6):
    """Locator of the square containing (lat, lon); chars is 4, 6 or 8."""
    if chars not in (4,6,8):raise ValueError("chars must be 4, 6 or 8")
    if not (-90<=lat<=90 and -180<=lon<=180):raise ValueError("latitude/longitude out of range")
    x=min(lon+180,359.9999999);y=min(lat+90,179.9999999)
    out=chr(65+int(x//20))+chr(65+int(y//10));x%=20;y%=10
    out+=str(int(x//2))+str(int(y//1));x%=2;y%=1
    if chars>=6:
        out+=chr(97+int(x//(2/24)))+chr(97+int(y//(1/24)));x%=2/24;y%=1/24
    if chars==8:
        out+=str(int(x//(2/240)))+str(int(y//(1/240)))
    return out
