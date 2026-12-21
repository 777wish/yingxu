"""Media browser and frame comparison widgets. Video I/O belongs to Main's worker pool."""
from skin import *
import bench
from PySide6.QtCore import QTimer,Signal,QRect

def segments(items):
    w,l=box(m=(3,3,3,3),gap=2)
    w.setStyleSheet('QFrame#segmentGroup{background:#eaf0f1;border-radius:17px;}')
    w.setObjectName("segmentGroup")
    w.setFixedHeight(34)
    for a in items:
        a.setObjectName("seg")
        a.setCheckable(True)
        l.addWidget(a)
    return w

def cover(pic,w,h):
    return pic.scaled(w,h,Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)

def rounded(pic,w,h,r=6):
    out=QPixmap(w,h);out.fill(Qt.transparent)
    p=QPainter(out);p.setRenderHint(QPainter.Antialiasing)
    path=QPainterPath();path.addRoundedRect(0,0,w,h,r,r);p.setClipPath(path)
    src=cover(pic,w,h)
    p.drawPixmap((w-src.width())//2,(h-src.height())//2,src);p.end()
    return out

def text(p,rect,v,size,c,bold=False,alignment=Qt.AlignVCenter|Qt.AlignLeft):
    f=p.font();f.setPixelSize(size);f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    p.setFont(f);p.setPen(QColor(c))
    p.drawText(rect,alignment,p.fontMetrics().elidedText(str(v),Qt.ElideRight,rect.width()))

class Tile(QWidget):
    def __init__(self,main,i,r,name,caption,color,note):
        super().__init__()
        self.m=main;self.i=i;self.r=r
        self.name=name;self.caption=caption;self.color=color
        self.code,self.detail=bench.title_parts(r.obj.get('_display',r.name))
        self.pic=None;self.duration=''
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(r.name+'\n'+(note or caption))
        self.setAccessibleName(name+"   "+caption)
        self.setMouseTracking(True)
        self.click=QTimer(self);self.click.setSingleShot(True);self.click.timeout.connect(self.toggle)
    def enterEvent(self,e):self.update()
    def leaveEvent(self,e):self.update()
    def mousePressEvent(self,e):
        if e.button()==Qt.RightButton:
            self.m.table.selectRow(self.i)
            self.m.context(self.m.table.viewport().mapFromGlobal(e.globalPosition().toPoint()),self.i)
            return
        self.m.table.selectRow(self.i)
        if e.button()==Qt.LeftButton:
            if e.position().x()<42 and e.position().y()<42:self.toggle()
            else:self.click.start(QApplication.doubleClickInterval())
    def toggle(self):
        if self.m.pages.currentWidget()!=self.m.gallery or self.i>=len(self.m.visible) or self.m.visible[self.i] is not self.r:return
        item=self.m.table.item(self.i,0)
        if item and item.flags()&Qt.ItemIsUserCheckable:
            item.setCheckState(Qt.Unchecked if item.checkState()==Qt.Checked else Qt.Checked)
    def mouseDoubleClickEvent(self,e):
        self.click.stop()
        if e.button()==Qt.LeftButton and (e.position().x()>=42 or e.position().y()>=42):self.m.open_review(self.i)
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        w=self.width();h=self.height()-58
        rect=QRect(5,5,w-10,h-10)
        p.setPen(Qt.NoPen);p.setBrush(QColor("#eaf0f1"));p.drawRoundedRect(rect,15,15)
        if self.pic:p.drawPixmap(rect,self.pic)
        else:p.drawPixmap(w//2-12,h//2-12,icon('film',DIM,24).pixmap(24,24))
        chosen=self.r.uid in self.m.chosen
        if self.underMouse() or chosen:
            p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor(ACCENT if chosen else '#ACC9C9'),2.5 if chosen else 1.4))
            p.drawRoundedRect(QRectF(1.8,1.8,w-3.6,h-3.6),18,18)
        p.setPen(Qt.NoPen)
        if self.duration:
            p.setBrush(QColor(255,255,255,237));p.drawRoundedRect(w-62,h-35,47,21,6,6)
            text(p,QRect(w-62,h-35,47,21),self.duration,11,WHITE,True,Qt.AlignCenter)
        it=self.m.table.item(self.i,0)
        if it and it.flags()&Qt.ItemIsUserCheckable:
            sel=self.r.uid in self.m.chosen
            p.setBrush(QColor(ACCENT) if sel else QColor(255,255,255,98))
            p.setPen(QPen(QColor(255,255,255,205),1));p.drawEllipse(QRect(15,15,21,21))
            if sel:p.drawPixmap(19,19,icon("check","#ffffff",14).pixmap(14,14))
        title=self.detail or self.code
        text(p,QRect(6,h+5,w-12,23),title,14,WHITE,True)
        if self.detail:text(p,QRect(6,h+29,64,21),self.code,12,DIM)
        start=6+min(64,p.fontMetrics().horizontalAdvance(self.code)+12) if self.detail else 6
        text(p,QRect(start,h+29,w-start-4,21),self.caption,12,self.color)
        p.end()

