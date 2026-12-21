"""Split timeline workflow. All review controls operate on a candidate set, never the source draft."""
from skin import *
from panels import Dialog,Field
from enhance_ui import table
from pathlib import Path
from collections import Counter
from PySide6.QtCore import Qt,QTimer
import timeline_split as sp
from project_index import parts
import draft_render as dr
from draft_names import draft_name,watch_names

def spawn_checks(title):
    t=QTableWidgetItem(title);t.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable);return t

def mark(checked,editable=True):
    c=QTableWidgetItem();c.setFlags((Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable) if editable else Qt.ItemIsSelectable)
    c.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return c

def sources(main):
    data=getattr(main,'meta',None) or {}
    if getattr(main,'manual',None):data={}
    bound={Path(p) for p in data.get('projects',[])}
    ep=getattr(main,'ep',None)
    preferred={Path(p) for r in data.get('rows',[]) if ep and r.get('ep')==ep for p in r.get('source_projects',[])}
    candidates=[p for p in sp.drafts() if len(sp.active_lines(p))>=2]
    start=dr.editor_start()
    live={p for p in candidates if dr.editing(p,start)}
    candidates.sort(key=lambda p:(p not in preferred,p not in bound,p not in live))
    return candidates,bound,live

class Choose(Dialog):
    def __init__(self,main,projects,bound=None,live=None):
        super().__init__(main,"拆分时间线",790)
        self.main=main;self.entries=projects;self.resize(790,min(710,QApplication.primaryScreen().availableGeometry().height()-70))
        self.l.addWidget(label("拆分时间线",WHITE,20,True))
        self.sub("每条时间线另存为一个新草稿。只保留时间线用到的素材，集数只用于命名。")
        top,a=box(gap=10);self.src=QComboBox()
        self.bound=bound or set();self.live=live or set()
        self.name_timer=watch_names(self,self.refresh_names)
        for f in projects:
            self.src.addItem(self.caption(f),f)
            self.src.setItemData(self.src.count()-1,str(f),Qt.ToolTipRole)
        self.src.setPlaceholderText("当前项目没有可拆分的总工程，请手动选择")
        if self.bound and not self.bound.intersection(projects):self.src.setCurrentIndex(-1)
        a.addWidget(label('总工程',DIM));a.addWidget(self.src,1);a.addWidget(btn('浏览','folder',self.browse))
        self.l.addWidget(top)
        row,z=box(gap=12);self.alls=QCheckBox("选择有集数的时间线");self.alls.setChecked(True)
        self.alls.clicked.connect(self.toggle);z.addWidget(self.alls);z.addStretch()
        z.addWidget(label("名称后缀",DIM,12));self.suffix=QLineEdit();self.suffix.setPlaceholderText("可选，例如 -剪辑组");self.suffix.setMaximumWidth(175)
        z.addWidget(self.suffix);self.l.addWidget(row)
        self.list=table(['','时间线','新工程名称（双击修改）','对应集数（双击修改）'],[42,158,0,160],2)
        self.list.setEditTriggers(QAbstractItemView.DoubleClicked)
        self.l.addWidget(self.list,1)
        self.hint=label('',BLUE,12);self.l.addWidget(self.hint)
        self.target=self.field('输出位置',Field('选择本机文件夹'))
        options,b=box(gap=18)
        b.addWidget(label('导入素材',WHITE,13,True))
        self.copy_mode=QRadioButton('复制至草稿')
        self.keep_mode=QRadioButton('保留在原有位置')
        for radio in (self.keep_mode,self.copy_mode):
            radio.setStyleSheet('QRadioButton { spacing:7px; } QRadioButton::indicator {width:14px;height:14px;border:1px solid #98B6B5;border-radius:8px;background:white;} QRadioButton::indicator:checked {width:8px;height:8px;border:4px solid #18776F;border-radius:8px;background:white;}')
        self.copy_mode.setChecked(True)
        b.addWidget(self.copy_mode);b.addWidget(self.keep_mode);b.addStretch()
        self.l.addWidget(options)
        self.explain=label('',BLUE,12);self.explain.setWordWrap(True)
        self.l.addWidget(self.explain)
        self.copy_mode.toggled.connect(self.describe);self.describe()
        self.reg=QCheckBox("同时加入剪映首页（自动备份首页列表，需先退出剪映）")
        self.reg.setChecked(False)
        self.l.addWidget(self.reg)
        self.footer('核对拆分范围')
        self.src.currentIndexChanged.connect(self.load)
        self.suffix.textChanged.connect(self.names)
        self.list.itemChanged.connect(self.changed)
        self.load()
    def describe(self,*_):
        self.explain.setText('本集使用的原片将复制进新草稿，并自动准备首页封面和时长。请先保存并退出剪映。'
                             if self.copy_mode.isChecked() else
                             '新草稿继续引用原位置的文件，包括已替换的高清版。请保留原工程和素材，先退出剪映以准备封面。')
    def caption(self,p):
        return draft_name(p)+('   ·   当前项目' if p in self.bound else '')+('   ·   正在编辑' if p in self.live else '')
    def refresh_names(self):
        for i in range(self.src.count()):
            self.src.setItemText(i,self.caption(self.src.itemData(i)))
    def browse(self):
        path=QFileDialog.getExistingDirectory(self,'选择含多条时间线的剪映工程')
        if path:
            p=Path(path).resolve()
            if not sp.active_lines(p):return warn(self,'没有可用的时间线','没有找到可读取的剪映时间线清单。')
            pos=next((i for i in range(self.src.count()) if self.src.itemData(i)==p),-1)
            if pos<0:
                pos=self.src.count();self.src.addItem(self.caption(p),p)
                self.src.setItemData(pos,str(p),Qt.ToolTipRole)
            self.src.setCurrentIndex(pos)
    def load(self):
        self.lines=[];self.list.blockSignals(True);self.list.setRowCount(0)
        p=self.src.currentData()
        self.src.setToolTip(str(p) if p else "")
        if p:
            self.target.text.setText(str(p.parent))
            self.lines=sp.active_lines(p)
        self.list.setRowCount(len(self.lines))
        for i,x in enumerate(self.lines):
            e=sp.number(x['name'])
            self.list.setItem(i,0,mark(bool(e)))
            self.list.setItem(i,1,spawn_checks(x['name']))
            self.list.setItem(i,2,QTableWidgetItem())
            self.list.setItem(i,3,QTableWidgetItem(f'第 {e} 集' if e else '双击填写'))
        self.list.blockSignals(False);self.names()
    def count_at(self,i):
        raw=self.list.item(i,3).text().strip()
        return sp.number(raw)
    def changed(self,item):
        if item.column()==3:
            i=item.row();ep=self.count_at(i)
            self.list.blockSignals(True)
            self.list.item(i,0).setCheckState(Qt.Checked if ep else Qt.Unchecked)
            if ep:
                item.setText(f'第 {ep} 集')
                self.list.item(i,2).setText(f'{ep}集'+self.suffix.text())
            self.list.blockSignals(False)
        self.tally()
    def toggle(self,value):
        for i,x in enumerate(self.lines):
            self.list.item(i,0).setCheckState(Qt.Checked if value and self.count_at(i) else Qt.Unchecked)
    def names(self):
        self.list.blockSignals(True)
        for i,x in enumerate(self.lines):
            e=self.count_at(i)
            part=parts(x['name'])
            title=f'{e}集-{part[1]}' if part and e==part[0] else (str(e)+"集" if e else x['name'])
            self.list.item(i,2).setText(title+self.suffix.text())
        self.list.blockSignals(False);self.tally()
    def tally(self,*_):
        self.picks=[(x,self.list.item(i,2).text().strip()) for i,x in enumerate(self.lines) if self.list.item(i,0).checkState()==Qt.Checked]
        self.assigned={x['id']:self.count_at(i) for i,x in enumerate(self.lines)}
        self.hint.setText(f'共 {len(self.lines)} 条时间线，准备创建 {len(self.picks)} 个新工程。默认时间线可双击右列填写集数。' if self.lines else '请先选择含多条时间线的剪映工程。')
        self.ok.setEnabled(bool(self.picks))
    def accept(self):
        self.output=self.target.value()
        if not self.output or not self.output.is_dir() or str(self.output).startswith('\\\\'):return self.error('选择已存在的本机目录。')
        from split_native import same_job
        self.origin=self.src.currentData()
        self.mode='copy' if self.copy_mode.isChecked() else 'keep'
        titles=set()
        for x,name in self.picks:
            if not sp.valid_name(name) or name.casefold() in titles:return self.error('新工程名无效或重复。')
            if (self.output/name).exists() and not same_job(self.output/name,self.origin,x,self.mode):
                return self.error('「'+name+'」已存在，无法确认是本次同一来源的分集。请取消勾选或换个名字。')
            titles.add(name.casefold())
        if self.reg.isChecked() and dr.jy_running():return self.error('请保存并完全退出剪映，以便准备各集封面、时长和首页记录。')
        super().accept()

