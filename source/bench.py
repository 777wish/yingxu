"""Workbench-only presentation, project browser, selection and cost estimates."""
import re,os,math
from datetime import datetime
from functools import lru_cache
from skin import *
from PySide6.QtCore import Signal,QObject,QRunnable,QTimer
import project_index as pi, dreama_c as c
from verify_media import plain,stamp,MISSING,DONE,STOP
from draft_names import draft_name,suggested_name
from panels import Dialog

def short(name):
    stem=Path(name).stem if Path(name).suffix.lower() in ('.mov','.mp4','.m4v','.avi') else name
    match=re.search(r'(?:^|[-_ ·])第?\s*\d{1,4}\s*集(?:补镜|重拍|补拍)?[\s_·\-—]*(?=\d{1,4}\s*[-_])',stem)
    if match:stem=stem[match.end():]
    else:
        m=re.search(r'(?<!\d)\d{1,4}-\d{0,2}[A-Za-z](?=[\s补\-_\d])',stem)
        if m:stem=stem[m.start():]
    return stem.strip()

def title_parts(name):
    text=short(name)
    m=re.match(r'^(\d{1,4}[-_](?:\d{0,2}[A-Za-z]|\d+(?:-\d+)?)(?:补\d*)?)\s*(.*)$',text)
    if not m:return text,''
    ident,rest=m.groups()
    ver=re.search(r'(?:-v(\d+)|-(\d{1,2}))(?:\s*\((\d+)\))?$',rest,re.I)
    detail=rest.strip('-_ ')
    if ver:
        detail=rest[:ver.start()].strip('-_ ')
        n=ver[1] or ver[2]
        if ver[1] or '补镜' in name or '补' in ident:detail+='  ·  补镜 '+n
        elif '重拍' in name or int(n)>1:detail+='  ·  第'+n+'版'
        if ver[3]:detail+='  ('+ver[3]+')'
    return ident,detail.strip(' ·')

def actionable(r):
    return (r.state==MISSING and not r.obj.get('other_version') and not r.obj.get('blocked')) or bool(r.valid() and r.state not in (DONE,STOP))

def chosen_rows(main):
    return [r for r in main.rows if r.uid in main.chosen and actionable(r)]

def get_mode(main):
    code=getattr(main,'preset',None)
    return code if code in c.MODES else 'low'

def set_mode(main,code):
    if code not in c.MODES:return
    main.preset=code
    if hasattr(main,'settings') and not os.getenv("JY_UI_TEST"):main.settings.setValue('package4',code)
    if hasattr(main,'modepick'):main.tally()

def set_options(widget,main):
    spec=c.mode(get_mode(main))
    widget.package.setCurrentIndex(widget.package.findData(spec.task_type))
    widget.variant.setCurrentIndex(widget.variant.findData(spec.code))
    widget.changed.connect(lambda:set_mode(main,widget.code()))

def quote(rows,meta,mode):
    spec=c.mode(mode);sec=cost=unknown=blocked=0
    for r in rows:
        if r.state!=MISSING:continue
        v=meta.get(str(r.a))
        if v is None:unknown+=1;continue
        if not v:blocked+=1;continue
        duration,fps,size=v
        try:spec.validate(size,duration,fps)
        except c.Issue:blocked+=1;continue
        sec+=duration
        cost+=max(1,math.floor(duration+.5))*spec.rate
    return sec,cost,unknown,blocked

class Prices(QObject):
    ready=Signal(object)
class Probe(QRunnable):
    def __init__(self,signal,generation,p):
        super().__init__();self.signal=signal;self.generation=generation;self.p=p
    def run(self):
        import av
        v=False
        try:
            with av.open(str(self.p)) as f:
                s=f.streams.video[0]
                v=(float(s.duration*s.time_base if s.duration else f.duration/av.time_base),float(s.average_rate or s.base_rate or 0),self.p.stat().st_size)
        except Exception:pass
        try:self.signal.ready.emit((self.generation,str(self.p),v))
        except RuntimeError:pass

def fee_menu(m):
    rows=chosen_rows(m)
    menu=QMenu(m)
    for code,spec in c.MODES.items():
        _,cost,pending,bad=quote(rows,m.prices,code)
        label=spec.label+'     '+str(spec.rate)+' 积分/秒'
        if rows:label+=('     正在估算' if pending else f'     约 {cost} 积分')+(f'  ·  {bad} 条不适用' if bad else '')
        a=menu.addAction(label,lambda checked=False,k=code:set_mode(m,k));a.setCheckable(True)
        a.setChecked(code==get_mode(m));a.setToolTip(spec.limits)
    menu.exec(m.modepick.mapToGlobal(m.modepick.rect().topLeft()))

