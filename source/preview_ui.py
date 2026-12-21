"""Approval is bound to both rendered bytes and a specific revision of a local draft."""
from skin import *
from PySide6.QtCore import QTimer,Qt
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput,QVideoSink
from panels import Dialog
import draft_render as render
import preview_copy
import threading
from verify_media import digest,stamp,require
from dataclasses import dataclass
from draft_links import timelines
from project_index import combined
from draft_names import draft_name,watch_names

@dataclass(frozen=True)
class Approval:
    path:Path
    stamp:tuple
    sha:str
    project:Path|None
    version:str
    def check(self):
        require(self.stamp==stamp(self.path) and self.sha==digest(self.path),"成片已变更，请重新播放确认。")
        if self.project:require(render.revision(self.project)==self.version,"剪映工程已改动，请重新预览成片。")

def clock(ms):
    return f'{ms//60000:02d}:{ms//1000%60:02d}'

class MovieSurface(QWidget):
    """Draw the native decoded frame on the same light matte as the review room."""
    def __init__(self,parent):
        super().__init__(parent)
        self.frame=QImage()
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen)
        p.setBrush(QColor('#EDF3F4'));p.drawRoundedRect(self.rect(),13,13)
        if not self.frame.isNull():
            dest=QRectF(QPointF(0,0),self.frame.size().scaled(self.size(),Qt.KeepAspectRatio).toSizeF())
            dest.moveCenter(QRectF(self.rect()).center())
            mask=QPainterPath();mask.addRoundedRect(dest,8,8);p.setClipPath(mask)
            p.drawImage(dest,self.frame)
        p.end()

class Screening(Dialog):
    def __init__(self,parent,path,folder=None,version="",*,clip_only=False):
        super().__init__(parent,"成片预览",820)
        self.resize(820,min(784,QApplication.primaryScreen().availableGeometry().height()-60))
        self.clip_only=clip_only
        self.record=None;self.path=path;self.folder=folder;self.version=version
        self.before=stamp(path);self.frames=False
        self.l.setSpacing(10)
        bar,t=box(gap=9);self.l.addWidget(bar)
        if clip_only:self.setWindowTitle("素材播放")
        t.addWidget(label("素材播放" if clip_only else "成片预览",WHITE,18,True));heading=label('',DIM,13)
        heading.setTextFormat(Qt.PlainText)
        title=draft_name(folder) if folder else path.name
        if folder and path.parent.parent.parent.name=="按时间线":title+="  /  "+path.name.split("_",1)[0]
        elide(heading,title,440);t.addWidget(heading);t.addStretch()
        t.addWidget(label("本地播放",BLUE,12))
        self.video=MovieSurface(self);self.sink=QVideoSink(self)
        self.video.setMinimumHeight(240);self.l.addWidget(self.video,1)
        self.audio=QAudioOutput(self);self.audio.setVolume(.6)
        self.player=QMediaPlayer(self)
        self.player.setVideoSink(self.sink);self.player.setAudioOutput(self.audio)
        self.seek=QSlider(Qt.Horizontal);self.seek.setRange(0,0)
        self.seek.sliderMoved.connect(self.player.setPosition)
        self.seek.sliderReleased.connect(lambda:self.player.setPosition(self.seek.value()))
        self.seek.sliderPressed.connect(self.player.pause)
        self.l.addWidget(self.seek)
        row,b=box(gap=8);self.l.addWidget(row)
        self.play=btn("播放","play",self.toggle,"quiet");b.addWidget(self.play)
        self.time=label("00:00 / 00:00",WHITE,12);b.addWidget(self.time);b.addStretch()
        b.addWidget(label("音量",DIM,12))
        vol=QSlider(Qt.Horizontal);vol.setRange(0,100);vol.setValue(60);vol.setFixedWidth(105)
        vol.valueChanged.connect(lambda value:self.audio.setVolume(value/100));b.addWidget(vol)
        self.l.addWidget(line())
        self.tip=label("请核对画面、剪辑与声音。确认预览后仍需单独确认费用。",DIM,12)
        self.tip.setWordWrap(True);self.l.addWidget(self.tip)
        self.footer("确认这版成片",cancel="返回")
        self.ok.setAutoDefault(False);self.ok.setEnabled(False)
        if clip_only:
            self.ok.hide();self.tip.setText("当前为单条素材。空格播放或暂停，拖动进度条定位。")
        self.keys=QShortcut(QKeySequence("Space"),self);self.keys.activated.connect(self.toggle)
        self.player.errorOccurred.connect(self.problem)
        self.player.playbackStateChanged.connect(self.state_changed)
        self.player.durationChanged.connect(lambda v:self.seek.setRange(0,v))
        self.player.positionChanged.connect(self.position)
        self.sink.videoFrameChanged.connect(self.frame)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        QTimer.singleShot(150,self.play_if_visible)
    def play_if_visible(self):
        if self.isVisible():self.player.play()
    def state_changed(self,state):
        self.play.setText("暂停" if state==QMediaPlayer.PlayingState else "播放")
    def toggle(self):
        if self.player.isPlaying():self.player.pause()
        else:self.player.play()
    def frame(self,f):
        if f.isValid():
            picture=f.toImage()
            if not picture.isNull():
                self.frames=True;self.video.frame=picture;self.video.update()
    def position(self,ms):
        if not self.seek.isSliderDown():self.seek.setValue(ms)
        self.time.setText(clock(ms)+"  /  "+clock(self.player.duration()))
        if self.frames and ms>0 and self.player.error()==QMediaPlayer.NoError:self.ok.setEnabled(True)
    def problem(self,*_):
        self.ok.setEnabled(False);self.tip.setText("无法预览，未提交。"+self.player.errorString())
    def accept(self):
        if self.clip_only:return self.reject()
        if not self.frames or not self.ok.isEnabled():return
        self.player.pause()
        try:
            a=Approval(self.path,self.before,digest(self.path),self.folder,self.version)
            a.check();self.record=a
        except (ValueError,OSError) as exc:
            self.tip.setText(str(exc));self.ok.setEnabled(False);return
        super().accept()
    def done(self,n):
        self.player.stop();self.player.setSource(QUrl());super().done(n)