class Review(Dialog):
    def __init__(self,main,parts,output):
        super().__init__(main,'核对分集素材',940)
        self.parts=parts;self.i=-1
        self.resize(940,min(735,QApplication.primaryScreen().availableGeometry().height()-70))
        self.copy_mode=parts[0].mode=='copy'
        self.l.addWidget(label("核对拆分范围",WHITE,19,True))
        self.sub(("复制至草稿" if self.copy_mode else "保留在原有位置")+"    ·    "+draft_name(parts[0].src)+"    ·    "+str(parts[0].src))
        self.note=label('',AMBER,12);self.note.setWordWrap(True)
        self.l.addWidget(self.note)
        split,h=box(gap=10)
        self.left=QListWidget();self.left.setFixedWidth(165)
        for p in parts:self.left.addItem(p.title)
        h.addWidget(self.left)
        self.table=table(['','本集素材','归属依据'],[42,0,225])
        self.table.itemChanged.connect(self.changed)
        self.table.cellDoubleClicked.connect(self.play)
        h.addWidget(self.table,1);self.l.addWidget(split,1)
        bar,b=box(gap=10);self.stats=label('',BLUE,12);b.addWidget(self.stats);b.addStretch()
        self.unknown=QCheckBox("显示未分集素材")
        self.unknown.toggled.connect(lambda *_:self.select(self.i))
        b.addWidget(self.unknown);self.l.addWidget(bar)
        self.l.addWidget(line())
        self.sub('输出到   '+str(output))
        self.needs=any(p.native for p in parts)
        self.previous={p.title for p in parts if p.native and (output/p.title).exists()}
        self.reviewed=QCheckBox("允许剪映在独立桌面逐集打开临时副本，生成封面和时长后自动清理")
        if self.needs:
            self.sub('剪映逐集核对实际引用，按替换记录还原原片。每集独立保存，未通过的单独列出。'
                     if self.copy_mode else '仅保存时间线和引用。新草稿依赖原文件位置，不会复制原片，请保留原工程和外部素材。')
            self.l.addWidget(self.reviewed)
        if self.previous:self.sub('发现 '+str(len(self.previous))+' 个已保存分集，核对通过后跳过。同名工程不会被覆盖。')
        self.footer(('核对并续拆' if self.previous else '复制原片并创建' if self.copy_mode else '保留引用并创建')+f' {len(parts)} 个工程')
        self.reviewed.clicked.connect(self.tally)
        self.left.currentRowChanged.connect(self.select);self.left.setCurrentRow(0)
    def select(self,i):
        if i<0:return
        self.i=i;p=self.parts[i]
        self.note.setText('   ·   '.join([p.line['name'],p.note]+p.problems[:2]))
        optional=[f for f in p.files.values() if '归属待' in f.reason and not f.chosen]
        self.unknown.setText(f'显示未分集素材（{len(optional)}）')
        self.unknown.setVisible(bool(optional) or self.unknown.isChecked())
        self.groups=p.groups()
        self.files=[g[0] for g in self.groups]
        self.table.blockSignals(True);self.table.setRowCount(0);self.table.setRowCount(len(self.files))
        if p.native:
            self.table.setRowCount(1)
            self.table.setItem(0,1,spawn_checks('仅收录「'+p.line['name']+'」时间线实际使用的素材'))
            self.table.setItem(0,2,spawn_checks('由剪映核对并生成封面'))
        for j,a in enumerate(self.files):
            self.table.setItem(j,0,mark(a.chosen,not a.fixed))
            copies=self.groups[j]
            tip=('将复制的原片\n'+str(a.content)+'\n\n当前工程文件\n'+'\n'.join(str(c.path) for c in copies)) if a.original else str(a.path)
            txt=spawn_checks(a.title);txt.setToolTip(tip);self.table.setItem(j,1,txt)
            q=spawn_checks(a.reason+(f' · {len(copies)} 份引用' if len(copies)>1 else ''))
            q.setToolTip(a.reason+'\n'+tip);self.table.setItem(j,2,q)
        self.table.blockSignals(False);self.tally()
    def changed(self,item):
        if item.column()==0 and self.i>=0 and item.row()>=0:
            for a in self.groups[item.row()]:
                if not a.fixed:a.chosen=item.checkState()==Qt.Checked
            self.reviewed.setChecked(False);self.tally()
    def tally(self):
        for j,p in enumerate(self.parts):
            count=len({p.approved[f.path][2] for f in p.choices()})
            state=(f'{count} 条' if count else '待勾选' if p.files else '未匹配' if p.doc is None else '无素材')
            if p.native:state='剪映核对' if self.copy_mode else '保留引用'
            if p.title in self.previous:state='核对上次结果'
            if p.problems:state='需核对'
            item=self.left.item(j)
            item.setText(p.title+'  ·  '+state)
            item.setToolTip(p.title+'\n'+'\n'.join(p.problems or [p.note]))
        files=self.parts[self.i].choices()
        approved=self.parts[self.i].approved
        n=len({approved[f.path][2] for f in files}) if approved else len(files)
        extra=f'   ·   已合并 {len(files)-n} 个重复引用' if n!=len(files) else ''
        known=len({approved[f.path][2] for f in files if f.original})
        if known:extra+=f'   ·   已找回 {known} 条原片'
        self.stats.setText('不预填素材库，不按集数推测素材。' if self.parts[self.i].native else
                           f'本集 {n} 条素材    ·    音频 {sum(f.path.suffix.lower() in sp.AUDIO for f in self.files)} 条'+extra)
        self.ok.setEnabled(all(p.ready() and not p.problems for p in self.parts) and (not self.needs or self.reviewed.isChecked()))
    def play(self,i,col):
        if col and 0<=i<len(self.files):showfile(self.files[i].content)