def progress(m,ep,rows):
    n=len(rows)
    run=m.queue.run if m.queue and getattr(m.queue,'project',None)==m.folder else None
    keys={r.name for r in rows}
    active=[x for x in run.items if x.ep==ep and x.name in keys] if run else []
    pending={id(x) for x in run.pending()} if run else set()
    jobs=[x for x in active if id(x) in pending]
    completed={x.name for x in active if x.status=='已回套'}
    recovered=sum(r.state==DONE or r.name in completed or m.label_state(r)=='已替换' for r in rows)
    conflict=len({r.name for r in rows if not actionable(r) and r.state!=DONE}|{x.name for x in active if x.status=='需核对'})
    saved={x.name for x in active if x.status in ('已保存','已回套','待回套','等待释放') and x.hd}
    available=sum(bool(r.b) or r.name in saved for r in rows)
    if jobs:
        first=next((x for x in jobs if x.status!='待提交'),jobs[0])
        label='已暂停' if run.paused else first.status
        return label+f'  {available}/{n}',BLUE,available/max(1,n)
    lost=sum(r.state=='缺原片' for r in rows)
    if lost:return f'已找到 {n-lost}/{n} 条',AMBER,available/max(1,n)
    if conflict:return f'{conflict} 条需核对',AMBER,available/max(1,n)
    remote=[r.obj.get('_remote') for r in rows if r.obj.get('_remote') and not r.b and r.name not in saved]
    if remote:
        if any(v in ('结果待找回','需核对','待确认','查询异常') for v in remote):return '任务待核对',AMBER,available/max(1,n)
        return f'已提交  {len(remote)} 条',BLUE,available/max(1,n)
    if n and recovered==n:return ('已完成回套' if completed or all(r.obj.get('_saved') for r in rows) else '已匹配高清'),SEA,1.
    if n and available==n and any(r.obj.get('_draft') for r in rows):return f'已超分 · 待替换 {n-recovered}',BLUE,recovered/n
    if n and available==n and (saved or any(r.obj.get('_saved') for r in rows)):return f'{n} 条已超分',SEA,1.
    if n and available==n:return '高清已备齐',SEA,1.
    if available:return f'高清 {available}/{n}',BLUE,available/n
    return f'{n} 条待超分',DIM,0.

def project_choices(m):
    from draft_paths import reconnect
    entries={}
    for folder in m.listed_projects():
        try:
            d=reconnect(pi.plain_json(folder/pi.HERE))
            if len(d['projects'])==1 and d.get('rows'):
                entries.setdefault(Path(d['projects'][0]),[]).append((folder,len(d['rows'])))
        except (OSError,ValueError,KeyError,TypeError):continue
    return entries

def new_archive(src):
    base=pi.BASIC/suggested_name(src);folder=base
    i=0
    while os.path.lexists(folder):
        i+=1;folder=base.with_name(base.name+'_整理'+(str(i) if i>1 else ''))
    return folder

class Projects(Dialog):
    def __init__(self,m):
        super().__init__(m,'剪映工程',720)
        self.resize(720,min(650,QApplication.primaryScreen().availableGeometry().height()-56))
        self.result_path=None
        self.l.addWidget(label("剪映工程",WHITE,21,True))
        self.filter=QLineEdit();self.filter.setPlaceholderText("搜索工程名或路径");self.filter.setClearButtonEnabled(True)
        self.filter.addAction(icon("search",DIM),QLineEdit.LeadingPosition)
        self.l.addWidget(self.filter)
        self.list=QListWidget();self.list.setIconSize(QSize(54,54));self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.l.addWidget(self.list,1)
        archive=project_choices(m)
        for src in pi.drafts():
            if (src/'.jy_preview_owner.json').exists() or src.name.startswith('.'):continue
            title=draft_name(src);n=len(pi.numbered_lines(src))
            cover=QPixmap(str(src/'draft_cover.jpg'))
            if not cover.isNull():
                from browser_ui import rounded
                img=QIcon(rounded(cover,54,54))
            else:img=icon('film',DIM,36)
            for folder,count in sorted(archive.get(src,[(None,0)]),key=lambda x:-x[1]):
                tag=f'{count} 条素材   ·   {folder.name}' if folder else '首次打开时整理素材'
                when=datetime.fromtimestamp(src.stat().st_mtime).strftime('%m/%d  %H:%M')
                it=QListWidgetItem(img,'  '+title+'\n  '+when+'    '+(f'{n} 集    ' if n else '')+tag)
                it.setSizeHint(QSize(550,68));it.setToolTip(str(src)+'\n'+str(folder or ''))
                it.setData(Qt.UserRole,(str(src),str(folder or "")));self.list.addItem(it)
        self.note=label("",DIM,12);self.note.setWordWrap(True);self.l.addWidget(self.note)
        self.footer('打开工程',btn("自定义整理…","folder",self.custom,"quiet"))
        self.list.currentRowChanged.connect(self.update_note)
        self.list.itemDoubleClicked.connect(lambda *_:self.accept())
        self.filter.textChanged.connect(self.find)
        self.find('')
    def find(self,q):
        visible=[]
        for i in range(self.list.count()):
            it=self.list.item(i)
            it.setHidden(q.strip().casefold() not in (it.text()+it.toolTip()).casefold())
            if not it.isHidden():visible.append(i)
        self.list.setCurrentRow(visible[0] if visible else -1);self.update_note()
    def update_note(self,*_):
        it=self.list.currentItem();self.ok.setEnabled(bool(it))
        if not it:self.note.setText('没有匹配的工程，可通过自定义整理选择其他目录。');return
        src,folder=it.data(Qt.UserRole)
        self.note.setText('已整理到  '+folder if folder else '读取工程并复制素材到  '+str(new_archive(Path(src)))+'。保留原工程和原文件。')
        self.ok.setText('打开工程' if folder else '整理并打开')
    def custom(self):self.result_path='custom';super().accept()
    def accept(self):
        it=self.list.currentItem()
        if it and not it.isHidden():self.result_path=it.data(Qt.UserRole);super().accept()

def projects(main):
    if main.busy:return
    dlg=Projects(main)
    if not dlg.exec():return
    if dlg.result_path=='custom':return main.organize()
    src,archive=dlg.result_path
    if archive:return main.load(Path(archive))
    src=Path(src);out=new_archive(src)
    main.find_media('正在按集整理素材',lambda q:pi.collect([src],out,searcher=q),lambda _:main.load(out))