def screen(parent,path,folder=None,ver=""):
    p=Screening(parent,path,folder,ver)
    ok=p.exec()
    result=p.record if ok else None
    p.deleteLater()
    return result

def matching(main,ep):
    ctx=main.draft_views.get(ep)
    if not ctx:return []
    return list(dict.fromkeys(ref.folder for ref in ctx.refs if ref.meaning.startswith("分集工程") and not ref.offline))

class RenderWait(Dialog):
    def __init__(self,parent,folder,lineid="",live=False,copy_line=False,line_name="",cached_only=False):
        super().__init__(parent,"准备成片",535)
        from enhance_ui import Worker
        self.result_data=None;self.stop=threading.Event()
        self.display_name=draft_name(folder)+("  /  "+line_name if line_name else "")
        self.l.addWidget(label("正在准备  "+self.display_name,WHITE,16,True))
        self.tip=label('检查工程版本…',BLUE);self.tip.setWordWrap(True);self.l.addWidget(self.tip)
        progress=QProgressBar();progress.setTextVisible(False);progress.setRange(0,0);self.l.addWidget(progress)
        self.sub("仅请求当前剪映导出，此时不上传、不扣费。" if live else "本机独立渲染，不上传、不扣费。")
        self.cancel=btn("取消预览",None,self.reject);self.l.addWidget(self.cancel,0,Qt.AlignRight)
        def run(progress):
            if cached_only:
                result=preview_copy.lookup(folder,lineid,render.CACHE) if copy_line else render.cached(folder)
                if not copy_line:render.confirm_line(folder,lineid)
                require(result[0],"缓存或时间线已变化，请重新选择成片来源。")
                return result
            return render.render(folder,progress,self.stop,lineid=lineid,live=live,copy_line=copy_line)
        self.task=Worker(self,run)
        self.task.status.connect(self.tip.setText);self.task.finished.connect(self.finish)
        self.task.start()
    def finish(self):
        if self.stop.is_set():return super().reject()
        if self.task.error:
            self.tip.setText(str(self.task.error))
            self.cancel.setText("返回")
            return
        self.result_data=self.task.result;super().accept()
    def reject(self):
        if self.task.isRunning():
            self.stop.set();self.cancel.setEnabled(False);self.tip.setText("正在停止等待…");return
        super().reject()
    def closeEvent(self,e):
        if self.task.isRunning():self.reject();e.ignore();return
        super().closeEvent(e)

