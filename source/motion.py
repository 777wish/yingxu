"""One playback clock, original audio, paired presentation timestamps and precise stepping."""
from bisect import bisect_left
from pathlib import Path
from threading import Condition
import av,os
from PySide6.QtCore import QObject,QThread,Signal,QUrl,QTimer,Qt
from PySide6.QtGui import QImage,QPixmap,QShortcut,QKeySequence
from PySide6.QtWidgets import QApplication,QLineEdit
from PySide6.QtMultimedia import QAudioOutput,QMediaPlayer,QVideoSink
from skin import icon
from verify_media import require

def at(frame,stream):
    return round((frame.pts-(stream.start_time or 0))*stream.time_base*1000000)

def rgb(frame):
    data=frame.reformat(format='rgb24')
    plane=data.planes[0]
    return QImage(bytes(plane),data.width,data.height,plane.line_size,QImage.Format_RGB888).copy()

class Track:
    def __init__(self,path):
        self.file=av.open(str(path))
        self.s=self.file.streams.video[0]
        self.s.codec_context.thread_count=2
        self.it=None;self.last=None;self.future=None
        self.duration=int(float(self.s.duration*self.s.time_base)*1e6) if self.s.duration else self.file.duration
        self.fps=float(self.s.average_rate or self.s.base_rate or 25)
        self.path=path;self.times=None
    def advance(self):
        for f in self.it:
            if f.pts is not None:return (at(f,self.s),f)
    def frame(self,t):
        if self.last is None or t<self.last[0] or t-self.last[0]>650000:
            self.file.seek(max(0,int(t/1e6/self.s.time_base)+(self.s.start_time or 0)),stream=self.s)
            self.it=self.file.decode(self.s)
            self.last=self.advance()
            require(self.last,'无对应画面')
            self.future=self.advance()
        while self.future and self.future[0]<=t:
            self.last=self.future;self.future=self.advance()
        return self.last
    def step(self,t,offset):
        if self.times is None:
            with av.open(str(self.path)) as f:
                s=f.streams.video[0]
                self.times=sorted({at(p,s) for p in f.demux(s) if p.pts is not None})
        require(self.times,"无视频帧")
        i=bisect_left(self.times,t)
        if i and (i==len(self.times) or abs(self.times[i-1]-t)<abs(self.times[i]-t)):i-=1
        return self.times[max(0,min(len(self.times)-1,i+offset))]
    def close(self):self.file.close()

class Decoder(QThread):
    frame=Signal(object)
    failure=Signal(str)
    def __init__(self,paths):
        super().__init__()
        self.paths=paths;self.lock=Condition();self.job=None;self.closed=False
    def request(self,t,delta=0):
        with self.lock:
            if delta and self.job:delta+=self.job[1]
            self.job=t,delta;self.lock.notify()
    def finish(self):
        with self.lock:
            self.closed=True;self.lock.notify()
    def run(self):
        tracks=[]
        try:
            for p in self.paths:tracks.append(Track(p))
            a=tracks[0];last=0
            if len(tracks)>1:require(abs(tracks[1].duration-a.duration)<=max(120000,2e6/a.fps),'两版时长相差较大，请先核对版本。')
            while True:
                with self.lock:
                    self.lock.wait_for(lambda:self.closed or self.job is not None)
                    if self.closed:break
                    t,delta=self.job;self.job=None
                if delta:t=a.step(last if t<0 else t,delta)
                t=max(0,min(t,a.duration-1))
                last,f=a.frame(t)
                pic=rgb(f)
                other=None
                if len(tracks)>1:
                    b=tracks[1]
                    stamp,frame=b.frame(last+round(450000/b.fps))
                    require(abs(stamp-last)<max(75000,1.5e6/a.fps),'两版时间戳不一致，请核对视频。')
                    other=rgb(frame)
                if self.closed:break
                self.frame.emit((last,a.duration,pic,other,delta))
        except Exception as exc:
            self.failure.emit(str(exc) if type(exc) is ValueError else "无法解码本地视频，请核对素材。")
        finally:
            for track in tracks:track.close()

def clock(us):
    t=round(us/10000)
    return f'{t//6000:02d}:{t//100%60:02d}.{t%100:02d}'

