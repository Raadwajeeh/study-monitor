"""Interactive normalized rectangular ROI editor for a live preview."""
from __future__ import annotations
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

class ROIEditorWidget(QWidget):
    roi_changed = Signal(object)
    def __init__(self,parent=None)->None:
        super().__init__(parent); self.setMinimumSize(640,360); self._image=QImage(); self._roi=QRect(); self._mode=""; self._anchor=QPoint(); self._start_roi=QRect()
    def set_frame(self,image:QImage)->None: self._image=image; self.update()
    def set_polygon(self,points:list[tuple[float,float]])->None:
        if len(points)>=3:
            xs=[p[0] for p in points]; ys=[p[1] for p in points]; self._roi=QRect(int(min(xs)*10000),int(min(ys)*10000),int((max(xs)-min(xs))*10000),int((max(ys)-min(ys))*10000)); self.update()
    def reset_roi(self)->None: self._roi=QRect(); self.roi_changed.emit([]); self.update()
    def polygon(self)->list[tuple[float,float]]:
        if self._roi.width()<10 or self._roi.height()<10:return []
        x1=self._roi.left()/10000; y1=self._roi.top()/10000; x2=self._roi.right()/10000; y2=self._roi.bottom()/10000
        return [(x1,y1),(x2,y1),(x2,y2),(x1,y2)]
    def _image_rect(self)->QRect:
        if self._image.isNull(): return self.rect()
        size=self._image.size(); size.scale(self.size(),Qt.AspectRatioMode.KeepAspectRatio); return QRect((self.width()-size.width())//2,(self.height()-size.height())//2,size.width(),size.height())
    def _to_norm(self,p:QPoint)->QPoint:
        r=self._image_rect(); return QPoint(max(0,min(10000,int((p.x()-r.left())*10000/max(1,r.width())))),max(0,min(10000,int((p.y()-r.top())*10000/max(1,r.height())))))
    def _to_screen_rect(self)->QRect:
        r=self._image_rect(); return QRect(r.left()+self._roi.left()*r.width()//10000,r.top()+self._roi.top()*r.height()//10000,self._roi.width()*r.width()//10000,self._roi.height()*r.height()//10000)
    def paintEvent(self,_event)->None:
        p=QPainter(self); p.fillRect(self.rect(),Qt.GlobalColor.black)
        if not self._image.isNull(): p.drawPixmap(self._image_rect(),QPixmap.fromImage(self._image))
        if not self._roi.isNull():
            sr=self._to_screen_rect(); p.setPen(QPen(Qt.GlobalColor.yellow,3)); p.drawRect(sr); p.fillRect(sr,Qt.GlobalColor.transparent)
            for corner in (sr.topLeft(),sr.topRight(),sr.bottomLeft(),sr.bottomRight()): p.fillRect(QRect(corner-QPoint(5,5),corner+QPoint(5,5)),Qt.GlobalColor.yellow)
    def mousePressEvent(self,e:QMouseEvent)->None:
        n=self._to_norm(e.position().toPoint()); self._anchor=n; self._start_roi=QRect(self._roi); sr=self._to_screen_rect(); pos=e.position().toPoint()
        corners=[sr.topLeft(),sr.topRight(),sr.bottomLeft(),sr.bottomRight()]
        near=next((i for i,c in enumerate(corners) if (c-pos).manhattanLength()<20),None)
        if near is not None:self._mode=f"resize{near}"
        elif sr.contains(pos):self._mode="move"
        else:self._mode="draw"; self._roi=QRect(n,n)
    def mouseMoveEvent(self,e:QMouseEvent)->None:
        if not self._mode:return
        n=self._to_norm(e.position().toPoint())
        if self._mode=="draw": self._roi=QRect(self._anchor,n).normalized()
        elif self._mode=="move":
            d=n-self._anchor; moved=self._start_roi.translated(d); moved.moveLeft(max(0,min(10000-moved.width(),moved.left()))); moved.moveTop(max(0,min(10000-moved.height(),moved.top()))); self._roi=moved
        else:
            r=QRect(self._start_roi); i=int(self._mode[-1]);
            if i==0:r.setTopLeft(n)
            elif i==1:r.setTopRight(n)
            elif i==2:r.setBottomLeft(n)
            else:r.setBottomRight(n)
            self._roi=r.normalized().intersected(QRect(0,0,10000,10000))
        self.update()
    def mouseReleaseEvent(self,_e:QMouseEvent)->None: self._mode=""; self.roi_changed.emit(self.polygon())
