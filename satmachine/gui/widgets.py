"""Drawing widgets: spectrum plot, world map with footprint and ground track, status cards."""
import json,math
from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import QColor,QFont,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import QFrame,QLabel,QSizePolicy,QVBoxLayout,QWidget

BG=QColor("#040c13");GRID=QColor("#173140");CYAN=QColor("#65e0ee");GREEN=QColor("#80e6b8");AMBER=QColor("#f7bc69");PINK=QColor("#f58cb3");MUTED=QColor("#819aaa")

STYLE="""
QWidget{background:#050a10;color:#dcebf4;font-size:13px}
QFrame#card{background:#0e1c28;border:1px solid #1d3444;border-radius:8px}
QFrame#card QLabel{background:transparent;border:0}
QLabel#cardLabel{color:#819aaa;font-size:10px;letter-spacing:2px}
QLabel#cardValue{font-family:monospace;font-size:18px}
QLabel#cardMeta{color:#819aaa;font-size:11px}
QLabel#badge{color:#80e6b8;border:1px solid #244c44;border-radius:4px;padding:3px 8px;font-size:10px;font-weight:600}
QPushButton{background:#0c202c;border:1px solid #294957;border-radius:5px;padding:6px 10px;color:#bddce8}
QPushButton:hover,QPushButton:checked{color:#77e5ed;border-color:#47808a;background:#102e39}
QPushButton:disabled{color:#4d6573}
QTabWidget::pane{border:1px solid #1d3444;border-radius:6px}
QTabBar::tab{background:#08151f;border:1px solid #203a4b;padding:6px 12px;color:#9bb3c2}
QTabBar::tab:selected{color:#77e5ed;background:#102e39}
QLineEdit,QComboBox,QSpinBox,QPlainTextEdit,QTableWidget,QListWidget{background:#091821;border:1px solid #345367;padding:4px;color:#b8e7f2}
QHeaderView::section{background:#0c202c;color:#9bb3c2;border:0;padding:4px}
QGroupBox{border:1px solid #203a4b;border-radius:6px;margin-top:14px;padding:8px}
QGroupBox::title{subcontrol-origin:margin;left:8px;color:#9bb3c2}
QScrollArea{border:0}
"""

class StatusCard(QFrame):
    def __init__(self,label,meta=""):
        super().__init__();self.setObjectName("card")
        box=QVBoxLayout(self);box.setContentsMargins(12,8,12,8);box.setSpacing(2)
        self.label=QLabel(label.upper(),objectName="cardLabel");self.value=QLabel("—",objectName="cardValue");self.meta=QLabel(meta,objectName="cardMeta")
        self.value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        for w in (self.label,self.value,self.meta):box.addWidget(w)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
    def set(self,value,meta=None,color=None):
        self.value.setText(str(value));self.value.setStyleSheet(f"color:{color}" if color else "")
        if meta is not None:self.meta.setText(meta)

class SpectrumPlot(QWidget):
    """Live spectrum (dBFS) with light smoothing, like the web dashboard."""
    def __init__(self):
        super().__init__();self.values=[];self.span=0;self.title="";self.setMinimumHeight(220)
    def set_data(self,values,span_hz=0,title=""):
        values=[float(v) for v in values or []]
        if self.values and len(self.values)==len(values):values=[.6*a+.4*b for a,b in zip(self.values,values)]
        self.values,self.span,self.title=values,span_hz or 0,title or "";self.update()
    def paintEvent(self,_):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);r=self.rect().adjusted(40,10,-10,-22)
        p.fillRect(self.rect(),BG);p.setPen(QPen(GRID,1))
        lo,hi=-100,0
        for db in range(lo,hi+1,20):
            y=r.bottom()-(db-lo)/(hi-lo)*r.height();p.drawLine(r.left(),y,r.right(),y)
            p.setPen(MUTED);p.drawText(QRectF(0,y-8,36,16),Qt.AlignRight|Qt.AlignVCenter,str(db));p.setPen(QPen(GRID,1))
        p.setPen(MUTED)
        if self.span:p.drawText(QRectF(r.left(),r.bottom()+4,r.width(),16),Qt.AlignCenter,f"{self.title}  ·  span {self.span/1000:.1f} kHz")
        if len(self.values)<2:
            p.drawText(r,Qt.AlignCenter,"No live spectrum (receiver idle)");return
        path=QPainterPath();n=len(self.values)
        for i,v in enumerate(self.values):
            pt=QPointF(r.left()+i/(n-1)*r.width(),r.bottom()-(min(hi,max(lo,v))-lo)/(hi-lo)*r.height())
            path.moveTo(pt) if i==0 else path.lineTo(pt)
        p.setPen(QPen(CYAN,1.4));p.drawPath(path)

