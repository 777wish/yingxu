"""映序 · episode home, automated enhancement, gallery navigation and review strip."""
import re
from collections import Counter
from PySide6.QtCore import Qt,QRect,QTimer,QEvent
from skin import *
from browser_ui import text
import bench,queue_ui,task_hub
import timeline_catalog as tc

def visible_rows(rows):
    return list(tc.distinct(r for r in rows if not r.obj.get('_pool')))

def selectable(m):
    return {e for i,(e,entry) in enumerate(m.stats.items(),1) if e and entry.items and not m.episodes.item(i).isHidden()}

def filter_tabs(m):
    if not getattr(m,'stats',None):return
    n=m.timeline_filter.currentData()
    tabs=(getattr(m,'meta',None) or {}).get('_tabs',{})
    for i,(e,row) in enumerate(m.stats.items(),1):
        hide=bool(n and n not in tabs.get(e,{}).get('episodes',()))
        m.episodes.item(i).setHidden(hide)
        if hide:row.box.setChecked(False)
    home_count(m)

def project_title(m):
    if not m.folder:return m.manual[0].name if m.manual else '我的剪辑'
    prefixes=[r.name.split('-第',1)[0] for r in m.rows if '-第' in r.name]
    if prefixes:
        title,num=Counter(prefixes).most_common(1)[0]
        if num>len(m.rows)*.55 and title:return title.rstrip('-_ ')
    return re.sub(r'[_ ]整理\d*$','',m.folder.name)

def episode_name(ep):
    return '全部素材' if ep is None else (f'第 {ep} 集' if ep else '未识别集数')

def menu_episode(m):
    d=QMenu(m)
    for i in range(m.episodes.count()):
        ep=m.episodes.item(i).data(Qt.UserRole)
        ep=None if ep<0 else ep
        a=d.addAction(tc.display(m,ep),lambda checked=False,e=ep:m.open_episode(e))
        a.setCheckable(True);a.setChecked(m.ep==ep)
    d.exec(m.epmenu.mapToGlobal(m.epmenu.rect().bottomLeft()))

def pending_row(r):
    return r.state==bench.MISSING and not r.obj.get('_remote') and bench.actionable(r)

def compress_ids(eps):
    groups=[]
    for ep in sorted(eps):
        if groups and ep==groups[-1][1]+1:groups[-1][1]=ep
        else:groups.append([ep,ep])
    return "、".join(str(a) if a==b else f"{a}–{b}" for a,b in groups)

def scope_estimate(m):
    selected=visible_rows(r for r in m.rows if r.ep in m.episode_picks)
    raw=[r for r in selected if pending_row(r)]
    return raw,bench.quote(raw,m.prices,bench.get_mode(m))

class Toggle(QCheckBox):
    def __init__(self):
        super().__init__()
        self.setFixedSize(42,26);self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("超分完成后自动备份并替换原素材")
    def hitButton(self,point):return self.rect().contains(point)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else '#ACBEBD'));p.drawRoundedRect(QRectF(1,1,40,24),12,12)
        p.setBrush(QColor('#FFFFFF'));p.drawEllipse(QRectF(19 if self.isChecked() else 3,3,20,20))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush);p.setPen(QColor('#306F84'));p.drawRoundedRect(QRectF(.5,.5,41,25),12,12)
        p.end()