def attach(main):
    location=QFileDialog.getExistingDirectory(main,"选择拆分后的工程文件夹或它们的父目录")
    if not location:return
    folder=Path(location).resolve()
    candidates=[folder] if sp.active_lines(folder) else [p for p in folder.iterdir() if sp.entry(p)]
    d=Dialog(main,"加入剪映首页",515);d.sub("只追加选中的单时间线草稿，先备份原列表。请完全退出剪映。")
    box=QListWidget();d.l.addWidget(box)
    for path in candidates:
        if len(sp.active_lines(path))!=1:continue
        from split_native import read_meta
        if not read_meta(path).get('draft_id'):continue
        it=QListWidgetItem(draft_name(path));it.setToolTip(str(path));it.setData(Qt.UserRole,path);it.setCheckState(Qt.Unchecked);box.addItem(it)
    d.footer("备份并追加")
    if d.exec():
        paths=[box.item(i).data(Qt.UserRole) for i in range(box.count()) if box.item(i).checkState()==Qt.Checked]
        if paths:main.job('核对并登记分集工程',lambda:sp.register(paths),lambda n:warn(main,'已完成',f'新增 {n} 个工程，已登记的工程不重复加入。'))

def start(main):
    import queue_ui
    if queue_ui.active(main):return
    d=Choose(main,*sources(main))
    if not d.exec():return
    src=d.origin;out=d.output;lines=d.picks;reg=d.reg.isChecked()
    folder=main.folder
    others=main.listed_projects()
    assigned=d.assigned;mode=d.mode
    def analyze():
        index=sp.plain_json(sp.ROOT_META)
        sources=sp.original_index(src,folder,others=others) if mode=='copy' else sp.Originals(src)
        plans=[sp.analyze(src,x,title,archive=sources,index=index,assigned=assigned.get(x['id']) or None,mode=mode) for x,title in lines]
        if any(p.native for p in plans) and dr.jy_running():
            raise ValueError('剪映还在运行。请保存并完全退出剪映，再拆分并生成各集封面。')
        return plans
    def review(parts):
        pop=Review(main,parts,out)
        if not pop.exec():return
        def deliver():
            batch=sp.split_batch(parts,out)
            note=''
            if batch.ready and reg:
                try:note=f"剪映首页新增 {sp.register([out/name for name in batch.ready])} 个工程。"
                except Exception as exc:note='已保存分集，首页登记未确认。'+str(exc)
            elif batch.ready:note='退出剪映后可从「···」选择「加入剪映首页」。'
            return batch,note
        def result(value):
            batch,note=value
            n=len(batch.ready);old=len(batch.resumed)
            text=f"共 {len(parts)} 集，新增 {n-old} 集，已核对并跳过 {old} 集，未完成 {len(batch.failed)} 集。"
            if n:
                used=sum(batch.ready[p.title].get('used',len(p.groups())) for p in parts if p.title in batch.ready)
                text+='\n'+(f'已核对 {used} 条素材，复制至草稿。' if mode=='copy' else '保留原有引用。')+note+'\n'+str(out)
            if batch.failed:
                text+='\n\n'+'\n'.join(f'{title}  ·  {reason}' for title,reason in list(batch.failed.items())[:5])
                if len(batch.failed)>5:text+='\n其余未完成集数：'+'、'.join(list(batch.failed)[5:])
                text+='\n\n可选原范围、名称和输出位置续拆，已核对通过的分集不会重建。'
            warn(main,'分集已保存' if not batch.failed else '部分分集待处理' if n else '拆分未完成',text)
        main.job("复制时间线并校验本集素材" if mode=='copy' else '保存分集草稿',deliver,result)
    main.job('核对工程、替换记录和原片归档' if mode=='copy' else '核对所选时间线',analyze,review)
