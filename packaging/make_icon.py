"""Draw the SATMACHINE icon (orbit globe) as PNG and Windows ICO. Run: python packaging/make_icon.py"""
from pathlib import Path
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1]
def draw(size=256):
    s=size/30;im=Image.new("RGBA",(size,size),(0,0,0,0));d=ImageDraw.Draw(im)
    d.rounded_rectangle((0,0,size-1,size-1),radius=round(size*.22),fill="#0b1d29",outline="#315563",width=max(1,size//64))
    w=max(2,round(1.4*s));cyan="#65e0ee"
    d.ellipse((5*s,5*s,25*s,25*s),outline=cyan,width=w);d.ellipse((10*s,5*s,20*s,25*s),outline=cyan,width=w)
    d.line((5*s,15*s,25*s,15*s),fill=cyan,width=w);d.line((15*s,5*s,15*s,25*s),fill=cyan,width=w);d.line((7*s,8*s,23*s,22*s),fill=cyan,width=w)
    d.ellipse((21.5*s,5.5*s,26.5*s,10.5*s),fill=cyan,outline="#0b1d29",width=w)
    return im
if __name__=="__main__":
    im=draw(256);im.save(ROOT/"satmachine/gui/icon.png")
    im.save(ROOT/"packaging/windows/satmachine.ico",sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
    print("icons written")