class SmartPanel(QFrame):
    """Selection, pricing and explicit write intent for this project only."""
    def __init__(self,m):
        super().__init__()
        self.m=m;self.previous={};self.setFixedWidth(350)
        self.setObjectName('smartPanel')
        self.setStyleSheet("""
        QFrame#smartPanel{background:qlineargradient(x1:0,y1:0,x2:0.65,y2:1,stop:0 #E8F4F0,stop:0.6 #F2F7F5,stop:1 #E9F3F1);border-right:1px solid #DFEAE6;}
        QFrame#pills{background:#DBE9E5;border-radius:12px;}
        QPushButton#choice{min-height:32px;border:0;border-radius:9px;background:transparent;color:#486961;padding:0 4px;}
        QPushButton#choice:hover{background:#EAF4F0;}
        QPushButton#choice:checked{background:white;color:#14685F;font-weight:600;}
        QPushButton#primary{font-size:15px;min-height:46px;border-radius:14px;}
        QPushButton#primary:disabled{background:#D2E4DF;color:#4F7770;}
        """)
        v=QVBoxLayout(self);v.setContentsMargins(25,23,25,20);v.setSpacing(0)
        top,h=box(gap=10)
        mark=QLabel();mark.setPixmap(icon('wave',ACCENT,23).pixmap(23,23));h.addWidget(mark)
        h.addWidget(label("智能超分",WHITE,23,True));h.addStretch()
        v.addWidget(top);v.addSpacing(9)
        self.pipeline=label('核对素材和费用后，自动完成以下步骤',DIM,12);v.addWidget(self.pipeline)
        v.addSpacing(15)
        self.steps=[]
        row,h=box(gap=2)
        for index,(symbol,caption) in enumerate([('cloud','批量超分'),('import','下载校验'),('folder','另存高清')]):
            if index:
                bar=line();bar.setStyleSheet('background:#AACBC2;');h.addWidget(bar,1)
            step,col=box('v',gap=5);step.setFixedWidth(69)
            glyph=QLabel();glyph.setFixedSize(33,33);glyph.setAlignment(Qt.AlignCenter)
            glyph.setStyleSheet("background:#FCFFFE;border:1px solid #D4E7E1;border-radius:16px;")
            glyph.setPixmap(icon(symbol,ACCENT,18).pixmap(18,18))
            col.addWidget(glyph,0,Qt.AlignHCenter)
            word=label(caption,ACCENT,12,True);word.setAlignment(Qt.AlignCenter);col.addWidget(word)
            self.steps.append((glyph,word));h.addWidget(step)
        v.addWidget(row);v.addStretch(3)
        def heading(title):
            row,h=box();h.addWidget(label(title,WHITE,14,True));h.addStretch()
            hint=label('',DIM,12);h.addWidget(hint);v.addWidget(row);v.addSpacing(8)
            return hint
        def pills(names,fn):
            row,h=box(m=(3,3,3,3),gap=3);row.setObjectName('pills');row.setFixedHeight(38)
            buttons=[]
            for i,title in enumerate(names):
                b=btn(title,None,lambda i=i:fn(i),'choice')
                b.setCheckable(True);h.addWidget(b,1);buttons.append(b)
            v.addWidget(row)
            return buttons
        self.rate=heading('剧梦套餐')
        self.packages=pills(['视频增强 C','视频增强 A'],self.package)
        v.addSpacing(18)
        row,h=box()
        self.caption=label('',WHITE,14,True);h.addWidget(self.caption);h.addStretch()
        self.limit=label('',DIM,11);h.addWidget(self.limit)
        v.addWidget(row);v.addSpacing(8)
        self.modes=pills(['',''],self.variant)
        v.addStretch(2)
        row,h=box(gap=8)
        self.auto=Toggle()
        toggle=btn('自动替换原素材',None,self.auto.toggle,'small')
        toggle.setStyleSheet("QPushButton#small{font-size:14px;font-weight:600;padding:0;text-align:left;}")
        toggle.setToolTip("本次超分完成后，先备份再替换你确认的文件。")
        h.addWidget(toggle);h.addStretch();h.addWidget(self.auto);v.addWidget(row)
        self.after=label('',DIM,12);self.after.setWordWrap(True);v.addSpacing(3);v.addWidget(self.after)
        v.addStretch(3)
        sep=line();sep.setStyleSheet('background:#D1E2DD');v.addWidget(sep)
        v.addSpacing(14)
        row,h=box();h.addWidget(label('预计积分',WHITE,14,True));h.addStretch()
        self.duration=label('',DIM,12);h.addWidget(self.duration);v.addWidget(row)
        self.estimate=label('',ACCENT,33,True);v.addWidget(self.estimate)
        self.note=label('',DIM,12);self.note.setWordWrap(True);self.note.setMinimumHeight(33);v.addWidget(self.note)
        v.addSpacing(11)
        m.smart=btn('智能超分',None,self.start,'primary')
        v.addWidget(m.smart)
        self.auto.toggled.connect(self.refresh)
        self.sync_mode()
    def sync_mode(self):
        spec=bench.c.mode(bench.get_mode(self.m))
        self.previous[spec.channel]=spec.code
        self.codes=[k for k,x in bench.c.MODES.items() if x.channel==spec.channel]
        self.caption.setText('生成模式' if spec.channel=='C' else '目标分辨率')
        self.rate.setText(f'{spec.rate} 积分 / 秒')
        self.limit.setText(spec.limits.replace('单条 ≤ ','≤ '))
        for b,name in zip(self.packages,('C','A')):b.setChecked(spec.channel==name)
        for b,k in zip(self.modes,self.codes):
            b.setText(bench.c.mode(k).title);b.setChecked(k==spec.code)
    def package(self,i):
        channel=('C','A')[i]
        bench.set_mode(self.m,self.previous.get(channel,('low','a1k')[i]))
    def variant(self,i):bench.set_mode(self.m,self.codes[i])
    def start(self):
        m=self.m
        if m.queue and not m.queue.done:return m.queue.show()
        if not m.episode_picks:return
        queue_ui.smart(m,set(m.episode_picks),auto=self.auto.isChecked(),only_pending=m.only_pending)
    def refresh(self,*_):
        m=self.m
        self.sync_mode()
        eps=m.episode_picks
        auto=self.auto.isChecked()
        glyph,word=self.steps[-1]
        glyph.setPixmap(icon('backup' if auto else 'folder',ACCENT,18).pixmap(18,18))
        word.setText('备份替换' if auto else '另存高清')
        self.after.setText('替换前自动备份，提交前可核对文件路径。' if auto else '仅保存高清文件，保留原素材。')
        raw,(sec,cost,pending,bad)=scope_estimate(m)
        ready=len(picked_hd(m)) if not m.only_pending else 0
        available=len(raw)-bad
        self.estimate.setText('—' if not eps else '估算中…' if pending else f'{cost:,}')
        self.duration.setText(f'{available} 条待超分'+(f'  ·  {sec:.1f} 秒' if not pending else '') if eps else '尚未选集')
        self.note.setText('在右侧勾选集数，或点「全选素材」。' if not eps else
            f'{bad} 条不适用当前套餐，未计入估算。' if bad else
            '已有高清可直接回套，无需再次超分。' if not raw and ready else
            '所选范围内暂无可处理的原片。' if not raw else
            '按原片时长估算，提交前核对费用和重复任务。')
        self.note.setStyleSheet(f'color:{AMBER if bad else DIM};font-size:12px;')
        if getattr(m,'queue',None) and not m.queue.done:
            self.duration.setText('当前批次正在处理' if not m.queue.run.paused else '当前批次已暂停')
            self.estimate.setText('—')
            self.note.setText('已提交的任务会跟踪原回执，进度请查看任务队列。')
            m.smart.setText('查看任务队列');m.smart.setEnabled(True)
            return
        m.smart.setText(('智能超分并替换' if auto else '智能超分') if raw or not ready else '核对高清并替换' if auto else '已配齐高清')
        probe=any(r.ep in eps and r.obj.get('_pool') and r.obj.get('archive') for r in m.rows)
        if probe and not raw and not ready:
            m.smart.setText('核验时间线引用')
            self.note.setText('先在本机确认剪映实际读取的文件，再计算费用。')
        m.smart.setEnabled(bool(eps and 0 not in eps and (raw or (auto and ready) or probe)))
        m.smart.setToolTip('先核对素材与费用。确认后自动执行，已提交任务会优先查询原记录。')
        selected=visible_rows(r for r in m.rows if r.ep in eps)
        if selected and not probe and all(r.obj.get('_copy_confirmed') and r.state==bench.DONE for r in selected):
            m.smart.setText('工程副本已替换')
            m.smart.setEnabled(False)
            self.note.setText('已核对工程副本，无需再次超分。当前轨道引用尚未核验。')
            self.duration.setText(f'{len(selected)} 条已替换 · 无待提交任务')
            m.smart.setToolTip(self.note.text())
        if 0 in eps:self.note.setText('未识别集数的素材请从画廊选择。')