class Browser(QScrollArea):
    def __init__(self,main):
        super().__init__();self.m=main;self.tiles=[];self.cols=4;self.pitch=240
        self.setFrameShape(QFrame.NoFrame);self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.canvas=QWidget()
        self.setStyleSheet("QScrollArea{background:#FCFDFE;border:0;}")
        self.canvas.setStyleSheet("background:#FCFDFE;")
        self.setWidget(self.canvas)
        self.verticalScrollBar().valueChanged.connect(self.load_visible)
    def reset(self):
        for t in self.tiles:t.hide();t.deleteLater()
        self.tiles=[];self.verticalScrollBar().setValue(0)
    def add(self,*args):
        t=Tile(self.m,*args);t.setParent(self.canvas);self.tiles.append(t);t.show()
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'canvas'):self.arrange()
    def arrange(self):
        space=max(210,self.viewport().width());avail=max(300,self.viewport().height())
        size=len(self.tiles)
        self.cols=min(max(3,size),max(3,min(8,(space-28)//148)))
        if 4<=size<=6 and space>=size*139+40:self.cols=size
        nrows=(size+self.cols-1)//self.cols
        gap=max(6,space//116)
        w=min((space-48+gap)//self.cols-gap,round((avail-82)*.64),289)
        h=round(w*1.62)+58
        if nrows==1:h=min(h,avail-14)
        self.pitch=h+17
        x=max(16,(space-self.cols*(w+gap)+gap)//2)
        y=max(6,(avail-h)//3) if nrows==1 else 7
        self.canvas.resize(space,avail if nrows<=1 else y+nrows*self.pitch-10)
        for k,t in enumerate(self.tiles):
            t.setGeometry(x+(k%self.cols)*(w+gap),y+(k//self.cols)*self.pitch,w,h)
        self.load_visible()
    def load_visible(self,*_):
        if self.m.busy or self.m.rebuilding or not self.isVisible():return
        pos=self.verticalScrollBar().value()
        start=max(0,pos//self.pitch-1)*self.cols
        end=(2+(pos+self.viewport().height())//self.pitch)*self.cols
        for t in self.tiles[start:end]:
            tag=self.m.request(self.m.thumbnail_path(t.r),160,440)
            if tag in self.m.cache:self.fill(t,self.m.cache[tag])
    def fill(self,t,res):
        if not res:return
        meta,pic=res
        size=QSize(t.width()-10,t.height()-68)
        if size.width()<=0 or size.height()<=0 or (t.pic and t.pic.size()==size):return
        t.pic=rounded(QPixmap.fromImage(pic),size.width(),size.height(),15)
        s=round(meta[3]);t.duration=f'{s//60:02d}:{s%60:02d}';t.update()
    def show_index(self,i):
        if self.isVisible() and 0<=i<len(self.tiles):
            t=self.tiles[i]
            self.ensureWidgetVisible(t,0,4)
            self.canvas.update()
            for u in self.tiles:
                if u.isVisible():u.update()
    def keyPressEvent(self,e):
        k=e.key();i=self.m.table.currentRow()
        offset={Qt.Key_Down:self.cols,Qt.Key_Up:-self.cols,Qt.Key_Left:-1,Qt.Key_Right:1}
        if k in offset and self.tiles:
            self.m.table.selectRow(max(0,min(len(self.tiles)-1,i+offset[k])))
        elif k==Qt.Key_Return and 0<=i<len(self.tiles):
            item=self.m.table.item(i,0)
            if item.flags()&Qt.ItemIsUserCheckable:item.setCheckState(Qt.Unchecked if item.checkState()==Qt.Checked else Qt.Checked)
        else:super().keyPressEvent(e)

class Compare(QWidget):
    clicked=Signal()
    changed=Signal()
    def __init__(self):
        super().__init__();self.pic=None;self.second=None;self.ratio=.5;self.caption="选择素材"
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding);self.setMinimumHeight(160)
        self.mode='pair';self.zoom=1.;self.offset=QPointF();self.drag=None;self.quality=['原片','超分']
        self.setToolTip("空格播放，方向键逐帧，滚轮放大，按住拖动平移。对比时拖动白线。")
    def fit(self):
        self.zoom=1.;self.offset=QPointF();self.update();self.changed.emit()
    def wheelEvent(self,e):
        if not self.pic:return
        old=self.zoom
        self.zoom=min(6.,max(1.,self.zoom*(1.18**(e.angleDelta().y()/120))))
        center=QPointF(getattr(self,"box",self.rect()).center())
        if self.mode=='pair' and self.second and e.position().x()>self.width()/2:center.setX(center.x()+self.width()/2+3)
        self.offset=(self.offset+center-e.position())*(self.zoom/old)-center+e.position()
        if self.zoom==1.:self.offset=QPointF()
        self.update();self.changed.emit();e.accept()
    def setpic(self,p):
        self.pic=p;self.second=None;self.caption="";self.setCursor(Qt.ArrowCursor);self.update()
    def setText(self,s):self.caption=s;self.update()
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.pic:
            text(p,self.rect(),self.caption,13,DIM,False,Qt.AlignCenter);p.end();return
        dual=bool(self.second and self.mode=='pair')
        width=(self.width()-6)//2 if dual else self.width()
        slot=QRect(0,0,width,self.height())
        size=self.pic.size().scaled(slot.size(),Qt.KeepAspectRatio)
        rect=QRect(0,0,size.width(),size.height());rect.moveCenter(slot.center())
        if self.zoom>1.001:
            rect=QRect(0,0,min(width,int(size.width()*self.zoom)),min(slot.height(),int(size.height()*self.zoom)))
            rect.moveCenter(slot.center())
        self.box=rect
        limx=max(0,(size.width()*self.zoom-rect.width())/2);limy=max(0,(size.height()*self.zoom-rect.height())/2)
        self.offset=QPointF(max(-limx,min(self.offset.x(),limx)),max(-limy,min(self.offset.y(),limy)))
        target=QRectF(0,0,size.width()*self.zoom,size.height()*self.zoom)
        target.moveCenter(QPointF(rect.center())+self.offset)
        target=target.toAlignedRect()
        for idx,pic in enumerate((self.pic,self.second)):
            if not pic:continue
            p.save()
            if idx and dual:p.translate(width+6,0)
            mask=QPainterPath();mask.addRoundedRect(QRectF(rect),14,14)
            p.setClipPath(mask)
            if idx and not dual:
                x=rect.left()+int(rect.width()*self.ratio)
                p.setClipRect(x,0,self.width(),self.height(),Qt.IntersectClip)
            p.drawPixmap(target,pic);p.restore()
        if self.second and not dual:
            p.setPen(QPen(QColor('#ffffff'),2));p.drawLine(x,rect.top(),x,rect.bottom())
            p.setBrush(QColor('#ffffff'));p.drawEllipse(QPointF(x,rect.center().y()),14,14)
            p.drawPixmap(x-9,rect.center().y()-9,icon('split',WHITE,18).pixmap(18,18))
        if self.second:
            for i,n in enumerate(self.quality):
                if not dual:n=['原片','超分'][i]
                span=140 if dual and rect.width()>225 else 55
                if span==55:n=['原片','超分'][i]
                x=rect.left()+11 if not i else rect.right()-span-10+(width+6 if dual else 0)
                b=QRect(x,rect.top()+11,span,26)
                p.setPen(Qt.NoPen);p.setBrush(QColor(255,255,255,241));p.drawRoundedRect(b,8,8)
                text(p,b,n,12,WHITE,True,Qt.AlignCenter)
        if self.zoom>1:
            b=QRect(rect.left()+11,rect.bottom()-35,54,23)
            p.setPen(Qt.NoPen);p.setBrush(QColor(255,255,255,236));p.drawRoundedRect(b,7,7)
            text(p,b,f"{self.zoom:.1f}×",12,WHITE,True,Qt.AlignCenter)
        p.end()
    def mousePressEvent(self,e):
        if not hasattr(self,'box'):return
        x=self.box.left()+self.ratio*self.box.width()
        self.drag=('line' if self.second and self.mode=='slide' and (self.zoom==1 or abs(e.position().x()-x)<20) else 'pan',e.position(),self.offset)
        self.mouseMoveEvent(e)
    def mouseMoveEvent(self,e):
        if not self.drag or not hasattr(self,'box'):return
        if self.drag[0]=='line':self.ratio=min(.96,max(.04,(e.position().x()-self.box.x())/self.box.width()))
        else:self.offset=self.drag[2]+e.position()-self.drag[1]
        self.update()
    def mouseReleaseEvent(self,e):self.drag=None
    def mouseDoubleClickEvent(self,e):
        if self.zoom>1:self.fit()
        else:self.clicked.emit()
