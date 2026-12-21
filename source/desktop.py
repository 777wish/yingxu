"""映序 · 桌面版"""
import sys,os,json,traceback,time
if __name__=='__main__' and sys.argv[1:2]==['--desktop-check'] and os.environ.get("JY_UI_TEST"):
    import draft_render,comtypes.client,uiautomation
    comtypes.client.GetModule("UIAutomationCore.dll")
    sys.exit(0 if draft_render.desktop_name()==sys.argv[2] else 1)
if __name__=='__main__' and sys.argv[1:2]==['--render-worker']:
    import draft_render
    sys.exit(draft_render.worker(*sys.argv[2:]) if len(sys.argv)==6 else 11)
from pathlib import Path
from collections import Counter,defaultdict
from PySide6.QtCore import Qt,QEvent,Signal,QThreadPool,QObject,QRunnable,QTimer,QSettings
from skin import *
from panels import *
import film,studio,swap,media_access,result_index
import enhance_ui,draft_links,queue_ui,preview_ui
import workflows as flow
import split_ui
import timeline_catalog as tc
from draft_names import draft_name,watch_names
import pair_recovery
from pair_recovery import CHECKING,RECOVERED,REVIEW,OTHER
from verify_media import plain, key, scan, READY,MISSING,DONE,STOP,COLLIDE,EXTRA,EXT,stamp,norm
from project_index import (ROOT,TEMPLATE,BASIC,HERE,collect,group,entry,split_projects,refresh_index,
                           live_targets,local_media,episode)
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from material_rows import NEW,LOST,NO_PATH,Row,material_row,project_rows,read_dir
def statuscolor(s):
    return {NEW:AMBER,READY:SEA,DONE:SEA,MISSING:DIM,NO_PATH:AMBER,'已替换':SEA,
            CHECKING:AMBER,RECOVERED:SEA,REVIEW:AMBER,OTHER:AMBER}.get(s,DANGER)

def short(n):return bench.short(n)
def dim(meta):
    return f'{meta[0]} × {meta[1]}' if meta else '—'
def timecode(seconds):
    x=int(seconds*100)
    return f"{x//6000:02d}:{(x//100)%60:02d}.{x%100:02d}"
class Bridge(QObject):
    done=Signal(object,object)
class CheckOutput(QRunnable):
    def __init__(self,channel,generation,row):
        super().__init__();self.channel=channel;self.generation=generation;self.row=row
    def run(self):
        r=self.row
        try:
            valid=plain(r.b) and plain(r.a) and swap.digest(r.a)==r.obj['archive']
            done=valid and result_index.replaced(r.obj,r.b)
        except (KeyError,OSError,TypeError):
            valid=done=False
        try:self.channel.done.emit((self.generation,r),(valid,done))
        except RuntimeError:pass

class FindOriginal(QRunnable):
    def __init__(self,channel,generation,row,context,suffix):
        super().__init__()
        self.channel,self.generation,self.row=channel,generation,row
        self.context,self.suffix=context,suffix
    def run(self):
        r=self.row
        try:
            folders=pair_recovery.linked_folders(self.context)
            result=pair_recovery.resolve(r.obj,r.a,r.b,folders,suffix=self.suffix,other=r.obj.get("_other_hashes",()))
        except Exception:
            result=None
        try:self.channel.done.emit((self.generation,r),result)
        except RuntimeError:pass
class Read(QRunnable):
    def __init__(self,channel,tag,p,t,k):
        super().__init__();self.ch=channel;self.tag=tag;self.args=(p,t,k)
    def run(self):
        try:r=film.image(*self.args)
        except Exception:r=None
        try:self.ch.done.emit(self.tag,r)
        except RuntimeError:pass