class Meter(QWidget):
    def __init__(self):
        super().__init__();self.setMinimumWidth(60);self.n=1;self.f=0.;self.tint=ACCENT
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        n=self.n if self.n<min(24,self.width()/9) else 1
        w=(self.width()-4*(n-1))/max(1,n);y=(self.height()-6)/2
        p.setPen(Qt.NoPen)
        for i in range(n):
            x=(w+4)*i;p.setBrush(QColor('#E5EAE5'));p.drawRoundedRect(QRectF(x,y,w,6),3,3)
            f=min(1.,max(0.,n*self.f-i))
            if f>0:
                p.setBrush(QColor(self.tint));p.drawRoundedRect(QRectF(x,y,w*f,6),3,3)
        p.end()

class Episode(QWidget):
    def __init__(self,m,ep,items,ctx):
        super().__init__();self.m=m;self.ep=ep;self.items=items
        row=QHBoxLayout(self);row.setContentsMargins(13,3,12,3);row.setSpacing(17)
        self.setCursor(Qt.PointingHandCursor);self.setObjectName("episode")
        self.setAttribute(Qt.WA_StyledBackground,True)
        self.box=QCheckBox();self.box.setAccessibleName("勾选"+tc.display(m,ep))
        self.box.setToolTip('加入分集操作范围');self.box.setCursor(Qt.PointingHandCursor)
        self.box.setStyleSheet("QCheckBox::indicator{width:19px;height:19px;border-radius:10px;}")
        self.box.toggled.connect(self.toggle);row.addWidget(self.box)
        desc,lines=box('v',gap=2);desc.setFixedWidth(154)
        title=label('',WHITE,15,True);title.setTextFormat(Qt.PlainText);elide(title,tc.display(m,ep),150);lines.addWidget(title)
        self.project=label('',DIM,11);self.project.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        lines.addWidget(self.project);row.addWidget(desc)
        self.meter=Meter();row.addWidget(self.meter,1)
        self.previewed=label('成片就绪',SEA,11)
        self.previewed.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.previewed.setFixedWidth(48)
        row.addWidget(self.previewed)
        self.tag=label('',DIM,13);self.tag.setAlignment(Qt.AlignRight|Qt.AlignVCenter);self.tag.setFixedWidth(116);row.addWidget(self.tag)
        arrow=QLabel();arrow.setPixmap(icon('next','#65827f',15).pixmap(15,15));row.addWidget(arrow)
        for child in (desc,self.meter,self.tag,arrow):child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.source(ctx);self.highlight()
    def source(self,ctx):
        if ctx:
            elide(self.project,ctx.label,149);self.setToolTip(ctx.tip)
        else:self.project.setText('本地文件')
    def highlight(self):
        color='#e6f2ed' if self.box.isChecked() else ('#f3f7f4' if self.underMouse() else 'transparent')
        self.setStyleSheet('QWidget#episode{background:'+color+';border-radius:14px;}')
    def enterEvent(self,e):self.highlight()
    def leaveEvent(self,e):self.highlight()
    def toggle(self,selected):
        self.highlight()
        if selected:self.m.episode_picks.add(self.ep)
        else:self.m.episode_picks.discard(self.ep)
        if not self.m.group_updating:
            if not self.m.episode_picks:self.m.only_pending=False
            home_count(self.m)
    def mouseReleaseEvent(self,e):
        if e.button()==Qt.LeftButton and self.rect().contains(e.pos()):self.m.open_episode(self.ep)
    def refresh(self):
        m=self.m;rr=visible_rows(self.items);n=len(rr)
        t,color,f=bench.progress(m,self.ep,rr)
        tab=(getattr(m,'meta',None) or {}).get('_tabs',{}).get(self.ep)
        if tab:
            copies=sum(bool(r.obj.get('_copy_confirmed')) and r.state==bench.DONE for r in rr)
            if copies:
                t,color,f=f'副本已替换 {copies}/{n}',SEA if copies==n else AMBER,copies/n
                self.tag.setToolTip('按替换记录和文件内容核对工程副本。实际播放路径需要单独核验。')
            elif tab.get('_empty'):
                t,color,f='空时间线',DIM,0
                self.tag.setToolTip('剪映确认此时间线没有片段，已跳过，不会扣费。')
            elif tab['state']=='unavailable' and not any(r.obj.get('_proven') for r in rr):
                t,color=('待核验引用' if self.items else '轨道不可读'),AMBER
            elif not n:t,color=('部分记录异常',AMBER) if tab['errors'] else ('无可见视频',DIM)
            elif tab['state']=='backup' and any(not r.obj.get('_proven') for r in rr):t,color=f'{n} 条 · 待核验',AMBER
            elif tab['errors']:t,color=f'{n} 条 · 有异常',AMBER
        self.meter.n=n;self.meter.f=f;self.meter.tint=ACCENT if color==BLUE else '#63968D'
        self.previewed.setText('成片就绪' if self.ep in m.ready_eps else '')
        self.tag.setStyleSheet(f"font-size:13px;font-weight:{600 if color==SEA else 400};color:{color};")
        elide(self.tag,t,115);self.meter.update()