def preview_choices(main,ep,*,session_start=False,include_combined=False):
    import timeline_catalog as tc
    choices=[]
    seen=set()
    for ref in main.draft_views.get(ep, type('Empty',(),{'refs':[]})()).refs:
        path=ref.folder
        if ref.offline or path in seen:continue
        seen.add(path)
        current=str(render.current_line(path).get('id','')).casefold()
        for key,number,text in timelines(path):
            if (tc.handle(path,key)==ep if tc.bound(ep) else number==ep or (include_combined and ep in combined(text))):
                locked=render.opened(path) if session_start is False else render.editing(path,session_start)
                choices.append((ep,path,key,text,current==key,locked))
    return sorted(choices,key=lambda v:(not(v[4] and v[5]),not v[4],not v[5]))

class Sources(Dialog):
    def __init__(self,host,main):
        super().__init__(host,'选择成片来源',610)
        self.chosen=None;self.file=None;self.main=main
        self.l.addWidget(label('预览成片',WHITE,19,True))
        self.field=QComboBox()
        eps=[main.ep] if main.ep else list(dict.fromkeys(r.ep for r in main.rows if r.ep))
        running=render.jy_running()
        start=render.editor_start() if running else None
        added=set()
        for ep in eps:
            for v in preview_choices(main,ep,session_start=start,include_combined=True):
                if (v[1],v[2]) in added:continue
                added.add((v[1],v[2]))
                self.field.addItem(self.caption(v,running),v)
                self.field.setItemData(self.field.count()-1,str(v[1]),Qt.ToolTipRole)
        self.running=running
        self.name_timer=watch_names(self,self.refresh_names)
        self.field.setMinimumWidth(510);self.l.addWidget(self.field)
        self.note=label("",BLUE,13);self.note.setWordWrap(True);self.note.setMinimumHeight(58);self.l.addWidget(self.note)
        self.location=label("",DIM,12);self.location.setWordWrap(True);self.l.addWidget(self.location)
        self.browse=btn("播放本地成片","open",self.local,"quiet")
        self.footer("开始预览",self.browse);self.ok.setAutoDefault(False)
        self.field.currentIndexChanged.connect(self.update_info);self.update_info()
    @staticmethod
    def caption(v,running):
        _,folder,key,name,active,opened=v
        mark="正在编辑" if active and opened and running else "当前时间线" if active else "独立预览"
        return f"{draft_name(folder)}    /    {name}       ·    {mark}"
    def refresh_names(self):
        for i in range(self.field.count()):
            self.field.setItemText(i,self.caption(self.field.itemData(i),self.running))
    def update_info(self,*_):
        v=self.field.currentData()
        self.ok.setEnabled(False)
        if not v:
            view=self.main.draft_views.get(self.main.ep)
            missing=next((ref.folder for ref in view.refs if ref.offline),None) if view else None
            if missing:
                self.note.setText("原工程路径已失效，未能唯一匹配新位置。请从剪映草稿重新选择该工程。")
                self.location.setText(str(missing))
            else:self.note.setText("未找到本集对应的已保存时间线。请核对工程和时间线名称。")
            return
        ep,folder,key,name,active,opened=v
        self.location.setText(str(folder))
        self.ready=False
        self.ok.setText("开始预览")
        self.copy_line=True
        try:
            preview_copy.selected(folder,key)
            self.ready=bool(preview_copy.lookup(folder,key,render.CACHE)[0])
            if not self.ready and active:
                # Full-project caches from a live export require the exact active version.
                self.ready=bool(render.cached(folder)[0])
                if self.ready:self.copy_line=False
        except (OSError,ValueError):
            self.note.setText("无法核对选中时间线，请保存工程后重新打开来源列表。");return
        if self.ready:
            self.ok.setText("直接播放本集")
            self.note.setText("已核对「"+name+"」的本地成片。可以直接播放，无需启动剪映或重新导出。")
        elif active and self.running and opened:
            self.copy_line=False
            self.ok.setText("使用当前剪映导出预览")
            self.note.setText("将操作已打开工程的导出窗口，可能弹出目录确认页。请先保存、取消局部范围，期间勿操作剪映。")
        else:
            self.ok.setText("排队预览本集" if self.running else "预览本集")
            self.note.setText(("保存并退出剪映后自动继续。" if self.running else "")+
                "首次会在剪映首页临时加入「"+name+"」副本，独立导出后移除。再次预览可复用本地成片，不上传、不扣费。")
        self.ok.setEnabled(True)
    def accept(self):
        if self.ok.isEnabled():
            self.chosen=self.field.currentData()
            super().accept()
    def local(self):
        name,_=QFileDialog.getOpenFileName(self,'选择已渲染的成片',str(Path.home()/'Desktop'),'视频 (*.mp4 *.mov *.avi)')
        if name:self.file=Path(name);super().accept()