import bench,atelier
from browser_ui import Browser,Compare,segments,rounded
class DraftCaption(QLabel):
    def __init__(self,context):
        super().__init__()
        self.full=context.label
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setStyleSheet("font-size:12px;color:"+ (AMBER if context.uncertain else "#63757D")+";")
        self.setAccessibleName(self.full)
    def resizeEvent(self,e):
        super().resizeEvent(e)
        self.setText(self.fontMetrics().elidedText(self.full,Qt.ElideMiddle,self.width()))

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('智能超分与审片  ·  5.7.0')
        self.resize(1230,786);self.setMinimumSize(988,645)
        self.settings=(QSettings(str(Path(os.environ["JY_UI_TEST"]).with_suffix(".ini")),QSettings.IniFormat)
                       if os.environ.get("JY_UI_TEST") and "--check-fresh" in sys.argv else QSettings("FilmTools","ShuoConform"))
        space=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1340,space.width()-24),min(858,space.height()-52))
        self.move(space.center()-self.rect().center())
        self.setAcceptDrops(True)
        self.pool=QThreadPool(self);self.pool.setMaxThreadCount(3)
        self.bridge=Bridge(self);self.bridge.done.connect(self.got)
        self.repair_pool=QThreadPool(self);self.repair_pool.setMaxThreadCount(1)
        self.repaired=Bridge(self);self.repaired.done.connect(self.found_original)
        self.verified=Bridge(self);self.verified.done.connect(self.output_checked)
        self.generation=0;self.preview_id=0;self.cache={};self.queued=set()
        self.rows=[];self.visible=[];self.selected=None;self.chosen=set()
        self.busy=None;self.folder=None;self.manual=None;self.rebuilding=False
        self.ep=None;self.high=False;self.log={};self.excluded=set();self.draft_views={}
        self.preset=self.settings.value("package4","low")
        self.preparing=None;self.preview_rows=[];self.exit_after_preview=False;self.preview_home=None
        self.prices={};self.stats={};self.ready_eps=set()
        self.priceSignal=bench.Prices(self);self.priceSignal.ready.connect(self.got_price)
        self.priceTimer=QTimer(self);self.priceTimer.setSingleShot(True);self.priceTimer.timeout.connect(self.tally)
        self.probes=QThreadPool(self);self.probes.setMaxThreadCount(2)
        self.build();dark(self)
        self.queue=None;self.dirty=False;self.watchmark=None;self.render_wait=None
        self.monitor=QTimer(self);self.monitor.timeout.connect(self.watch_folder);self.monitor.start(16000)
        self.name_timer=watch_names(self,self.refresh_draft_names)
        old=Path(str(self.settings.value("recent","")))
        visible=self.listed_projects()
        first=next((p for p in [old,*visible] if p in visible),None)
        if first:self.load(first)
        else:self.empty()
        import task_hub
        QTimer.singleShot(0,lambda:task_hub.startup(self))
    def closeEvent(self,e):
        if self.preparing:
            self.exit_after_preview=True;self.preview_cancel.set()
            self.activity.setText("正在停止预览，清理临时工程后退出…")
            e.ignore();return
        if self.busy:e.ignore();return
        if self.render_wait and self.render_wait.task.isRunning():
            self.render_wait.stop.set();self.render_wait.task.finished.connect(self.close)
            self.activity.setText("正在安全退出预览任务…");e.ignore();return
        if self.queue and not self.queue.done:
            e.ignore();self.queue.close_choice();return
        if self.queue and self.queue.tray:self.queue.tray.hide()
        self.repair_pool.clear();self.repair_pool.waitForDone()
        self.motion.shutdown()
        self.probes.clear();self.probes.waitForDone()
        self.pool.clear();self.pool.waitForDone()
        super().closeEvent(e)
    def build(self):
        self.gallery_hd=False;self.epui={};self.last_mode='pair';self.keep_detail=True
        main,v=box('v',bg='#FCFDFE');self.setCentralWidget(main)
        top,t=box(m=(22,0,17,0),gap=7,bg='#FFFFFF');top.setFixedHeight(64);v.addWidget(top)
        mark=QLabel();mark.setPixmap(logo(90).scaled(32,32,Qt.KeepAspectRatio,Qt.SmoothTransformation));t.addWidget(mark)
        t.addWidget(label("映序","#204743",19,True));t.addSpacing(9)
        divider=line(True);divider.setFixedHeight(18);t.addWidget(divider);t.addSpacing(3)
        self.project=btn("打开项目","folder",self.project_list,"quiet","切换已整理项目")
        self.project.setMaximumWidth(230);t.addWidget(self.project)
        self.back_page=btn("分集首页","prev",self.back_to_page,'quiet','返回上一页  Esc')
        t.addWidget(self.back_page);t.addStretch()
        self.library=btn("剪映工程","film",lambda:bench.projects(self),"quiet","按封面打开剪映工程")
        self.rescan=btn("重新搜索","refresh",self.refresh_index,"quiet","先查剪映工程和素材原路径，仍有缺项时自动检查本机固定磁盘")
        self.rootbtn=btn("素材文件夹","open",self.openroot,"quiet")
        self.split_btn=btn("拆分时间线","list",lambda:split_ui.start(self),"quiet","按时间线新建分集草稿")
        self.enhance_button=btn('视频超分','wave',lambda:enhance_ui.open_enhance(self),'primary','剧梦视频增强 A / C')
        self.screen_btn=btn("预览成片","play",self.screen_draft,"quiet","准备当前分集剪辑成片")
        self.tasks=btn('任务中心','queue',self.task_center,'quiet')
        self.more=btn('','more',self.more_menu,'quiet','素材目录、交付、任务记录与备份')
        self.more.setIconSize(QSize(23,23))
        for b in (self.library,self.rescan,self.split_btn,self.screen_btn,self.tasks,self.more):t.addWidget(b)
        self.rootbtn.setParent(top);self.rootbtn.hide()
        v.addWidget(line())
        self.pages=QStackedWidget();v.addWidget(self.pages,1)
        self.home=atelier.home(self);self.pages.addWidget(self.home)
        self.gallery,c=box('v',m=(0,0,0,6),bg='#FCFDFE');self.pages.addWidget(self.gallery)
        strip,r=box(m=(31,12,28,0),gap=7);strip.setFixedHeight(78);c.addWidget(strip)
        self.heading=label("素材",WHITE,26,True);r.addWidget(self.heading)
        self.epmenu=btn('','down',lambda:atelier.menu_episode(self),'small','选择其他集数')
        r.addWidget(self.epmenu)
        self.total=label('',DIM,13);r.addSpacing(4);r.addWidget(self.total)
        self.draft_info=btn("","folder",self.show_drafts,"quiet","工程详情")
        self.draft_info.setMaximumWidth(228);self.draft_info.hide();r.addWidget(self.draft_info);r.addStretch()
        self.thin=btn('原片',None,lambda:self.gallery_source(False));self.sharp=btn('超分',None,lambda:self.gallery_source(True))
        self.thin.setChecked(True);r.addWidget(segments([self.thin,self.sharp]));self.thin.setChecked(True)
        self.gridbtn=btn('','grid',lambda:self.layout_mode(True),tip="浏览画面")
        self.listbtn=btn('','list',lambda:self.layout_mode(False),tip="列表核对")
        self.as_grid=True;r.addWidget(segments([self.gridbtn,self.listbtn]));self.gridbtn.setChecked(True)
        self.search=QLineEdit();self.search.setPlaceholderText("搜索素材")
        self.search.addAction(icon('search',DIM,15),QLineEdit.LeadingPosition)
        self.search.setMaximumWidth(160);self.search.setMinimumWidth(104)
        self.search.setClearButtonEnabled(True);self.search.textChanged.connect(self.rebuild);r.addWidget(self.search)
        bar,f=box(m=(32,0,23,8),gap=3);bar.setFixedHeight(47);c.addWidget(bar)
        self.all=QCheckBox("全选");self.all.clicked.connect(self.toggleall)
        self.all.setToolTip("只改变当前筛选范围，保留其他集的勾选");f.addWidget(self.all);f.addSpacing(9)
        self.mode=btn("全部状态  ▾",None,self.filter_menu,"quiet");self.filterby='全部状态';f.addWidget(self.mode)
        f.addStretch()
        self.aopen=btn('原片','folder',lambda:self.open_bucket(False),'quiet','打开本集原素材目录')
        self.bopen=btn('超分','folder',lambda:self.open_bucket(True),'quiet','打开本集超分素材目录')
        f.addWidget(self.aopen);f.addWidget(self.bopen);f.addWidget(btn('','refresh',self.reload,'quiet','刷新  F5'))
        f.addWidget(btn("审片","play",self.open_review,'soft','双击素材也可进入审片'))
        self.table=QTableWidget(0,5)
        q=self.table;q.setHorizontalHeaderLabels(["","素材名称","原片","超分","状态"])
        q.setEditTriggers(QAbstractItemView.NoEditTriggers);q.setSelectionBehavior(QAbstractItemView.SelectRows)
        q.setSelectionMode(QAbstractItemView.SingleSelection)
        q.verticalHeader().hide();q.verticalHeader().setDefaultSectionSize(65)
        q.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel);q.setShowGrid(False)
        q.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        q.setFocusPolicy(Qt.StrongFocus);q.setMouseTracking(True)
        hdr=q.horizontalHeader();hdr.setFixedHeight(32);hdr.setDefaultAlignment(Qt.AlignVCenter|Qt.AlignLeft)
        hdr.setSectionResizeMode(QHeaderView.Fixed);hdr.setSectionResizeMode(1,QHeaderView.Stretch)
        hdr.setMinimumSectionSize(30);q.setColumnWidth(0,41);q.setColumnWidth(2,102);q.setColumnWidth(3,108);q.setColumnWidth(4,102)
        q.currentCellChanged.connect(self.select);q.itemChanged.connect(self.mark)
        q.cellDoubleClicked.connect(self.open_item);q.setContextMenuPolicy(Qt.CustomContextMenu);q.customContextMenuRequested.connect(self.context)
        q.verticalScrollBar().valueChanged.connect(self.lazy)
        hdr.sectionResized.connect(self.rename_rows)
        self.stack=QStackedWidget();self.stack.addWidget(q)
        empty,m=box('v',m=(24,0,24,0),gap=12);m.addStretch()
        self.emptytext=label('未找到对应的素材',DIM,15);self.emptytext.setAlignment(Qt.AlignCenter);m.addWidget(self.emptytext)
        self.emptyact=btn('从剪映整理','import',self.organize);m.addWidget(self.emptyact,0,Qt.AlignHCenter);m.addStretch()
        self.stack.addWidget(empty);c.addWidget(self.stack,1)
        self.browser=Browser(self);self.stack.addWidget(self.browser)
        self.export=btn("另存工作版","copy",self.do_export,tip="将整页视频另存到新文件夹")
        self.export.hide()
        self.export.setParent(self.gallery)
        outer,host=box(m=(18,11,18,17));host.addStretch()
        row,s=box(m=(23,0,14,0),gap=10);row.setFixedHeight(70)
        row.setObjectName('dock');row.setStyleSheet('QFrame#dock{background:#fff;border:1px solid #e4ecec;border-radius:32px;}')
        effect=QGraphicsDropShadowEffect(row);effect.setColor(QColor(50,91,99,32));effect.setBlurRadius(22);effect.setOffset(0,4);row.setGraphicsEffect(effect)
        tally,b=box("v",m=(0,11,0,11),gap=2)
        tally.setMinimumWidth(258);tally.setMaximumWidth(323)
        self.picked=label("未选择素材",WHITE,14,True);self.picked.setFixedHeight(23);b.addWidget(self.picked)
        self.summary=label('',DIM,12);self.summary.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.summary.setFixedHeight(20);b.addWidget(self.summary);s.addWidget(tally,1)
        self.clearbtn=btn("清空",None,self.clear_selection,'quiet','取消所有集的选择')
        s.addWidget(self.clearbtn)
        self.modepick=btn("",'down',lambda:bench.fee_menu(self),kind="quiet",tip="切换套餐，查看不同模式的费用")
        s.addWidget(self.modepick)
        self.start=btn('回套预检','checklist',self.begin,'soft',"校验选中的高清素材，再确认是否替换")
        s.addWidget(self.start);s.addWidget(self.enhance_button)
        host.addWidget(row);host.addStretch();c.addWidget(outer)
        self.inspector()
        self.activitybar,r=box(m=(15,0,12,0),gap=10,bg='#EAF4F2')
        self.activitybar.setFixedHeight(44);v.addWidget(self.activitybar);self.activitybar.hide()
        self.activity=label('',BLUE,12);self.activity.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        r.addWidget(self.activity,1);self.actionbtn=btn("查看队列","queue",self.open_queue,'quiet');r.addWidget(self.actionbtn)
        from motion import Player
        self.motion=Player(self)
        self.keyRefresh=QShortcut(QKeySequence("F5"),self);self.keyRefresh.activated.connect(self.reload)
        self.keyBack=QShortcut(QKeySequence("Esc"),self);self.keyBack.activated.connect(self.back_to_page)
        self.focusShortcut=QShortcut(QKeySequence("Ctrl+F"),self);self.focusShortcut.activated.connect(self.focus_search)
        self.tally()
    def layout_mode(self,grid):
        self.as_grid=grid
        self.sharp.setEnabled(grid and any(r.b for r in self.visible));self.thin.setEnabled(grid)
        self.gridbtn.setChecked(grid);self.listbtn.setChecked(not grid)
        self.stack.setCurrentIndex((2 if grid else 0) if self.visible else 1)
        if grid:self.browser.arrange();self.browser.show_index(self.table.currentRow());self.browser.setFocus()
        else:self.lazy();self.table.setFocus()
    def more_menu(self):
        m=QMenu(self)
        for title,callback in [('打开素材文件夹',self.openroot),('智能超分…',self.smart_start),('视频超分与任务记录…',lambda:enhance_ui.open_enhance(self)),('批量准备成片…',self.previews),('从剪映整理…',self.organize),('拆分时间线…',lambda:split_ui.start(self)),('加入剪映首页…',lambda:split_ui.attach(self)),('手动配对…',self.manual_pick),('工程详情',self.show_drafts),('另存工作版…',self.do_export),('分集交付…',self.deliver),('备份记录',self.restore),('使用说明',self.help)]:
            act=m.addAction(title,callback)
            if title.startswith('另存'):act.setEnabled(bool(self.visible))
            if title=='工程详情':act.setEnabled(bool(self.draft_views))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'automation') and hasattr(self,'episodes'):
            atelier.resize_home(self)
            QTimer.singleShot(50,lambda:atelier.resize_home(self))
        if hasattr(self,'strip'):self.size_strip()
    def inspector(self):
        self.right,r=box('v',m=(18,8,18,10),gap=5,bg='#F0F5F6');self.pages.addWidget(self.right)
        self.split=False;self.pathlabels=[]
        h,x=box(gap=8);h.setFixedHeight(48)
        self.info=label("选择素材",WHITE,15,True);self.info.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        x.addWidget(self.info,1)
        self.ta=btn("原片",None,lambda:self.switch_frame(False));self.tb=btn("超分",None,lambda:self.switch_frame(True))
        self.tc=btn("并排","panes",lambda:self.compare_frame('pair'))
        self.slide=btn("滑动","split",lambda:self.compare_frame('slide'),tip="左右拖动对比同一帧")
        x.addWidget(segments([self.ta,self.tb,self.tc,self.slide]))
        self.whole=btn('全帧',None,lambda:self.zoom_view(False));self.detail=btn('细节',None,lambda:self.zoom_view(True))
        x.addWidget(segments([self.whole,self.detail]));r.addWidget(h)
        self.view=Compare();r.addWidget(self.view,1)
        self.view.clicked.connect(self.open_preview);self.view.changed.connect(self.zoom_changed)
        self.slider=QSlider(Qt.Horizontal);self.slider.setRange(0,1000);self.slider.setValue(160)
        self.slider.setFixedHeight(16);self.slider.valueChanged.connect(self.position)
        self.wait=QTimer(self);self.wait.setSingleShot(True);self.wait.timeout.connect(self.preview)
        r.addWidget(self.slider)
        w,x=box(gap=4);self.clock=label("00:00.00",WHITE,13,True);self.length=label("/  00:00.00",DIM,12)
        self.playclip=btn("播放","play",self.play_selected,"small","播放此条素材与声音")
        x.addWidget(btn("","stepback",lambda:self.motion.step(-1),"small","上一帧  ←"))
        x.addWidget(self.playclip);x.addWidget(btn("","step",lambda:self.motion.step(1),"small","下一帧  →"))
        x.addSpacing(4);x.addWidget(self.clock);x.addWidget(self.length);x.addStretch()
        x.addWidget(btn("","prev",lambda:self.jump(-1),"quiet","上一条"))
        self.seq=label('',DIM,13);x.addWidget(self.seq)
        x.addWidget(btn("","next",lambda:self.jump(1),"quiet","下一条"))
        x.addStretch();x.addWidget(btn('位置','folder',self.locations,'small','原片、超分及工程路径'))
        self.fullbtn=btn('',"expand",self.open_preview,'small','大窗口播放单条视频')
        x.addWidget(self.fullbtn)
        self.include=btn("选中素材","check",self.toggle_review,'soft');x.addWidget(self.include)
        r.addWidget(w)
        self.specs={};row,y=box(gap=10)
        for k in ('分辨率','帧率','总帧数'):
            self.specs[k]=label('',DIM,12);y.addWidget(self.specs[k])
        self.notetxt=label('',BLUE,12);self.notetxt.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.notetxt.setFixedHeight(23)
        self.notetxt.setAlignment(Qt.AlignRight|Qt.AlignVCenter);y.addWidget(self.notetxt,1);r.addWidget(row)
        self.strip=QListWidget()
        self.strip.setFlow(QListView.LeftToRight);self.strip.setWrapping(False)
        self.strip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel);self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip.setIconSize(QSize(41,66));self.strip.setFixedHeight(95)
        self.strip.setStyleSheet('QListWidget{background:#FAFCFC;border-radius:13px;padding:4px;} QListWidget::item{padding:3px 6px;border-radius:10px;font-size:12px;} QListWidget::item:selected{background:#DAEDE9;color:#12554F;} QListWidget::item:hover:!selected{background:#EDF4F3;}')
        self.strip.setItemDelegate(atelier.Reel(self.strip))
        self.strip.currentRowChanged.connect(self.review_select);r.addWidget(self.strip)
    def nav(self,page):
        if page is not self.right:
            self.motion.reset();self.wait.stop();self.pair_tags=();self.tag=None
        self.pages.setCurrentWidget(page)
        self.back_page.setVisible(page is self.right or page is self.gallery and bool(self.stats))
        self.back_page.setText('返回画廊' if page is self.right else '分集首页')
        self.split_btn.setVisible(page is self.home)
        self.rescan.setVisible(page is not self.right)
        self.screen_btn.setVisible(page is not self.home or bool(self.render_wait))
        self.library.setVisible(page is not self.right)
        self.motion.focus(None,QApplication.focusWidget())
        if page is self.home:atelier.resize_home(self);self.update_state()
        elif page is self.gallery:
            self.browser.arrange();self.lazy()
            QTimer.singleShot(0,lambda:self.browser.show_index(self.table.currentRow()))
    def back_to_page(self):
        if self.busy:return
        if self.pages.currentWidget() is self.right:self.nav(self.gallery)
        elif self.stats:self.nav(self.home)
    def focus_search(self):
        self.nav(self.gallery);self.search.setFocus()
    def open_episode(self,ep):
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        self.filterby='全部状态';self.mode.setText('全部状态  ▾')
        for i in range(self.episodes.count()):
            if self.episodes.item(i).data(Qt.UserRole)==(-1 if ep is None else ep):
                if i==self.episodes.currentRow():self.choose_ep(i)
                else:self.episodes.setCurrentRow(i)
                break
        self.nav(self.gallery)
    def thumbnail_path(self,r):
        return r.b if r.b and (self.gallery_hd or not r.a.is_file()) else r.a
    def gallery_source(self,hd):
        self.gallery_hd=hd;self.thin.setChecked(not hd);self.sharp.setChecked(hd)
        for t in self.browser.tiles:t.pic=None;t.update()
        self.browser.load_visible()
    def size_strip(self):
        width=min(215,max(142,(self.width()-58)//max(1,len(self.visible))))
        self.strip.setGridSize(QSize(width,75))
        for n in range(self.strip.count()):self.strip.item(n).setSizeHint(QSize(width,75))
    def build_strip(self):
        self.strip.blockSignals(True);self.strip.clear()
        for r in self.visible:
            code,title=bench.title_parts(r.name)
            it=QListWidgetItem(icon('film',DIM,24),code+('\n'+title if title else ''))
            it.setToolTip(r.name);self.strip.addItem(it)
        self.strip.blockSignals(False);self.size_strip()
        self.strip.doItemsLayout()
    def update_strip(self):
        i=self.table.currentRow()
        if i<0 or i>=len(self.visible):return
        self.seq.setText(f"{i+1}  /  {len(self.visible)}")
        self.strip.blockSignals(True);self.strip.setCurrentRow(i);self.strip.blockSignals(False)
        self.strip.scrollToItem(self.strip.item(i),QAbstractItemView.EnsureVisible)
        for k in range(max(0,i-7),min(i+9,len(self.visible))):
            r=self.visible[k];tag=self.request(r.a if r.a.is_file() else r.b,160,124)
            if tag in self.cache:self.strip_icon(k,self.cache[tag])
        self.include_state()
    def strip_icon(self,i,res):
        if res and self.strip.item(i):self.strip.item(i).setIcon(QIcon(rounded(QPixmap.fromImage(res[1]),41,65,7)))
    def open_review(self,i=None):
        if not self.visible:return
        if i is not None:self.table.selectRow(i)
        self.nav(self.right);self.build_strip()
        self.review_select(self.table.currentRow())
    def review_select(self,i):
        if i<0 or i>=len(self.visible) or self.pages.currentWidget()!=self.right:return
        self.split=True;self.high=False;self.view.mode=self.last_mode
        if self.table.currentRow()!=i:self.table.selectRow(i)
        else:self.select(i)
        self.zoom_view(self.keep_detail and self.split,False)
        self.update_strip()
    def jump(self,n):
        if self.visible:self.strip.setCurrentRow((self.table.currentRow()+n)%len(self.visible))
    def include_state(self):
        if not self.selected:return
        yes=self.selected.uid in self.chosen
        self.include.setEnabled(bool(bench.actionable(self.selected)))
        self.include.setIcon(icon('check' if yes else 'plus',ACCENT))
        self.include.setText(('已选回套' if self.selected.b else '已选超分') if yes else ('选入回套' if self.selected.b else '选入超分'))
        if not self.include.isEnabled():self.include.setText('无需选择')
    def toggle_review(self):
        it=self.table.item(self.table.currentRow(),0)
        if it and it.flags()&Qt.ItemIsUserCheckable:it.setCheckState(Qt.Unchecked if it.checkState()==Qt.Checked else Qt.Checked)
        self.include_state()
    def zoom_view(self,detail,remember=True):
        if remember:self.keep_detail=detail
        self.view.fit()
        if detail:
            self.view.zoom=2.5
            self.view.offset=QPointF(0,self.view.height()*.255)
        self.zoom_changed();self.view.update()
    def zoom_changed(self):
        self.whole.setChecked(self.view.zoom<=1);self.detail.setChecked(self.view.zoom>1)
        self.motion.focus(None,QApplication.focusWidget())
    def locations(self):
        if not self.selected:return
        m=QMenu(self)
        for name,p in zip(["工程记录","实际找到","原片","超分"],[*self.paths(),self.selected.a,self.selected.b]):
            if p:
                path=Path(p)
                item=m.addAction(name+"    "+str(path.parent),lambda checked=False,d=path.parent:showfile(d))
                item.setToolTip(str(path))
        m.exec(QCursor.pos())
    def switch_frame(self,high):
        self.split=False;self.pick(high)
    def compare_frame(self,mode="pair"):
        self.split=True;self.view.mode=self.last_mode=mode;self.pick(False)
    def show_split(self):
        a,b=(self.cache.get(t) for t in self.pair_tags)
        if a and b:
            self.view.quality=['原片   '+dim(a[0]),'超分   '+dim(b[0])]
            self.paint_preview(a);self.view.second=QPixmap.fromImage(b[1]);self.view.setCursor(Qt.SplitHCursor if self.view.mode=="slide" else Qt.OpenHandCursor);self.view.update()
            self.specs["分辨率"].setText(dim(a[0])+" → "+dim(b[0]))
        elif all(t in self.cache for t in self.pair_tags):self.view.setText("无法对比，请检查素材")
    def deliver(self):
        import delivery
        if not self.folder:return warn(self,'分集交付','请先选择分集项目。')
        delivery.start(self)
    def watch_folder(self):
        if self.busy or not self.folder or self.dirty or self.render_wait or self.preparing or self.queue and not self.queue.done:return
        mark=flow.changes(self.folder,self.draft_views)
        if self.watchmark and self.watchmark!=mark:
            self.dirty=True;self.activitybar.show()
            self.activity.setText("剪映工程或素材发生变化，点右侧重新核对。新增归档请使用「重新搜索素材」。")
            self.actionbtn.setText("重新核对")
        self.watchmark=mark
    def screen_draft(self):
        self.motion.pause()
        if self.preparing:
            cached=preview_ui.quick_source(self)
            if cached:
                d=preview_ui.Screening(self,cached[0],clip_only=True);d.exec();d.deleteLater()
                return
            return self.task_center()
        if self.queue and not self.queue.done:self.queue.show();return
        spin=self.render_wait
        if not spin:
            self.dirty=False
            preview_ui.draft_preview(self,background=True)
            return
        if spin.task.isRunning():
            spin.show();spin.raise_();return
        self.render_wait=None
        self.activitybar.hide();self.screen_btn.setText("预览成片")
        spin.deleteLater()
        if spin.task.error:return warn(self,"无法准备预览",str(spin.task.error))
        if not spin.result_data:return
        if self.folder!=spin.project:return warn(self,"当前项目已切换","请回到原项目再次预览。")
        source,ver=spin.result_data
        approval=preview_ui.screen(self,source,spin.folder,ver)
        if approval:enhance_ui.open_enhance(self,approval)
    def open_queue(self):
        if self.actionbtn.text()=="查看任务":return self.task_center()
        if self.render_wait:self.screen_draft();return
        if self.actionbtn.text()=="重新选择":
            self.activitybar.hide()
            self.actionbtn.setText("查看队列")
            self.screen_draft()
            return
        if self.dirty and not (self.queue and not self.queue.done):self.reload();return
        if self.queue:self.queue.show()
        else:enhance_ui.open_enhance(self,history=True)
    def smart_start(self):
        if self.pages.currentWidget() is self.home and self.episode_picks:self.automation.start()
        else:queue_ui.smart(self)
    def openroot(self):
        if self.folder:showfile(self.folder)
        elif self.manual:showfile(self.manual[0])
        else:self.openfolder()
    def open_bucket(self,hd):
        if self.manual:return showfile(self.manual[int(hd)])
        if self.folder:
            e=self.ep if self.ep is not None else (self.selected.ep if self.selected else None)
            showfile(studio.archive_dir(self.folder,e,(r.obj for r in self.rows if r.ep==e),hd) if e is not None else self.folder)
    def paths(self):
        if not self.selected:return ("","")
        o=self.selected.obj
        if o.get('_draft'):
            try:
                ref=flow.actual_refs.lookup(Path(o['_draft']),o)
                if ref:return str(ref[1]),o.get('found','')
            except (OSError,ValueError):pass
            return '',o.get('found','')
        return o.get("target",""),o.get("found","")
    def browse_path(self,i):
        v=self.paths()[i]
        if v:showfile(Path(v).parent)
    def play_selected(self):
        self.motion.toggle()
    def open_preview(self):
        if not self.selected:return
        self.motion.pause()
        p=self.selected.b if self.high else self.selected.a
        if not p or not plain(p):return warn(self,"素材无法打开","文件已移动，请先刷新。")
        screen=preview_ui.Screening(self,p,clip_only=True)
        screen.exec();screen.deleteLater()
    def open_item(self,i,j):
        if j!=0:self.open_review(i)
    def context(self,pt,k=None):
        if k is None:k=self.table.rowAt(pt.y())
        if k<0:return
        self.table.selectRow(k);r=self.visible[k]
        m=QMenu(self)
        for n,p in [('打开原片',r.a),('打开超分片',r.b),('打开原片所在目录',r.a.parent),('打开超分所在目录',r.b.parent if r.b else None)]:
            if p:m.addAction(n,lambda checked=False,p=p:showfile(p))

        m.addSeparator();m.addAction("复制文件名",lambda:QApplication.clipboard().setText(r.name))
        m.exec(self.table.viewport().mapToGlobal(pt))
    def sync_source_paths(self):
        if not self.folder or not self.draft_views or self.busy:return
        from draft_paths import reconnect
        data=reconnect(self.meta)
        if data is self.meta:return
        refs={}
        live_targets(data,refs)
        self.draft_views=tc.contexts(data) if data.get('_tabs') else draft_links.contexts(data,refs)
        self.meta=data
        current={(row["ep"],row["name"]):row for row in data["rows"]}
        for r in self.rows:
            new=current.get((r.ep,r.name),{})
            for key in ('source_projects','local_copies'):
                if key in new:r.obj[key]=new[key]
        self.watchmark=flow.changes(self.folder,self.draft_views)
    def refresh_draft_names(self):
        if not self.folder or not self.draft_views:return
        self.sync_source_paths()
        for i in range(self.episodes.count()):
            item=self.episodes.item(i)
            e=item.data(Qt.UserRole)
            ctx=self.draft_views.get(None if e==-1 else e)
            if not ctx:continue
            item.setToolTip("剪映工程\n"+ctx.tip)
            item.setData(Qt.AccessibleTextRole,ctx.label)
            if e in self.stats:self.stats[e].source(ctx)
            box0=self.episodes.itemWidget(item)
            text=box0.findChild(DraftCaption) if box0 else None
            if text:
                text.full=ctx.label;text.setAccessibleName(text.full)
                text.setText(text.fontMetrics().elidedText(text.full,Qt.ElideMiddle,text.width()))
        if self.ep in self.draft_views:self.set_draft_name(self.draft_views[self.ep])
        if None in self.draft_views:self.project.setToolTip("分集素材目录\n"+str(self.folder)+"\n\n"+self.draft_views[None].tip)
    def show_drafts(self):
        view=self.draft_views.get(self.ep)
        if not view:return
        d=Dialog(self,self.heading.text()+"   ·   剪映工程",650)
        d.l.addWidget(label(self.heading.text()+"   /   剪映工程",WHITE,16,True))
        if self.ep is None:
            d.sub("以下是整理素材时选取的工程。从首页打开某一集，可查看对应的分集工程和时间线。")
        else:
            d.sub("分集工程按剪映时间线编号匹配。整理来源是收集素材时选取的工程。请在「回套预检」中确认回套位置。")
        if not view.refs:d.sub("现有记录无法确认这集的工程。请在「全部素材」的工程详情里核对原始来源。")
        content,rows=box('v',gap=9)
        for ref in view.refs:
            card,layout=box("v",m=(13,10,10,10),gap=6,bg="#F4F8F7")
            top,l=box(gap=5)
            l.addWidget(label(ref.meaning,AMBER if ref.offline else SEA,12,True))
            if ref.note:
                note=label("",DIM,12)
                note.setTextFormat(Qt.PlainText)
                elide(note,ref.note,240)
                l.addWidget(note)
            l.addStretch()
            l.addWidget(btn("复制路径","copy",lambda p=ref.folder:QApplication.clipboard().setText(str(p)),"small"))
            if not ref.offline:l.addWidget(btn("打开目录","open",lambda p=ref.folder:showfile(p),"small"))
            layout.addWidget(top)
            name=label("",WHITE,14,True)
            name.setTextFormat(Qt.PlainText);elide(name,ref.folder.name if ref.offline else draft_name(ref.folder),542)
            layout.addWidget(name)
            path=label("",DIM,12)
            path.setTextFormat(Qt.PlainText);elide(path,str(ref.folder),542)
            layout.addWidget(path)
            rows.addWidget(card)
        if len(view.refs)>3:
            area=QScrollArea();area.setWidgetResizable(True);area.setWidget(content)
            area.setMinimumHeight(320);area.setFrameShape(QFrame.NoFrame)
            d.l.addWidget(area)
        else:d.l.addWidget(content)
        d.footer("关闭",cancel=None);d.exec();d.deleteLater()
    def saved_paths(self,name):
        data=self.settings.value(name,[])
        if isinstance(data,str):data=[data]
        return {Path(v) for v in (data or []) if isinstance(v,str) and v and Path(v).is_absolute()}
    def listed_projects(self):
        paths=set(BASIC.glob('*'))|self.saved_paths('otherProjects')|self.saved_paths('recent')
        if self.folder:paths.add(self.folder)
        return sorted(p for p in paths-self.saved_paths('hiddenProjects') if (p/HERE).is_file())
    def set_listed(self,p,show):
        # This menu only changes the application's per-user preferences.
        if not show and p==self.folder and (self.busy or self.preparing or self.render_wait or (self.queue and not self.queue.done)):
            return warn(self,"项目正在使用","请等本项目的任务结束再从列表移除。")
        hidden=self.saved_paths("hiddenProjects")
        extra=self.saved_paths("otherProjects")
        if show:
            hidden.discard(p)
            if p.parent!=BASIC:extra.add(p)
        else:
            hidden.add(p);extra.discard(p)
            if p in self.saved_paths("recent"):self.settings.remove("recent")
        self.settings.setValue('hiddenProjects',sorted(map(str,hidden)))
        self.settings.setValue('otherProjects',sorted(map(str,extra)))
        self.settings.sync()
        if not show and self.folder==p:
            self.folder=self.manual=self.meta=None
            self.empty()
            self.project.setText("打开项目  ▾");self.project.setToolTip("切换已整理项目")
            self.heading.setText("素材");self.total.clear();self.nav(self.gallery)
            self.all.setChecked(False);self.activitybar.hide()
            self.emptytext.setText("已从列表移除，所有文件均保留。可在项目菜单中恢复。")
    def project_menu(self):
        m=QMenu(self)
        m.addAction("打开剪映工程…",lambda:bench.projects(self));m.addSeparator()
        visible=self.listed_projects()
        hidden=sorted(self.saved_paths('hiddenProjects'))
        counts=Counter(p.name.casefold() for p in visible+hidden)
        def caption(p):
            title=p.name if counts[p.name.casefold()]==1 else f"{p.name}  ·  {p.parent}"
            return title.replace('&','&&')
        for p in visible:
            a=m.addAction(caption(p),lambda checked=False,p=p:self.load(p))
            a.setToolTip(str(p))
            if p==self.folder:a.setCheckable(True);a.setChecked(True)
        if visible:m.addSeparator()
        m.addAction("打开其他分集目录…",self.openfolder);m.addAction("从剪映草稿整理…",self.organize)
        if visible or hidden:m.addSeparator()
        if visible:
            sub=m.addMenu("从列表移除")
            sub.addAction("保留工程和素材文件").setEnabled(False)
            sub.addSeparator()
            for p in visible:
                sub.addAction(caption(p),lambda checked=False,p=p:self.set_listed(p,False))
        if hidden:
            sub=m.addMenu("恢复到列表")
            for p in hidden:
                a=sub.addAction(caption(p),lambda checked=False,p=p:self.set_listed(p,True))
                if not (p/HERE).is_file():a.setEnabled(False);a.setText(caption(p)+"  ·  目录不可用")
        return m
    def project_list(self):
        m=self.project_menu()
        m.exec(self.project.mapToGlobal(self.project.rect().bottomLeft()))
        m.deleteLater()
    def openfolder(self):
        p=choose(self,"选择已整理的项目文件夹",BASIC if BASIC.exists() else ROOT)
        if p:self.load(p)
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls():e.acceptProposedAction()
    def dropEvent(self,e):
        if self.busy:return
        dirs=[Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if len(dirs)==1 and (dirs[0]/HERE).exists():self.load(dirs[0])
        elif len(dirs)==2 and all(d.is_dir() for d in dirs):self.manual_pick(dirs)
        else:warn(self,"拖入目录","请拖入一个已整理的分集目录，或同时拖入原片和超分两个目录。")
    def filter_menu(self):
        m=QMenu(self)
        for t in ["全部状态","有超分","缺超分","已相同","需核对"]:
            m.addAction(t,lambda checked=False,t=t:self.setfilter(t))
        m.exec(self.mode.mapToGlobal(self.mode.rect().bottomLeft()))
    def setfilter(self,t):
        self.filterby=t;self.mode.setText(t+"  ▾");self.rebuild()
    def empty(self):
        self.clear_data()
        self.stack.setCurrentIndex(1);self.emptytext.setText("选择本机剪映草稿，按集整理原片与超分素材")
        self.emptyact.show();self.nav(self.gallery)
    def clear_data(self):
        self.episode_picks.clear();self.probes.clear();self.prices.clear();self.stats.clear();self.ready_eps.clear()
        self.repair_pool.clear()
        self.draft_views={};self.draft_info.hide()
        self.watchmark=None
        if self.dirty:self.activitybar.hide();self.dirty=False
        self.actionbtn.setText("查看队列")
        self.rows=[];self.chosen.clear();self.visible=[];self.ep=None;self.selected=None
        self.generation+=1;self.pool.clear();self.queued.clear();self.cache.clear();self.log.clear();self.excluded.clear()
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        self.filterby='全部状态';self.mode.setText("全部状态  ▾")
        self.epui.clear();self.browser.reset();self.episodes.blockSignals(True);self.episodes.clear();self.episodes.blockSignals(False)
        self.table.setRowCount(0);self.reset_preview();self.tally()
        for w in [self.export,self.start,self.rescan,self.aopen,self.bopen]:w.setEnabled(False)
    def load(self,p=None,manual=None,ep='first'):
        try:
            meta=tc.project(studio.load_project(p),receipts=True,history_root=p) if p else None
            if not p and not manual:return
            new=[];views={}
            if manual:
                a,b,suffix=manual
                first=read_dir(a);second=read_dir(b,suffix,True)
                for k,items in sorted(first.items()):
                    for f in items:
                        new.append(self.newrow(0,f,second.get(k,[]),dict(target=str(f),found=str(f)),len(items)>1))
            else:
                new,views=project_rows(p,meta)
            self.clear_data();self.rows=new;self.folder=p;self.manual=manual;self.meta=meta
            self.draft_views=views
            if p:self.watchmark=flow.changes(p,views)
            if p:
                for e,ctx in views.items():
                    if tc.bound(e):continue
                    if not e:continue
                    folders=pair_recovery.linked_folders(ctx)
                    if len(folders)!=1:continue
                    batch=[r for r in new if r.ep==e]
                    versions=pair_recovery.version_map([(r.name,r.a,r.b) for r in batch],local_media(folders[0]))
                    for r in batch:
                        if r.name not in versions:continue
                        name,version=versions[r.name]
                        if name==r.name:
                            r.obj["in_draft"]=True
                        elif r.state in (NEW,NO_PATH,MISSING):
                            r.obj["other_version"]=version
                            r.obj["note"]=f"草稿内匹配的是第 {version} 版，此条默认不选。\n{name}\n{folders[0]}"
                            if r.b:r.state=OTHER
                            self.excluded.add(r.uid)
            self.gallery_source(False)
            for r in tc.distinct(r for r in new if not r.obj.get('_pool')):
                if r.state==MISSING:self.probes.start(bench.Probe(self.priceSignal,self.generation,r.a))
            if p and not os.getenv("JY_UI_TEST"):
                if p in self.saved_paths('hiddenProjects') or p.parent!=BASIC:self.set_listed(p,True)
                self.settings.setValue("recent",str(p))
            self.project.setText(self.project.fontMetrics().elidedText(p.name if p else "手动配对  /  "+manual[0].name,Qt.ElideMiddle,184)+"  ▾")
            self.project.setToolTip(("分集素材目录\n"+str(p)+"\n\n"+views[None].tip) if p else str(manual[0]))
            self.rescan.setEnabled(bool(p))
            missing_count=sum(r.state==LOST and not r.obj.get('_pool') for r in tc.distinct(new))
            self.rescan.setText(f"找回原片 · {missing_count}" if p and missing_count else "重新搜索")
            self.aopen.setEnabled(True);self.bopen.setEnabled(True)
            self.episodes.blockSignals(True)
            es=list((meta or {}).get('_tabs',{})) or sorted(set(r.ep for r in self.rows))
            opts=[None]+(es if p else [])
            atelier.populate(self,es,opts,views)
            active=opts.index(ep) if ep in opts else (1 if len(opts)>1 else 0)
            self.episodes.setCurrentRow(active)
            self.nav(self.home if p and es else self.gallery)
            if p and (missing_count or not meta.get('catalog_checked')) and not os.getenv('JY_UI_TEST'):
                seen=getattr(self,'searched_on_open',set())
                self.searched_on_open=seen
                if p not in seen:
                    seen.add(p)
                    QTimer.singleShot(700,lambda:self.recover_on_open(p))
            if p:
                for r in self.rows:
                    if (r.obj.get('_saved') or r.obj.get('_draft')) and r.state in (NEW,NO_PATH):
                        self.repair_pool.start(CheckOutput(self.verified,self.generation,r))
                    if r.state==CHECKING:
                        r.obj["_other_hashes"]=pair_recovery.other_hashes(meta["rows"],r.ep,r.name)
                        self.repair_pool.start(FindOriginal(self.repaired,self.generation,r,views.get(r.ep),meta.get('suffix','')))
        except Exception as ex:warn(self,'无法载入项目',str(ex))
    def newrow(self,ep,a,files,obj,dupe=False):
        return material_row(ep,a,files,obj,dupe)
    def output_checked(self,tag,result):
        generation,r=tag
        if generation!=self.generation or r.state not in (NEW,NO_PATH):return
        valid,done=result
        if not valid:
            r.state=STOP;r.obj['note']='原素材或已保存的结果发生变化，请核对。'
        elif done:r.state=DONE
        else:return
        self.chosen.discard(r.uid)
        if r.ep in self.stats:self.stats[r.ep].refresh()
        if not self.priceTimer.isActive():self.priceTimer.start(150)
        self.update_result_label(r)
    def update_result_label(self,r):
        if r not in self.visible:return
        i=self.visible.index(r)
        item=self.table.item(i,4)
        if item:
            item.setText({DONE:'已替换',NEW:'已超分'}.get(r.state,r.state))
            item.setForeground(QColor(statuscolor(r.state)))
            if i<len(self.browser.tiles):
                tile=self.browser.tiles[i]
                tile.caption=item.text();tile.color=statuscolor(r.state)
                tile.setAccessibleName(tile.name+'   '+tile.caption);tile.update()
            if not bench.actionable(r):
                self.chosen.discard(r.uid)
                check=self.table.item(i,0)
                if check:
                    self.table.blockSignals(True)
                    check.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
                    check.setCheckState(Qt.Unchecked)
                    self.table.blockSignals(False)
    def found_original(self,tag,result):
        generation,r=tag
        if generation!=self.generation:return
        if self.busy:
            QTimer.singleShot(250,lambda:self.found_original(tag,result))
            return
        pair=result.pair if result else None
        note=pair.info if pair else "无法读取候选视频，请选择剪映草稿核对。"
        if pair and pair.status==READY and result.original:
            r.a=result.original
            r.state=RECOVERED
            if result.draft_file:r.obj["target"]=str(result.draft_file)
            if not result.draft_file:r.obj["found"]=str(result.original)
            note="已从草稿找回原片，预检时会再次核对。" if result.draft_file else "已找回原片，请在预检中确认实际位置。"
            note+="\n"+pair.info+"\n"+str(r.a)
        elif pair and pair.status==DONE:
            r.state=DONE
            if result.draft_file:r.obj["target"]=str(result.draft_file)
        else:
            # Opt-in preflight can disambiguate two different drafts. No default write.
            r.state=REVIEW
            self.excluded.add(r.uid)
        r.obj["note"]=note
        self.update_state()
        if self.ep is not None and self.ep!=r.ep:return
        current=self.selected.uid if self.selected else None
        scroll=self.table.verticalScrollBar().value()
        self.rebuild()
        if current:
            for i,item in enumerate(self.visible):
                if item.uid==current:
                    self.table.selectRow(i)
                    break
        self.table.verticalScrollBar().setValue(scroll)
    def reload(self):
        if self.busy:return
        wanted=set(self.chosen);eps=set(self.episode_picks);page=self.pages.currentWidget()
        only_pending=self.only_pending;auto=self.automation.auto.isChecked()
        uid=self.selected.uid if self.selected else None
        self.load(self.folder,self.manual,self.ep)
        self.chosen=wanted & {r.uid for r in self.rows if bench.actionable(r)}
        atelier.set_picks(self,eps,only_pending)
        if self.episode_picks:self.automation.auto.setChecked(auto)
        self.rebuild()
        if page is not self.home:
            self.nav(self.gallery)
            index=next((i for i,r in enumerate(self.visible) if r.uid==uid),None)
            if index is not None:
                self.table.selectRow(index)
                if page is self.right:self.open_review(index)
    def set_draft_name(self,ctx):
        self.draft_info.setToolTip(ctx.tip if ctx else '')
        self.draft_info.setText(self.draft_info.fontMetrics().elidedText(ctx.label,Qt.ElideMiddle,max(80,min(170,self.width()-955))) if ctx else '')
    def choose_ep(self,i):
        if i<0:return
        e=self.episodes.item(i).data(Qt.UserRole);self.ep=None if e<0 else e
        self.heading.setText(tc.display(self,self.ep))
        self.heading.setToolTip(self.heading.text())
        ctx=self.draft_views.get(self.ep)
        self.draft_info.setVisible(bool(ctx))
        self.set_draft_name(ctx)
        self.rebuild()
    def label_state(self,r):
        return self.log.get(r.uid,(r.state,''))[0]
    def rebuild(self):
        self.rebuilding=True
        self.browser.reset()
        self.visible=[];query=norm(self.search.text());flt=self.filterby
        items=(r for r in self.rows if not r.obj.get('_pool') and (self.ep is None or r.ep==self.ep))
        for r in tc.distinct(items):
            if query and query not in norm(r.name+' '+r.obj.get('_display','')):continue
            if flt=="有超分" and not r.b:continue
            if flt=="缺超分" and r.state!=MISSING:continue
            if flt=="已相同" and r.state!=DONE:continue
            if flt=="需核对" and self.label_state(r) not in (NO_PATH,STOP,COLLIDE,LOST,REVIEW,CHECKING,OTHER,"待确认路径"):continue
            self.visible.append(r)
        q=self.table;q.setUpdatesEnabled(False);q.setRowCount(0);q.setRowCount(len(self.visible));q.setWordWrap(False)
        self.chosen.intersection_update(r.uid for r in self.rows if bench.actionable(r))
        for i,r in enumerate(self.visible):
            it=QTableWidgetItem()
            it.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
            if bench.actionable(r):
                it.setFlags(Qt.ItemIsEnabled|Qt.ItemIsUserCheckable|Qt.ItemIsSelectable);it.setCheckState(Qt.Checked if r.uid in self.chosen else Qt.Unchecked)
            q.setItem(i,0,it)
            w,h=box(m=(5,4,5,4),gap=11)
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            pic=QLabel();pic.setFixedSize(31,51);pic.setAlignment(Qt.AlignCenter)
            pic.setStyleSheet("background:#edf1f4; border:0;");pic.setPixmap(icon("film","#61636b",16).pixmap(16,16))
            h.addWidget(pic)
            desc,d=box("v",gap=3);d.addStretch();name=label("",'#233e43',13,True)
            name.setMinimumWidth(5);name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            elide(name,short(r.obj.get('_display',r.name)),max(q.columnWidth(1)-57,63));d.addWidget(name)
            time_lab=label("MP4" if r.a.suffix.lower()=='.mp4' else r.a.suffix[1:].upper(),DIM,11)
            time_lab.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);d.addWidget(time_lab);d.addStretch();h.addWidget(desc,1)
            q.setCellWidget(i,1,w);q.setItem(i,1,brush('',DIM));q.item(i,1).setToolTip(r.name)
            for j in [2,3]:
                it=brush("…" if j==2 or r.b else "—",'#466668' if j==2 or r.b else "#6e7077")
                it.setFont(QFont('Segoe UI',9));q.setItem(i,j,it)
            st=self.label_state(r)
            label_text={MISSING:'在用·缺超分' if r.obj.get("in_draft") else '保留原片',
                        NO_PATH:"预检选位置",DONE:"已相同",OTHER:"草稿用第"+str(r.obj.get("other_version",""))+"版"}.get(st,st)
            if st==MISSING and r.obj.get('_remote'):label_text=r.obj['_remote']
            if st in (NEW,NO_PATH) and r.obj.get('_saved'):label_text='已超分'
            if st==LOST and r.obj.get('discovery'):
                msg=r.obj['discovery']
                label_text=('同名冲突 · 已跳过' if '同名文件内容不同' in msg else
                            '原片不符 · 已跳过' if '校验值不符' in msg else
                            '视频不可读 · 已跳过' if '无法读取' in msg else
                            '未完成查找' if '停止' in msg else '未找到原片')
            if st==LOST and r.obj.get('found') and plain(Path(r.obj['found'])):
                label_text='已定位 · 待归档'
            if st==LOST and r.obj.get('source_candidates') and not r.obj.get('found') and label_text=='未找到原片':
                label_text='有候选 · 待核验'
            if r.obj.get('_warning'):label_text='版本不符 · 跳过'
            elif r.obj.get('_copy_confirmed'):label_text='工程副本已替换'
            cell=brush(label_text,statuscolor(st))
            cell.setToolTip(self.log.get(r.uid,('',r.obj.get("note","")))[1] or st);q.setItem(i,4,cell)
            r.ui=(pic,time_lab,name)
            caption={NO_PATH:"已配对",NEW:"已配对",MISSING:"待超分" if not r.obj.get("in_draft") else "草稿内 · 待超分",DONE:"已匹配高清"}.get(st,label_text)
            if r.obj.get('_warning') or r.obj.get('_copy_confirmed'):caption=label_text
            elif st==MISSING and '_line' in r.obj:
                if r.obj.get('_proven'):caption='已核验 · 待超分'
                elif not r.obj.get('target'):caption='已定位 · 待核验引用'
                elif Path(r.obj['target']).is_relative_to(Path(r.obj['_source'])):caption='工程副本 · 待超分'
                else:caption='外部原片 · 待超分'
            if st==MISSING and r.obj.get('_remote'):caption=r.obj['_remote']
            if st in (NEW,NO_PATH) and r.obj.get('_saved'):caption='已超分'
            color=BLUE if st in (NEW,NO_PATH) else (DIM if st==MISSING else statuscolor(st))
            self.browser.add(i,r,short(r.obj.get('_display',r.name)),caption,color,cell.toolTip())
        self.rebuilding=False;q.setUpdatesEnabled(True);self.stack.setCurrentIndex((2 if self.as_grid else 0) if self.visible else 1)
        self.browser.arrange()
        self.sharp.setEnabled(any(r.b for r in self.visible) and self.as_grid)
        self.thin.setEnabled(self.as_grid)
        if self.gallery_hd and not any(r.b for r in self.visible):self.gallery_source(False)
        self.emptyact.hide();self.emptytext.setText('没有匹配的素材' if self.rows else "没有找到视频文件")
        tab=(self.meta or {}).get('_tabs',{}).get(self.ep) if self.folder else None
        if tab and not self.visible and not query and flt=='全部状态':
            self.emptytext.setText('轨道暂不可读，可在首页选择此时间线核验实际引用。' if tab['state']=='unavailable' else
                '部分素材记录不可用，已跳过异常项。' if tab['errors'] else '这条时间线没有可见视频。')
        self.total.setText(f"共 {len(self.visible)} 条")
        self.export.setEnabled(bool(self.visible))
        if self.visible:q.selectRow(0);self.lazy();QTimer.singleShot(0,self.lazy)
        else:self.reset_preview()
        if self.pages.currentWidget() is self.right:
            if self.visible:self.build_strip();self.review_select(self.table.currentRow())
            else:self.nav(self.gallery)
        self.tally()
    def mark(self,item):
        if self.rebuilding or item.column()!=0 or not (0<=item.row()<len(self.visible)):return
        r=self.visible[item.row()]
        if not bench.actionable(r):return
        if item.checkState()==Qt.Checked:self.chosen.add(r.uid);self.excluded.discard(r.uid)
        else:self.chosen.discard(r.uid);self.excluded.add(r.uid)
        self.tally()
    def toggleall(self,checked):
        self.rebuilding=True
        for i,r in enumerate(self.visible):
            if r.state==CHECKING and not checked:self.excluded.add(r.uid)
            if bench.actionable(r):
                self.table.item(i,0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
                if checked:self.chosen.add(r.uid);self.excluded.discard(r.uid)
                else:self.chosen.discard(r.uid);self.excluded.add(r.uid)
        self.rebuilding=False;self.tally()
    def update_state(self):
        for row in self.stats.values():row.refresh()
        atelier.home_count(self)
    def got_price(self,data):
        gen,path,val=data
        if self.generation==gen:
            self.prices[path]=val
            if not self.priceTimer.isActive():self.priceTimer.start(95)
    def clear_selection(self):
        self.chosen.clear();self.rebuilding=True
        for i,r in enumerate(self.visible):
            if bench.actionable(r):self.table.item(i,0).setCheckState(Qt.Unchecked)
        self.rebuilding=False;self.tally()
    def tally(self):
        self.automation.refresh()
        records=list(tc.distinct(bench.chosen_rows(self)))
        n=len(records)
        shown={r.uid for r in self.visible if bench.actionable(r)}
        here=len(self.chosen & shown)
        self.all.setEnabled(bool(shown));self.all.setChecked(bool(shown and here==len(shown)))
        self.all.setText(("全选筛选结果" if self.search.text() or self.filterby!="全部状态" else "全选素材")+(f"  {here}/{len(shown)}" if here else ""))
        self.clearbtn.setVisible(bool(n))
        from dreama_c import mode
        code=bench.get_mode(self)
        spec=mode(code);self.modepick.setText(f"增强 {spec.channel} · {spec.title}")
        self.modepick.setToolTip(spec.limits+f"    {spec.rate} 积分 / 秒")
        hd=sum(r.state!=MISSING for r in records);raw=n-hd
        sec,amount,unknown,bad=bench.quote(records,self.prices,code)
        out=max(0,n-here)
        hidden=f"   ·   另有 {out} 条不在本页" if out else ""
        self.picked.setText((f"已选 {n} 条"+hidden) if n else "选择要处理的素材")
        if n:
            text=(f"待超分 {raw} 条    {sec:.1f} 秒    约 {amount} 积分" if raw else "已有高清，本次回套不计费")
            if unknown:text="正在估算费用…"
            if bad:text=f"{bad} 条不适用此套餐，其余预计 {amount} 积分"
            if hd and not raw:
                lengths=[self.prices.get(str(r.a)) for r in records]
                if all(lengths):text=f'合计 {timecode(sum(v[0] for v in lengths))}    ·    回套不计费'
            if hd and raw:text+=f"   ·   已有高清 {hd} 条"
        else:text="单击选片，双击进入审片" if self.rows else "从剪映工程或本地文件开始"
        self.summary.setText(text);self.summary.setToolTip(text+"。最终费用在提交前按重复任务与实际可用文件核对。")
        if self.pages.currentWidget() is self.right:self.include_state()
        self.browser.canvas.update()
        for t in self.browser.tiles:t.update()
        self.start.setEnabled(bool(hd))
        self.start.setVisible(bool(hd))
        style='soft' if raw else 'primary'
        if self.start.objectName()!=style:
            self.start.setObjectName(style)
            self.start.setIcon(icon("checklist",ACCENT if raw else "#ffffff"))
            self.start.style().unpolish(self.start);self.start.style().polish(self.start)
        self.modepick.setVisible(bool(raw or not n))
        self.enhance_button.setVisible(bool(raw or not n))
        self.start.setText(f"回套预检  {hd}" if hd else "回套预检")
        self.enhance_button.setText(f"超分所选  {raw}" if raw else ("视频超分" if not n else "已备高清"))
        self.enhance_button.setEnabled(bool(raw or not n))
        self.enhance_button.setToolTip("仅处理勾选的待超分原片，已有高清使用回套预检" if n else "进入视频超分选择原片或成片")
    def task_center(self):
        self.motion.pause()
        import task_hub
        task_hub.show(self)
    def previews(self):
        import task_hub
        task_hub.select_previews(self)
    def rename_rows(self,idx,old,new):
        if idx!=1 or self.rebuilding:return
        for r in self.visible:
            if hasattr(r,"ui"):elide(r.ui[2],short(r.name),max(60,new-57))
    def reset_preview(self):
        self.wait.stop();self.selected=None;self.tag=None;self.meta_now=None
        self.motion.reset();self.view.fit()
        self.view.setpic(None);self.info.setText("选择一条素材");self.notetxt.clear()
        self.tc.setEnabled(False);self.ta.setEnabled(False);self.tb.setEnabled(False);self.slider.setEnabled(False)
        self.clock.setText("00:00.00");self.length.setText("/  00:00.00")
        for x in [*self.specs.values(),*self.pathlabels]:x.setText("—");x.setToolTip("")
    def select(self,i,*_):
        if self.rebuilding or not 0<=i<len(self.visible):return
        self.motion.reset();self.view.fit()
        self.selected=r=self.visible[i]
        self.browser.show_index(i)
        self.tc.setEnabled(bool(r.b and plain(r.a)));self.slide.setEnabled(self.tc.isEnabled())
        self.wait.stop()
        self.ta.setEnabled(plain(r.a));self.tb.setEnabled(bool(r.b))
        self.slider.setEnabled(plain(r.a) or bool(r.b))
        elide(self.info,short(r.name),max(240,self.width()-620))
        for lab,p in zip(self.pathlabels,self.paths()):
            elide(lab,(Path(p).parent.name or str(Path(p).parent)) if p else '未记录',self.right.width()-125)
            lab.setToolTip(p)
        note=self.log.get(r.uid,('',None))[1] or {
            CHECKING:'归档与超分版相同，正在查找实际原片…',
            RECOVERED:r.obj.get('note',''),
            REVIEW:"勾选后点「回套预检」指定草稿。"+r.obj.get('note',''),
            NO_PATH:'点「回套预检」选择分集草稿或实际工作目录。',
            MISSING:'草稿匹配此版本，尚无对应超分文件。' if r.obj.get("in_draft") else '未找到匹配的超分文件，保留原片。',
            NEW:'高清已保存。请核验剪映实际引用后替换。' if r.obj.get('_draft') else '已找到同名素材，替换前需预检。',
            DONE:r.obj['note'] if r.obj.get('note','').startswith(('所选工程','两份归档')) else '文件内容已相同，无需替换。',
            COLLIDE:'发现多个同名文件，请核对版本。',
            LOST:r.obj.get('note') or '未找到原片，点「找回原片」可自动查找。'
        }.get(r.state,r.obj.get('note',''))
        first=note.split('\n',1)[0]
        self.notetxt.setText(first if len(first)<=32 else first[:30]+'…');self.notetxt.setToolTip(note)
        self.pick(bool(r.b and ((self.high and not self.split) or not plain(r.a))))
    def pick(self,hd):
        if not self.selected:return
        self.motion.reset()
        self.high=bool(hd and self.selected.b)
        self.split=bool(self.split and self.selected.b and plain(self.selected.a))
        self.ta.setChecked(not self.high and not self.split);self.tb.setChecked(self.high and not self.split);self.tc.setChecked(self.split and self.view.mode=="pair");self.slide.setChecked(self.split and self.view.mode=="slide")
        self.view.setpic(None);self.meta_now=None
        for x in self.specs.values():x.setText('—')
        self.clock.setText("00:00.00");self.length.setText("/  00:00.00")
        self.preview()
    def position(self,x):
        if not self.selected:return
        if self.motion.seek(x):return
        if self.meta_now:self.clock.setText(timecode(x*self.meta_now[3]/1000))
        self.pair_tags=();self.tag=None;self.wait.start(65)
    def request(self,p,t,k):
        tag=(self.generation,str(p),t,k)
        if tag not in self.cache and tag not in self.queued:
            self.queued.add(tag)
            self.pool.start(Read(self.bridge,tag,p,t/1000,k),2 if k>140 else 0)
        return tag
    def preview(self):
        if self.pages.currentWidget() is not self.right or not self.selected or self.busy or self.motion.worker:return
        self.pair_tags=()
        if self.split:
            self.tag=None;self.pair_tags=tuple(self.request(p,self.slider.value(),1080) for p in (self.selected.a,self.selected.b))
            self.show_split();return
        p=self.selected.b if self.high else self.selected.a
        self.tag=self.request(p,self.slider.value(),1080)
        if self.tag in self.cache:self.paint_preview(self.cache[self.tag])
    def paint_preview(self,data):
        if not data:
            self.view.setpic(None);self.view.setText("预览不可用");return
        meta,pic=data;self.meta_now=meta
        self.view.setpic(QPixmap.fromImage(pic))
        for x in self.specs.values():x.setSizePolicy(QSizePolicy.Minimum,QSizePolicy.Preferred)
        self.clock.setText(timecode(self.slider.value()/1000*meta[3]))
        self.length.setText('/  '+timecode(meta[3]))
        for k,v in zip(self.specs.values(),[dim(meta),f'{meta[2]:.3f}'.rstrip('0').rstrip('.')+' fps',str(meta[4] or '—')+' 帧']):k.setText(v)
    def lazy(self,*_):
        if self.rebuilding or not self.visible or self.busy:return
        self.browser.load_visible()
        if self.as_grid:return
        q=self.table
        first=max(0,q.rowAt(0));last=min(len(self.visible),first+q.viewport().height()//65+4)
        for i in range(first,last):
            r=self.visible[i]
            for j,p in [(2,r.a),(3,r.b)]:
                if p is None:continue
                tag=self.request(p,160,120)
                if tag in self.cache:self.paint_item(i,j,self.cache[tag])
    def paint_item(self,i,j,res):
        q=self.table;item=q.item(i,j)
        if not item:return
        if not res:item.setText('无法读取');return
        meta,pic=res
        item.setText(dim(meta))
        if j==2:
            r=self.visible[i]
            px=QPixmap.fromImage(pic).scaled(31,51,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            r.ui[0].setPixmap(px)
            r.ui[1].setText(timecode(meta[3])+'   ·   '+f'{meta[2]:g} fps')
    def got(self,tag,res):
        gen,path,pos,k=tag
        if gen!=self.generation:return
        self.queued.discard(tag);self.cache[tag]=res

        if k==124:
            for i,r in enumerate(self.visible):
                if str(r.a)==path or str(r.b)==path:self.strip_icon(i,res)
        elif k==440:
            if res and path not in self.prices:
                try:self.got_price((gen,path,(res[0][3],res[0][2],Path(path).stat().st_size)))
                except OSError:pass
            for t in self.browser.tiles:
                if str(self.thumbnail_path(t.r))==path:self.browser.fill(t,res)
        elif k==120:
            for i,r in enumerate(self.visible):
                if str(r.a)==path:self.paint_item(i,2,res)
                if r.b and str(r.b)==path:self.paint_item(i,3,res)
        else:
            if tag in getattr(self,"pair_tags",()):self.show_split()
            if tag==getattr(self,"tag",None):self.paint_preview(res)
            prev=[t for t in self.cache if t[3]>440]
            for t in prev[:-26]:self.cache.pop(t,None)

    def job(self,title,fn,success):
        if self.busy:return
        self.motion.reset()
        self.wait.stop()
        self.pool.clear();self.queued.clear()
        self.busy=Busy(self,title)
        task=self.task=Task(self,fn);self.on_success=success
        task.progress.connect(self.progress)
        task.finished.connect(self.complete)
        self.busy.show();task.start()
    def progress(self,s):
        if self.busy:
            elide(self.busy.note,s,446)
            stop=getattr(self.busy,'skip_search',None)
            if stop:
                if '自动检查本机' in s or '查找本机原片' in s:stop.show()
                elif s.startswith('整理 '):stop.hide()
    def complete(self):
        dlg=self.busy;self.busy=None
        task=self.task;self.task=None
        cb=self.on_success;self.on_success=None
        dlg.done(0);dlg.deleteLater()
        task.deleteLater()
        if task.err:warn(self,"操作未完成",task.err)
        else:
            try:cb(task.result)
            except Exception as ex:warn(self,"操作未完成",str(ex))
        if not self.busy:self.lazy();self.preview()
    def recover_on_open(self,folder):
        if self.folder!=folder or self.busy or self.preparing or self.render_wait or (self.queue and not self.queue.done):return
        if not self.meta.get('catalog_checked') or any(r.state==LOST and not r.obj.get('_pool') for r in self.rows):self.refresh_index()
    def find_media(self,title,work,success):
        if self.busy:return
        from media_search import Search
        searcher=Search(timelines=True)
        def ready(result):
            self.searched_on_open=getattr(self,'searched_on_open',set())
            success(result)
            if self.folder:self.searched_on_open.add(self.folder)
            visible=list(tc.distinct(r for r in self.rows if not r.obj.get('_pool')))
            count=sum(r.state==LOST for r in visible)
            if count:
                tip=f'已归集 {len(visible)-count} 条，{count} 条未匹配，已跳过。悬停查看原因。'
                self.summary.setText(tip);self.summary.setToolTip(tip)
        self.job(title,lambda:work(searcher),ready)
        def skip():
            searcher.stop.set()
            stop.setText("仅整理已找到的素材");stop.setEnabled(False)
        stop=btn("跳过扩大搜索",None,skip,"quiet","继续整理已匹配的素材")
        self.busy.l.addWidget(stop)
        stop.hide()
        self.busy.skip_search=stop
    def organize(self):
        d=ImportDialog(self)
        if d.exec():
            dest=d.dest.value();extra=d.extra.value()
            args=d.paths,dest,[extra] if extra else [],d.eps.text().strip()
            self.find_media("搜索并整理分集素材",lambda q:collect(*args,searcher=q),lambda result:self.load(dest))
    def refresh_index(self):
        if not self.folder:return
        folder,m=self.folder,self.meta
        def done(result):
            self.reload()
            missing=split_projects(result["projects"])[1]
            if missing:
                self.summary.setText(f'已重新搜索，共 {len(result["rows"])} 条。跳过 {len(missing)} 个失效草稿，保留原清单。')
                self.summary.setToolTip('\n'.join(map(str,missing)))
            elif result.get('local_inventory'):
                stats=result['local_inventory']
                eps={v['ep'] for v in result['rows'] if v['ep']}
                note=f"已核对 {stats['linked_count']} 份工程副本，整理出 {len(self.rows)} 条素材，覆盖 {len(eps)} 集"
                if stats['conflicts']:note+=f"。另有 {stats['conflicts']} 处归属冲突"
                self.summary.setText(note);self.summary.setToolTip(note)
        self.find_media("自动查找原片",lambda q:refresh_index(folder,m,searcher=q),done)
    def manual_pick(self,dirs=None):
        d=Manual(self)
        if dirs:
            d.orig.text.setText(str(dirs[0]));d.hd.text.setText(str(dirs[1]))
        if d.exec():self.load(manual=(d.orig.value(),d.hd.value(),d.end.text().strip()))
    def prepare(self,selected,fallback=False,work=None,export=False):
        if not self.manual:return studio.print_plan(self.folder,fallback=fallback,work=work,export=export,selection=selected)
        a,b,s=self.manual
        if not export and (a.is_relative_to(BASIC) or a.is_relative_to(studio.HOME) or (a.parent/HERE).exists()):
            raise ValueError('这是归档或备份目录。请改选剪映正在读取的实际工作目录。')
        rows=scan(a,b,s,notify=lambda n:print("核对 "+n),include={key(Path(n)) for e,n in selected})
        plans=defaultdict(list);copies=[];report=[]
        for r in rows:
            if (0,r.name) not in selected and r.status!=COLLIDE:continue
            p=a/r.name
            if r.status==READY:
                plans[a].append(r);copies.append((0,r.name,r.src,r.new))
            elif export and plain(p) and r.status not in (EXTRA,COLLIDE):copies.append((0,r.name,p,swap.digest(p)))
            report.append([0,r.name,r.status,str(p),str(r.src or ""),r.info])
        if not report:raise ValueError("素材已变化，请刷新目录。")
        return plans,copies,report
    def begin(self,selection=None):
        self.motion.reset()
        if queue_ui.active(self):return
        chosen=selection if selection is not None else {r.uid for r in bench.chosen_rows(self) if r.state!=MISSING}
        if not chosen:return
        fallback=False;work=None
        if self.folder:
            rows=[r for r in self.rows if r.uid in chosen]
            if any(r.obj.get('_draft') and r.ep for r in rows):
                return queue_ui.scan_selected(self,{r.ep for r in rows},bench.get_mode(self),
                                              auto=True,local_selection=chosen)
            choices={str(Path(r.obj["found"]).parent) for r in rows if r.state in (NO_PATH,RECOVERED,REVIEW)
                     and r.obj.get("found") and plain(Path(r.obj["found"]))}
            episodes={r.ep for r in rows}
            local=[]
            if len(episodes)==1 and 0 not in episodes:
                local=pair_recovery.linked_folders(self.draft_views.get(next(iter(episodes))))
                if not local:local=[p for p in drafts() if episode(p.name) in episodes and local_media(p)]
            d=Source(self,choices,len(chosen),local,all(r.state in (NO_PATH,RECOVERED,REVIEW,OTHER) for r in rows))
            if not d.exec():return
            fallback=d.fallback;work=d.work
        def preflight():
            result=self.prepare(chosen,fallback,work)
            return (*result,media_access.inspect_files(media_access.targets(result[0])))
        self.job("正在核对视频、音轨和文件占用",preflight,self.review)
    def review(self,values):
        plans,copies,report,access=values
        self.log.update({(e,n):(st,info) for e,n,st,p,h,info in report})
        self.rebuild()
        dlg=Review(self,report,plans,access)
        if dlg.exec() and plans and dlg.confirm.isChecked():
            total=sum(len(x) for x in plans.values())
            def finished(_):
                self.reload()
                for e,n,st,path,*_ in report:
                    if st==READY:
                        self.log[e,n]=("已替换","已写入 "+path)
                        self.excluded.add((e,n))
                self.rebuild()
                warn(self,"替换完成",f"已替换并核对 {total} 条。原片已备份，可在「备份记录」中还原。\n\n请重新打开剪映查看原工程。")
            self.job("正在备份并替换",lambda:studio.commit(plans,True),finished)
    def do_export(self):
        selected=set(self.chosen) or {r.uid for r in self.visible}
        if not selected:return
        d=Dialog(self,"另存同名工作版")
        d.sub(f"将{'勾选' if self.chosen else '本页'}的 {len(selected)} 条素材另存到新文件夹。已通过校验的使用超分版，其余保留原片。不会改动现有工作文件。")
        dest=d.field("保存到",Field('选择上级目录',str(self.folder.parent if self.folder else self.manual[0].parent)))
        d.footer("检查并另存")
        if not d.exec():return
        base=dest.value()
        if not base or not base.is_dir():return warn(self,"请选择保存目录","保存位置不存在。")
        stamp=datetime.now().strftime("%Y%m%d_%H%M%S")
        out=base/("同名工作版_"+stamp)
        def export():
            plans,copies,report=self.prepare(selected,export=True)
            left=selected-{(e,n)for e,n,*_ in copies}
            if left:raise ValueError("以下原片缺失、被修改或重名，未导出不完整的工作版。请核对后重试。\n\n"+'\n'.join(n for e,n in sorted(left)[:8]))
            studio.make_set(out,copies)
            return len(copies),sum(st==READY for e,n,st,*_ in report)
        def done(res):
            total,used=res
            warn(self,"另存完成",f"已写入 {total} 条，其中 {used} 条采用超分版，其余沿用原片。\n\n{out}")
            showfile(out)
        self.job("核对并保存工作版",export,done)
    def restore(self):
        if queue_ui.active(self):return
        d=Backups(self,swap.history())
        if d.exec():
            job,meta=d.selected
            def done(_):
                self.reload();warn(self,"还原完成","已还原该批次，备份仍保留。")
            self.job("核对并还原素材",lambda:swap.restore(job,meta),done)
    def help(self):
        d=Dialog(self,"使用说明",610)
        d.resize(610,min(690,QApplication.primaryScreen().availableGeometry().height()-70))
        view=QScrollArea();view.setWidgetResizable(True);view.setFrameShape(QFrame.NoFrame)
        inner,body_layout=box('v',m=(0,0,12,0),gap=9)
        view.setWidget(inner);d.l.addWidget(view,1)
        for h,body in [
            ("首次使用","点「从剪映整理」，勾选本机草稿。未列出工程时，点「浏览其他草稿」选择工程目录。默认素材目录为 "+str(BASIC)+"，整理前可修改。"),
            ("账号与运行环境","无需安装 Python。时间线预览和导出核验需要本机剪映专业版。使用剧梦超分时，请填写自己的 CLI 令牌，网页登录需要 WebView2。"),
            ("本机备份","备份目录为 "+str(studio.BACKUPS)+"。更换 EXE 存放位置不影响此目录。"),
            ("选片与费用","点集名打开画廊，单击素材勾选，双击审片。切换集数和搜索都会保留勾选。底部切换套餐可看预估积分。已有高清的素材用「回套预检」。"),
            ("播放与成片","进入审片后按空格播放。顶部「预览成片」核对工程及当前时间线。可选择正在编辑的工程、缓存或本地成片。确认预览和费用后才提交。"),
            ("项目列表","点击左上角项目名，在「从列表移除」中选择项目。保留所有文件，随时可用「恢复到列表」找回。"),
            ("拆分时间线","在首页顶部选择「拆分时间线」。只核对所选总工程的原素材，不从其他副本或超分目录补入。原草稿保持不变。"),
            ("智能超分","在首页勾选集数，或用「全选素材」「只选待超分」。左侧选套餐和模式。需要自动替换时打开开关，核对费用和路径后再确认。"),
            ("任务中心","准备多集成片时先读取本地缓存，再按顺序导出。意外中断的超分队列可在这里核对并恢复，已提交的任务优先查询原回执。"),
            ("视频超分","增强 A 可选 1K、2K，增强 C 可选闲时、优先。原素材和成片都能选择套餐。在「原素材」页可勾选「超分完成后自动替换」。确认目标后，逐条校验、备份并替换。手动添加的原片在原路径替换，粗剪成片只另存。剧梦令牌每 7 天验证一次。确认上传后会消耗积分。"),
            ("整理素材","从剪映整理可读取本机草稿的素材清单。选集后，点击画廊上方的「超分」文件夹即可放入新视频。保留原文件名与版次，支持自动识别视频增强 A、C 后缀。按 F5 刷新。"),
            ("提交方式","默认跟随剧梦连续提交。可在费用确认页选「自定义上限」，或在任务队列中调整后点「应用」。上限按本批云端排队与增强中的总数计算。调低不会取消已交任务。"),
            ("保存与退出","在队列或主窗口关闭时点「保存进度并退出」，下次启动会核对原任务后继续。已提交的任务只查询原回执，待确认项不会重新付费。"),
            ("更改位置","在确认处理范围时选中素材，点「修改本条」可取消多余副本、选择其他同内容原片、指定结果目录。也可批量改目录。已保存到自选目录的高清文件会按原任务记录配对。"),
            ("核对版本","进入审片后点「滑动」拖动分隔线。滚轮放大，空格播放或暂停，左右方向键逐帧查看。也可直接拖入两个文件夹手动配对。"),
            ("替换到剪映","首页勾选集数，点「核验引用并替换」。轨道路径不可读时，保存并退出剪映，映序会用独立副本核对导出引用。请确认外链路径，共用原片的工程也会受影响。"),
            ("备份与还原","原位替换沿用原路径和文件名，会影响引用同一素材的所有工程。可在备份记录中还原。如只想收集文件，选择「另存工作版」。它将另存列表中所有素材。")]:
            body_layout.addWidget(label(h,WHITE,14,True))
            paragraph=label(body,DIM,13);paragraph.setWordWrap(True);body_layout.addWidget(paragraph);body_layout.addSpacing(5)
        def notices():
            box=Dialog(d,'第三方组件与许可',730)
            text=QPlainTextEdit()
            text.setReadOnly(True);text.setMinimumHeight(365)
            text.setPlainText((Path(__file__).parent/'notices.txt').read_text(encoding='utf-8'))
            box.l.addWidget(text,1);box.footer("关闭",cancel=None);box.exec()
        d.footer("关闭",btn("第三方组件与许可",None,notices,"quiet"),cancel=None);d.exec()

def launch():
    import tempfile
    app=QApplication(sys.argv);setup(app)
    test=os.getenv('JY_UI_TEST')
    if test and Path(test).suffix.lower()!='.png':test=None
    if not test:
        from PySide6.QtCore import QLockFile
        import dreama_c
        dreama_c.ROOT.mkdir(parents=True,exist_ok=True)
        lock=QLockFile(str(dreama_c.ROOT/'yingxu.queue.lock'))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            warn(None,'无法再次启动','请先查看托盘中的映序。为避免同时处理同一批任务，当前窗口不会启动。')
            return 0
        agent_check=QLockFile(str(dreama_c.ROOT/'yingxu.agent.lock'))
        agent_check.setStaleLockTime(0)
        if not agent_check.tryLock(0):
            warn(None,'映序正在处理任务','Agent 正在写入，请等待处理完成后打开映序。')
            return 0
        agent_check.unlock()
    def error(t,v,tb):
        txt=''.join(traceback.format_exception(t,v,tb))
        path=Path(tempfile.gettempdir())/'JY_conform_error.log'
        try:path.write_text(txt,encoding="utf8")
        except OSError:pass
        if test:
            sys.__excepthook__(t,v,tb) if sys.stderr else None
            app.exit(1)
        else:warn(None,"运行时出现问题",str(v)+'\n\n详细信息已保存到 '+str(path))
    sys.excepthook=error
    w=Main()
    if not test:
        import agent_live
        agent_live.listen(w)
    if test:
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.resize(1230,786)
    w.show()
    if test:
        def sample():
            w.grab().save(test)
            w.close();app.quit()
        if '--check-local' in sys.argv:
            def local_check():
                import draft_render as dr
                name="Conform_"+dr.uuid.uuid4().hex
                folder=Path(test).parent
                code=dr.isolated([sys.executable,'--desktop-check',name],name,dr.threading.Event(),folder/'stop_check',lambda s:None,25)
                media=w.visible[0].a
                import jy_local_export as native
                assert len(native.TITLE_SHAPES)==8 and native.TITLE_LENGTH==10
                if os.environ.get("JY_CHECK_PREVIEW"):
                    source=Path(os.environ['JY_CHECK_PREVIEW'])
                    if os.environ.get('JY_CHECK_LINE'):
                        import preview_copy
                        media,ver=preview_copy.lookup(source,os.environ['JY_CHECK_LINE'],dr.CACHE)
                    else:media,ver=dr.cached(source)
                    assert media and native.checkmovie(media)>0
                    p=preview_ui.Screening(w,media,source,ver)
                else:p=preview_ui.Screening(w,media)
                p.setAttribute(Qt.WA_DontShowOnScreen);p.audio.setMuted(True);p.show()
                def complete():
                    ok=p.frames and p.ok.isEnabled() and p.player.duration()>0
                    (folder/'runtime.txt').write_text(f'desktop={code} media={ok} ms={p.player.duration()}',encoding='utf8')
                    p.reject();w.table.selectRow(3);w.compare_frame();QTimer.singleShot(900,sample)
                QTimer.singleShot(3000,complete)
            QTimer.singleShot(5000,local_check)
        elif '--check-dreama' in sys.argv:
            # Packaging check. Run the same read-only login flow, never create a task.
            gate=enhance_ui.Gate(w)
            gate.setAttribute(Qt.WA_DontShowOnScreen)
            def checked():
                if gate.busy:
                    QTimer.singleShot(120,checked)
                    return
                ok=gate.result()==QDialog.Accepted and gate.state=="ready"
                if ok:
                    gate.api.close()
                    sample()
                else:
                    gate.grab().save(test)
                    gate.close();w.close();app.exit(2)
            gate.show()
            QTimer.singleShot(250,checked)
        else:QTimer.singleShot(6400,sample)
    return app.exec()

if __name__=='__main__':sys.exit(launch())