def picked_hd(m):
    return {r.uid for r in m.rows if r.ep in m.episode_picks and r.b and bench.actionable(r)}

def home_count(m):
    s=m.episode_picks
    n=len(s);hd=len(picked_hd(m)) if not m.only_pending else 0
    total=len(visible_rows(r for r in m.rows if r.ep in s and (not m.only_pending or pending_row(r))))
    for e,entry in m.stats.items():
        entry.box.setEnabled(bool(entry.items) and (not m.only_pending or any(pending_row(r) for r in entry.items)))
        entry.box.setToolTip('已过滤已有高清，点「只选待超分」恢复' if not entry.box.isEnabled() else '加入分集操作范围')
    names=compress_ids(s)
    m.home_selected.setText((f'已选 {n} 集   ·   {total} 条'+('待超分' if m.only_pending else '素材')) if n else '选择集数')
    m.home_selected.setToolTip(f'第 {names} 集' if s else '勾选集数，点击集名查看素材')
    msg=f'第 {names} 集' if s else '点击集名查看素材'
    if (getattr(m,'meta',None) or {}).get('_tabs'):
        msg='、'.join(tc.display(m,e) for e in m.stats if e in s) or '点击时间线查看素材'
        m.home_selected.setText(f'已选 {n} 条时间线 · {total} 个原片' if n else '选择时间线')
        m.home_selected.setToolTip(msg)
    if hd:msg+=f'    ·    {hd} 条高清可预检'
    elide(m.home_amount,msg,max(170,m.width()-m.automation.width()-385))
    m.home_check.setEnabled(bool(hd))
    m.home_preview.setEnabled(bool(s and 0 not in s))
    m.home_clear.setEnabled(bool(n))
    m.full_eps.setEnabled(any(e and all(x.b for x in r.items) for e,r in m.stats.items()))
    m.all_eps.setEnabled(any(m.stats))
    m.all_eps.setChecked(bool(s and not m.only_pending and s==selectable(m)))
    m.raw_eps.setEnabled(m.only_pending or any(r.ep and (not s or r.ep in s) and pending_row(r) for r in m.rows))
    m.raw_eps.setChecked(m.only_pending)
    m.home_check.setToolTip(f'核验 {hd} 条高清素材的剪映实际引用。确认路径后才会替换，不会再次提交超分。')
    m.automation.refresh()