def quick_source(main):
    """Bypass the chooser only for one unambiguous, unchanged, local render."""
    if not main.ep:return
    options=preview_choices(main,main.ep,session_start=None)
    if len(options)!=1:return
    _,folder,key,_,_,_=options[0]
    if (folder/'.locked').exists() or not preview_copy.scope(render.CACHE,key).is_dir():return
    try:
        path,ver=preview_copy.lookup(folder,key,render.CACHE)
        if path and not (folder/'.locked').exists():return path,folder,ver
    except (ValueError,OSError):return

def draft_preview(main,parent=None,background=False):
    host=parent or main
    main.refresh_draft_names()
    cached=quick_source(main)
    if cached:
        if hasattr(main,'ready_eps'):main.ready_eps.add(main.ep);main.update_state()
        result=screen(host,*cached)
        if not background:return result
        if result:
            import enhance_ui
            enhance_ui.open_enhance(main,result)
        return
    d=Sources(host,main)
    if not d.exec():d.deleteLater();return
    if d.file:
        result=screen(host,d.file)
        d.deleteLater()
        if result:
            import enhance_ui
            enhance_ui.open_enhance(main,result)
        return
    ep,folder,lineid,label_text,active,opened=d.chosen
    live=bool(active and d.running and opened and not d.ready)
    spin=RenderWait(host,folder,lineid,live,d.copy_line,label_text,d.ready)
    d.deleteLater()
    if background:
        main.render_wait=spin;spin.project=main.folder;spin.folder=folder
        main.screen_btn.setText("查看渲染")
        main.activitybar.show()
        main.activity.setText("正在准备预览    ·    "+spin.display_name)
        main.actionbtn.setText("查看渲染")
        def progress(s):
            if main.render_wait is spin:main.activity.setText(spin.display_name+"    ·    "+s)
        def complete():
            if spin.task.error and not spin.stop.is_set():
                main.activity.setText(str(spin.task.error))
                main.actionbtn.setText("重新选择")
                main.screen_btn.setText("预览成片")
                main.render_wait=None;spin.deleteLater();return
            if spin.stop.is_set() or not spin.result_data:
                main.activitybar.hide();main.screen_btn.setText("预览成片")
                main.render_wait=None;spin.deleteLater();return
            main.screen_btn.setText('播放成片')
            if hasattr(main,'ready_eps') and main.folder==spin.project:main.ready_eps.add(ep);main.update_state()
            main.activity.setText(spin.display_name+"    ·    成片已准备好，确认后再提交")
            main.actionbtn.setText("播放成片")
            if main.isActiveWindow() and not main.busy and not QApplication.activeModalWidget():QTimer.singleShot(100,main.screen_draft)
        spin.task.status.connect(progress)
        spin.task.finished.connect(complete)
        return
    if not spin.exec():spin.deleteLater();return
    source,ver=spin.result_data;spin.deleteLater()
    return screen(host,source,folder,ver)