class Player(QObject):
    def __init__(self,m):
        super().__init__(m)
        self.m=m;self.worker=None;self.old=[];self.paths=()
        self.time=0;self.length=0;self.playing=False;self.start_at=0
        self.player=QMediaPlayer(self);self.sink=QVideoSink(self)
        self.player.setVideoOutput(self.sink)
        self.audio=QAudioOutput(self);self.audio.setVolume(.55)
        if os.environ.get('JY_UI_TEST'):self.audio.setMuted(True)
        self.player.setAudioOutput(self.audio)
        self.sink.videoFrameChanged.connect(self.video)
        self.player.mediaStatusChanged.connect(self.status)
        self.player.errorOccurred.connect(self.failed)
        self.keys=[]
        for name,fn in [('Space',self.toggle),('Left',lambda:self.step(-1)),('Right',lambda:self.step(1)),('0',m.view.fit)]:
            shortcut=QShortcut(QKeySequence(name),m);self.keys.append(shortcut)
            shortcut.activated.connect(lambda action=fn:self.key(action))
        QApplication.instance().focusChanged.connect(self.focus)
        self.focus(None,QApplication.focusWidget())
    def focus(self,old,current):
        visible=not hasattr(self.m,'pages') or self.m.pages.currentWidget() is self.m.right
        for i,k in enumerate(self.keys):k.setEnabled(visible and not isinstance(current,QLineEdit) and (i!=3 or self.m.view.zoom!=1))
    def key(self,action):
        if self.m.selected and not self.m.busy and not QApplication.activeModalWidget():action()
    def badge(self,playing):
        self.playing=playing
        self.m.playclip.setIcon(icon('pause' if playing else 'play'))
        self.m.playclip.setText('暂停' if playing else '播放')
    def reset(self):
        self.badge(False)
        self.player.stop();self.player.setSource(QUrl())
        if self.worker:
            self.worker.finish();self.old.append(self.worker);self.worker=None
        self.old=[w for w in self.old if not w.isFinished()]
        self.paths=();self.time=0;self.length=0
    def shutdown(self):
        self.reset()
        for w in self.old:w.wait()
    def ensure(self):
        m=self.m
        if not m.selected or m.busy:return False
        paths=(m.selected.a,m.selected.b) if m.split else (m.selected.b if m.high else m.selected.a,)
        if any(not p or not p.is_file() for p in paths):
            m.notetxt.setText("原片已移动，请重新搜索素材。");return False
        if self.paths!=paths:
            self.reset();self.paths=paths;m.wait.stop();m.tag=None;m.pair_tags=()
            self.length=round((m.meta_now or (0,0,0,0))[3]*1e6)
            self.time=round(m.slider.value()/1000*self.length)
            self.worker=Decoder(paths)
            self.worker.frame.connect(self.show)
            self.worker.failure.connect(self.problem)
            self.worker.start()
        return True
    def toggle(self):
        if not self.ensure():return
        if self.playing:return self.pause()
        if self.length and self.time>self.length-60000:self.time=0
        self.start_at=round(self.time/1000);self.badge(True)
        if self.player.source().isEmpty():
            self.player.setSource(QUrl.fromLocalFile(str(self.paths[0])))
        else:self.play()
    def play(self):
        if self.playing:
            self.player.setPosition(self.start_at);self.player.play()
    def pause(self):
        self.badge(False);self.player.pause()
    def status(self,value):
        if value==QMediaPlayer.LoadedMedia:self.play()
        if value==QMediaPlayer.EndOfMedia:self.badge(False)
    def video(self,f):
        if self.worker and self.playing and f.isValid():
            t=f.startTime()
            self.worker.request(t if t>=0 else self.player.position()*1000)
    def seek(self,value):
        if self.worker and self.length:
            if self.playing:self.pause()
            self.time=int(self.length*value/1000)
            self.worker.request(self.time);return True
        return False
    def step(self,n):
        fresh=not self.worker
        if not self.ensure():return
        self.pause()
        self.worker.request(self.time if fresh else -1,n)
    def show(self,data):
        if self.sender() is not self.worker or not self.worker:return
        self.time,self.length,img,other,delta=data
        m=self.m
        m.view.setpic(QPixmap.fromImage(img))
        if other is not None:m.view.second=QPixmap.fromImage(other);m.view.update()
        m.slider.blockSignals(True);m.slider.setValue(round(self.time/self.length*1000));m.slider.blockSignals(False)
        m.clock.setText(clock(self.time));m.length.setText('/ '+clock(self.length))
    def failed(self,*_):
        if self.worker:self.problem('播放失败，请核对素材。')
    def problem(self,note):
        if self.sender() not in (self.player,self.worker):return
        self.reset();self.m.notetxt.setText(note);self.m.notetxt.setToolTip(note)