def set_picks(m,eps,only_pending=False):
    m.group_updating=True
    choices=selectable(m)
    for e,row in m.stats.items():
        row.box.setChecked(e in eps and e in choices and (not only_pending or any(pending_row(r) for r in row.items)))
    m.only_pending=bool(only_pending and m.episode_picks)
    m.group_updating=False;home_count(m)

def select_raw(m):
    eps={r.ep for r in m.rows if r.ep and pending_row(r)}
    if m.only_pending:
        set_picks(m,set(m.episode_picks))
    else:set_picks(m,eps & m.episode_picks if m.episode_picks else eps,True)

def home(m):
    m.episode_picks=set();m.group_updating=False;m.only_pending=False
    page,h=box(bg='#fffefa')
    m.automation=SmartPanel(m);h.addWidget(m.automation)
    body,c=box('v',m=(28,19,28,15),gap=7);h.addWidget(body,1)
    line1,r=box(gap=8);c.addWidget(line1)
    project,v=box('v',gap=3)
    m.title_home=label('',WHITE,22,True);m.title_home.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
    m.title_home.setTextFormat(Qt.PlainText)
    v.addWidget(m.title_home)
    m.scope_home=label('',DIM,12);v.addWidget(m.scope_home)
    r.addWidget(project,1)
    r.addWidget(btn("全部素材","grid",lambda:m.open_episode(None),"soft"))
    m.timeline_filter=QComboBox();m.timeline_filter.setMinimumWidth(108);m.timeline_filter.hide()
    m.timeline_filter.currentIndexChanged.connect(lambda *_:filter_tabs(m));r.addWidget(m.timeline_filter)
    tools,r=box(gap=6);c.addWidget(tools)
    m.all_eps=QCheckBox('全选素材')
    m.all_eps.setCursor(Qt.PointingHandCursor)
    m.all_eps.clicked.connect(lambda value:set_picks(m,{e for e in m.stats if e} if value else set()))
    m.all_eps.setToolTip('选择所有已识别集数的素材，提交前仍需核对范围。')
    m.raw_eps=btn("只选待超分",None,lambda:select_raw(m),'quiet','仅保留选中集数的待超分原片。未勾选时覆盖全项目，再次点击解除过滤。')
    m.raw_eps.setCheckable(True)
    m.full_eps=btn("选已配齐",None,lambda:set_picks(m,{e for e,v in m.stats.items() if e and all(x.b for x in v.items)}),'quiet')
    m.home_clear=btn('清空选择',None,lambda:set_picks(m,set()),'quiet')
    r.addSpacing(13);r.addWidget(m.all_eps);r.addSpacing(6);r.addWidget(m.raw_eps);r.addWidget(m.full_eps)
    r.addStretch();r.addWidget(m.home_clear)
    c.addWidget(line())
    m.episodes=QListWidget();m.episodes.setObjectName("episodes");m.episodes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    m.episodes.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel);m.episodes.setSpacing(2)
    m.episodes.currentRowChanged.connect(m.choose_ep)
    m.episodes.itemActivated.connect(lambda it:m.open_episode(it.data(Qt.UserRole)))
    m.episodes.setAccessibleName('剧集列表，点击集名查看素材')
    c.addWidget(m.episodes,1);c.addWidget(line())
    foot,b=box(gap=8);foot.setFixedHeight(54);c.addWidget(foot)
    block,l=box('v',gap=3);b.addWidget(block,1)
    m.home_selected=label('',WHITE,15,True);m.home_amount=label('',DIM,12)
    l.addWidget(m.home_selected);l.addWidget(m.home_amount)
    m.home_preview=btn('准备成片','film',lambda:task_hub.select_previews(m,set(m.episode_picks)),'soft')
    m.home_check=btn('核验引用并替换','checklist',lambda:m.begin(picked_hd(m)),'soft')
    b.addWidget(m.home_preview);b.addWidget(m.home_check)
    return page