def load_land(path):
    """Decode Natural Earth land polygons from the bundled TopoJSON into lon/lat rings."""
    data=json.loads(path.read_text(encoding="utf-8"));tf=data.get("transform");arcs=[]
    for arc in data["arcs"]:
        x=y=0;pts=[]
        for dx,dy in arc:
            if tf:x+=dx;y+=dy;pts.append((x*tf["scale"][0]+tf["translate"][0],y*tf["scale"][1]+tf["translate"][1]))
            else:pts.append((dx,dy))
        arcs.append(pts)
    def ring(indexes):
        out=[]
        for i in indexes:
            pts=arcs[i] if i>=0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out
    rings=[]
    for obj in data["objects"].values():
        geoms=obj.get("geometries",[obj])
        for g in geoms:
            polys=g["arcs"] if g["type"]=="MultiPolygon" else [g["arcs"]] if g["type"]=="Polygon" else []
            for poly in polys:rings.extend(ring(r) for r in poly)
    return rings

def footprint(lat,lon,angle_deg,steps=90):
    """Circle of angular radius around the subpoint, as lon/lat points."""
    la,lo,d=math.radians(lat),math.radians(lon),math.radians(angle_deg);pts=[]
    for k in range(steps+1):
        b=2*math.pi*k/steps
        la2=math.asin(math.sin(la)*math.cos(d)+math.cos(la)*math.sin(d)*math.cos(b))
        lo2=lo+math.atan2(math.sin(b)*math.sin(d)*math.cos(la),math.cos(d)-math.sin(la)*math.sin(la2))
        pts.append(((math.degrees(lo2)+540)%360-180,math.degrees(la2)))
    return pts

class WorldMap(QWidget):
    """Equirectangular map: land, station, satellite subpoint, footprint, past/next ground track."""
    def __init__(self,land_path=None):
        super().__init__();self.payload=None;self.setMinimumHeight(220)
        try:self.land=load_land(land_path) if land_path else []
        except (OSError,ValueError,KeyError):self.land=[]
    def set_payload(self,payload):self.payload=payload;self.update()
    def xy(self,lon,lat,r):return QPointF(r.left()+(lon+180)/360*r.width(),r.top()+(90-lat)/180*r.height())
    def line(self,p,pts,r):
        """Draw a lon/lat polyline, breaking it where it crosses the date line."""
        path=QPainterPath();last=None
        for lon,lat in pts:
            pt=self.xy(lon,lat,r)
            if last is None or abs(lon-last)>180:path.moveTo(pt)
            else:path.lineTo(pt)
            last=lon
        p.drawPath(path)
    def paintEvent(self,_):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.fillRect(self.rect(),BG)
        w,h=self.width(),self.height();mw=min(w,h*2);r=QRectF((w-mw)/2,(h-mw/2)/2,mw,mw/2)
        p.setPen(QPen(GRID,.6))
        for lon in range(-180,181,30):p.drawLine(self.xy(lon,90,r),self.xy(lon,-90,r))
        for lat in range(-90,91,30):p.drawLine(self.xy(-180,lat,r),self.xy(180,lat,r))
        p.setPen(QPen(QColor("#2f5568"),.8));p.setBrush(QColor("#0f2533"))
        for ring in self.land:
            path=QPainterPath();prev=None
            for i,(lon,lat) in enumerate(ring):
                pt=self.xy(lon,lat,r)
                path.moveTo(pt) if i==0 or abs(lon-prev)>180 else path.lineTo(pt);prev=lon
            p.drawPath(path)
        g=self.payload;p.setBrush(Qt.NoBrush)
        if not g or "latitude_deg" not in g:
            p.setPen(MUTED);p.drawText(self.rect(),Qt.AlignCenter,(g or {}).get("error","Orbital position unavailable"));return
        p.setPen(QPen(AMBER,1.2,Qt.DashLine));self.line(p,footprint(g["latitude_deg"],g["longitude_deg"],g["footprint_angular_radius_deg"]),r)
        track=g.get("ground_track",{})
        p.setPen(QPen(QColor("#8ab1c1"),1));self.line(p,track.get("past",[]),r)
        p.setPen(QPen(QColor("#7ce5e9"),1.3,Qt.DashLine));self.line(p,track.get("future",[]),r)
        st=g.get("station",{})
        if "longitude_deg" in st:
            p.setPen(Qt.NoPen);p.setBrush(PINK);p.drawEllipse(self.xy(st["longitude_deg"],st["latitude_deg"],r),4,4)
        p.setBrush(CYAN);c=self.xy(g["longitude_deg"],g["latitude_deg"],r);p.drawEllipse(c,5,5)
        p.setPen(CYAN);p.setFont(QFont(p.font().family(),9));p.drawText(c+QPointF(8,-6),g.get("satellite",""))