def populate(m,es,opts,views):
    m.epui.clear();m.stats.clear();m.episode_picks.clear()
    for e in opts:
        it=QListWidgetItem();it.setData(Qt.UserRole,-1 if e is None else e);m.episodes.addItem(it)
        if e is None:it.setHidden(True);continue
        ctx=views.get(e)
        rr=[r for r in m.rows if r.ep==e]
        it.setData(Qt.AccessibleTextRole,tc.display(m,e)+' '+(ctx.label if ctx else ''))
        row=Episode(m,e,rr,ctx);m.stats[e]=row
        it.setSizeHint(QSize(200,62));m.episodes.setItemWidget(it,row)
    m.only_pending=False
    m.automation.auto.setChecked(False)
    m.project_caption=project_title(m)
    m.scope_home.setText(f"{len([e for e in es if e])} 集    ·    {len(m.rows)} 条原素材")
    tabs=(getattr(m,'meta',None) or {}).get('_tabs',{})
    m.timeline_filter.blockSignals(True);m.timeline_filter.clear()
    m.timeline_filter.setVisible(bool(tabs))
    if tabs:
        m.scope_home.setText(f'{len(tabs)} 条时间线    ·    {len(visible_rows(m.rows))} 个不同原片')
        m.timeline_filter.addItem('全部时间线',0)
        for n in sorted({n for t in tabs.values() for n in t['episodes']}):m.timeline_filter.addItem(f'第 {n} 集',n)
    m.timeline_filter.blockSignals(False)
    m.episodes.blockSignals(False);m.update_state()
    QTimer.singleShot(0,lambda:resize_home(m))

def resize_home(m):
    m.automation.setFixedWidth(min(391,max(304,round(m.width()*.276))))
    elide(m.title_home,getattr(m,'project_caption',''),max(220,m.width()-m.automation.width()-207))
    h=min(79,max(47,(m.episodes.viewport().height()-6)//max(1,len(m.stats))-4))
    for i in range(1,m.episodes.count()):
        x=m.episodes.item(i)
        if x.sizeHint().height()!=h:x.setSizeHint(QSize(200,h))
    m.episodes.doItemsLayout()
    m.episodes.updateEditorGeometries()
class Reel(QStyledItemDelegate):
    def paint(self,p,opt,index):
        p.save();p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect=opt.rect.adjusted(2,1,-2,-1)
        selected=opt.state & QStyle.State_Selected
        hover=opt.state & QStyle.State_MouseOver
        p.setPen(Qt.NoPen)
        if selected or hover:
            p.setBrush(QColor('#DBEEEA' if selected else '#EDF5F2'));p.drawRoundedRect(rect,10,10)
        name,_,title=str(index.data() or '').partition('\n')
        im=index.data(Qt.DecorationRole)
        if im:im.paint(p,QRect(rect.x()+7,rect.y()+5,41,63))
        x=rect.x()+56
        text(p,QRect(x,rect.y()+12,rect.width()-59,24),name,13,ACCENT if selected else WHITE,True)
        text(p,QRect(x,rect.y()+36,rect.width()-59,24),title,12,ACCENT if selected else DIM)
        p.restore()
