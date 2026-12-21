from skin import *
from PySide6.QtCore import QThread,Signal,QTimer
import media_access
from project_index import drafts,ROOT,BASIC,HERE,epset
from draft_names import draft_name,suggested_name,watch_names
from collections import Counter
import sys,os,traceback

def choose(w,tip,base):
    r=QFileDialog.getExistingDirectory(w,tip,str(base))
    return Path(r).resolve() if r else None

class Field(QWidget):
    def __init__(self,hint,default="",width=0):
        super().__init__()
        ly=QHBoxLayout(self);ly.setContentsMargins(0,0,0,0);ly.setSpacing(6)
        self.text=QLineEdit(str(default));self.text.setPlaceholderText(hint)
        ly.addWidget(self.text)
        ly.addWidget(btn('',"open",self.open,tip="选择文件夹"))
    def open(self):
        p=choose(self,'选择目录',self.text.text() or ROOT)
        if p:self.text.setText(str(p))
    def value(self):
        s=self.text.text().strip().strip('"')
        return Path(s).resolve() if s else None

class Dialog(QDialog):
    def __init__(self,parent,title,w=560):
        super().__init__(parent)
        self.setWindowTitle(title);self.resize(w,120);dark(self)
        self.l=QVBoxLayout(self);self.l.setContentsMargins(22,20,22,18);self.l.setSpacing(12)
    def sub(self,text):
        l=label(text,'#586F76',13);l.setWordWrap(True);self.l.addWidget(l)
    def field(self,n,field):
        self.l.addWidget(label(n));self.l.addWidget(field);return field
    def footer(self,name,extra=None,cancel='取消'):
        w,l=box(gap=8)
        if extra:l.addWidget(extra)
        l.addStretch()
        if cancel:l.addWidget(btn(cancel,None,self.reject))
        self.ok=btn(name,None,self.accept,"primary");l.addWidget(self.ok)
        self.l.addWidget(w)
    def error(self,txt):warn(self,"请检查",txt)

class ImportDialog(Dialog):
    def __init__(self,parent):
        super().__init__(parent,'从剪映整理素材',680)
        w,l=box();l.addWidget(label('本机剪映草稿',WHITE,15,True));l.addStretch()
        l.addWidget(btn("浏览其他草稿","folder",self.more));self.l.addWidget(w)
        self.filter=QLineEdit();self.filter.setPlaceholderText("按剪映草稿名或文件夹名筛选，可勾选多个版本")
        self.l.addWidget(self.filter)
        self.lw=QListWidget();self.lw.setMinimumHeight(142);self.lw.setMaximumHeight(214)
        self.lw.setStyleSheet("QListWidget {border:1px solid #dce6e6;background:#fcfefe;}")
        self.l.addWidget(self.lw)
        for p in drafts():self.addpath(p)
        self.filter.textChanged.connect(self.find)
        self.eps=self.field("集数范围",QLineEdit());self.eps.setPlaceholderText("例 39-46 或 39,42,45　留空读取全部")
        self.extra=self.field("额外搜索位置",Field("可留空，优先读取工程副本和原路径，缺少时自动搜索本机磁盘"))
        self.dest=self.field("分集素材保存位置",Field("选择一个新的或空的文件夹"))
        self.auto_source=None;self.auto_text=''
        self.name_timer=watch_names(self,self.refresh_names)
        self.lw.itemChanged.connect(self.auto)
        self.sub("仅读取本地素材索引。每集分别收集原片与超分文件，不修改原工程。")
        self.footer('开始整理')
        self.resize(680,min(675,QApplication.primaryScreen().availableGeometry().height()-75))
    def addpath(self,p):
        it=QListWidgetItem();it.setData(Qt.UserRole,str(p));self.set_caption(it,p)
        it.setFlags(it.flags()|Qt.ItemIsUserCheckable);it.setCheckState(Qt.Unchecked)
        self.lw.addItem(it);return it
    def set_caption(self,it,p):
        name=draft_name(p)
        it.setText(name+'     ·     '+str(p if name!=p.name else p.parent))
        it.setToolTip(name+'\n'+str(p))
    def refresh_names(self):
        blocked=self.lw.blockSignals(True)
        try:
            for i in range(self.lw.count()):
                it=self.lw.item(i)
                self.set_caption(it,Path(it.data(Qt.UserRole)))
        finally:self.lw.blockSignals(blocked)
        self.find(self.filter.text())
        if self.auto_source and self.dest.text.text()==self.auto_text:self.suggest(self.auto_source)
    def find(self,s):
        for i in range(self.lw.count()):
            v=self.lw.item(i);v.setHidden(s.strip().casefold() not in v.toolTip().casefold())
    def more(self):
        p=choose(self,"选择剪映工程文件夹",ROOT)
        if not p:return
        self.filter.clear()
        item=next((self.lw.item(i) for i in range(self.lw.count()) if self.lw.item(i).data(Qt.UserRole)==str(p)),None)
        if item is None:item=self.addpath(p)
        item.setCheckState(Qt.Checked);self.lw.scrollToItem(item)
    def suggest(self,source):
        p=BASIC/suggested_name(source)
        if p.exists():p=p.with_name(p.name+"_整理")
        self.auto_source=source;self.auto_text=str(p)
        self.dest.text.setText(self.auto_text)
    def auto(self,it):
        p=Path(it.data(Qt.UserRole))
        if it.checkState()==Qt.Checked and not self.dest.text.text():self.suggest(p)
        elif it.checkState()!=Qt.Checked and self.auto_source==p:
            self.auto_source=None
            if self.dest.text.text()!=self.auto_text:return
            self.dest.text.clear()
            for i in range(self.lw.count()):
                other=self.lw.item(i)
                if other.checkState()==Qt.Checked:
                    self.suggest(Path(other.data(Qt.UserRole)));break
    def accept(self):
        self.paths=[Path(self.lw.item(i).data(Qt.UserRole)) for i in range(self.lw.count()) if self.lw.item(i).checkState()==Qt.Checked]
        if not self.paths:return self.error("请勾选至少一份草稿。")
        if not self.dest.value():return self.error("请选择分集素材保存目录。")
        try:epset(self.eps.text())
        except ValueError as e:return self.error(str(e))
        super().accept()

class Manual(Dialog):
    def __init__(self,parent):
        super().__init__(parent,"手动配对")
        self.sub("选择剪映正在读取的文件夹和对应的超分文件夹。只检查目录第一层，原片与超分片的版本号需一致。")
        self.orig=self.field("剪映工作目录",Field('选择实际引用的原片文件夹'))
        self.hd=self.field("超分目录",Field('选择超分后的视频文件夹'))
        self.end=self.field('附加后缀（可选）',QLineEdit())
        self.end.setPlaceholderText("自动识别“视频增强C”等标记")
        self.footer("载入素材")
    def accept(self):
        a,b=self.orig.value(),self.hd.value()
        if not a or not b or not a.is_dir() or not b.is_dir() or a==b:return self.error('请选择两个不同的有效目录。')
        super().accept()

class Source(Dialog):
    def __init__(self,parent,choices,count,local=(),unresolved=False):
        super().__init__(parent,"确认剪映工作位置",610)
        self.l.addWidget(label(f"预检选中的 {count} 条素材",WHITE,16,True))
        self.sub("选择这次要替换的视频位置。预检只核对文件，不改动视频。")
        self.modes=QButtonGroup(self)
        if local:
            b=QRadioButton("分集草稿内的副本");b.setMinimumHeight(27)
            self.modes.addButton(b,3);self.l.addWidget(b)
            self.local=QComboBox();self.local.setMinimumHeight(32)
            self.local.setStyleSheet('QComboBox,QComboBox QAbstractItemView{background:#F6F9F8;color:#294148;border:1px solid #414248;padding:4px;}')
            for p in local:
                self.local.addItem(draft_name(p),str(p/"Resources"/"local"))
                self.local.setItemData(self.local.count()-1,str(p),Qt.ToolTipRole)
            self.l.addWidget(self.local)
            self.location=label("",DIM,12)
            self.l.addWidget(self.location)
            def location():
                if self.local.currentIndex()<0:
                    self.location.clear()
                    return
                self.modes.button(3).setChecked(True)
                elide(self.location,self.local.currentData(),540)
            self.local.currentIndexChanged.connect(location);location()
            self.sub("只在选定草稿内按内容匹配，保留剪映生成的文件名。重复或不匹配的文件会跳过。")
        for n,s in enumerate(('使用工程清单里仍然有效的路径','原路径丢失时，使用搜索到的文件','指定一个实际工作目录')):
            if n==1 and not choices:continue
            b=QRadioButton(s);b.setMinimumHeight(27);self.modes.addButton(b,n);self.l.addWidget(b)
            if n==0 and unresolved:
                b.setText("工程清单未提供有效路径");b.setEnabled(False)
            if n==1:
                dirs=label("",DIM,12)
                elide(dirs,"  ·  ".join(sorted(choices)),540)
                self.l.addWidget(dirs)
        mode=0 if not unresolved else (3 if len(local)==1 else 2)
        if len(local)>1:
            self.local.setPlaceholderText("选择要核对的分集草稿")
            self.local.setCurrentIndex(-1)
        self.modes.button(mode).setChecked(True)
        self.target=Field('选择实际工作目录，也可选择包含本地素材的剪映草稿')
        self.target.text.textChanged.connect(lambda:self.modes.button(2).setChecked(True))
        self.l.addWidget(self.target)
        if choices:
            self.sub('只有剪映仍在直接引用搜索结果时，才选「使用搜索到的文件」。')
        self.footer('开始预检')
    def accept(self):
        mode=self.modes.checkedId()
        if mode==3 and not self.local.currentData():return self.error("请选择要核对的分集草稿。")
        self.fallback=mode==1
        self.work=Path(self.local.currentData()) if mode==3 else (self.target.value() if mode==2 else None)
        if mode in (2,3) and (not self.work or not self.work.is_dir()):return self.error("工作位置不可用，请重新选择。")
        super().accept()

class Review(Dialog):
    def __init__(self,parent,report,plans,access=None):
        super().__init__(parent,'替换预检',855)
        n=sum(map(len,plans.values()))
        self.l.addWidget(label(f"通过素材校验 {n} 条，保留 {len(report)-n} 条",WHITE,17,True))
        self.paths=media_access.targets(plans)
        self.access=access
        self.report=report
        for work in plans:
            if work.name.lower()=="local" and work.parent.name.lower()=="resources":
                self.sub("仅替换所选草稿内的副本　"+str(work))
        self.sub("只写入表中标为“可替换”的目标。先备份待替换的原片，再同名替换。请先保存并退出剪映，其他引用同一文件的草稿也会读取新内容。" if n else "本次未改动文件。原路径失效时，可返回上一步重新选择剪映正在使用的工作位置。")
        t=QTableWidget(len(report),3);t.setHorizontalHeaderLabels(["检查结果","素材名称","实际写入目录或保留原因"])
        t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.verticalHeader().hide();t.setShowGrid(False);t.setSortingEnabled(False)
        t.setMinimumHeight(200);t.setWordWrap(False);t.horizontalHeader().setStretchLastSection(True);t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        t.setColumnWidth(0,100);t.setColumnWidth(1,278);t.verticalHeader().setDefaultSectionSize(38)
        for i,(_,s,st,p,hd,notes) in enumerate(report):
            location=str(Path(p).parent)
            if st=='可替换' and Path(p).name!=s:location="草稿内副本  ·  "+Path(p).name
            for j,v in enumerate([st,s,location if st=='可替换' else notes]):
                x=brush(v,(SEA if st=='可替换' else AMBER) if j==0 else WHITE)
                x.setToolTip((p+'\n' if p else '')+s+'\n'+notes+('\n'+hd if hd else ''))
                t.setItem(i,j,x)
        self.l.addWidget(t);self.resize(855,490)
        self.table=t
        if n:
            bar,h=box(gap=10)
            self.notice=label("",DIM,13,True)
            self.notice.setWordWrap(True);self.notice.setTextFormat(Qt.PlainText)
            h.addWidget(self.notice,1)
            h.addWidget(btn("重新检查","refresh",lambda:self.refresh_access(identify=True)))
            self.l.addWidget(bar)
            self.confirm=QCheckBox("已核对写入位置，并已退出剪映")
            self.footer(f"备份并替换 {n} 条",self.confirm)
            self.ok.setEnabled(False);self.confirm.toggled.connect(self.ok.setEnabled)
            self.watch=QTimer(self);self.watch.setInterval(2000)
            self.watch.timeout.connect(self.refresh_access)
            self.finished.connect(lambda *_:self.watch.stop())
            self.refresh_access(initial=True)
        else:self.footer('返回',cancel=None)

    def refresh_access(self,initial=False,identify=False):
        if not initial or self.access is None:
            self.access=media_access.inspect_files(self.paths,identify=identify or initial,previous=self.access)
        problems=self.access.files
        for i,(_,name,st,p,hd,notes) in enumerate(self.report):
            if st!='可替换':continue
            item=self.table.item(i,0)
            reason=problems.get(Path(p))
            item.setText("占用中" if reason=="文件被占用" else ("待处理" if reason else st))
            item.setForeground(QColor(AMBER if reason else SEA))
            item.setToolTip((reason+"\n" if reason else "")+p+"\n"+name+"\n"+notes)
        self.confirm.setEnabled(not problems)
        if problems:
            self.confirm.setChecked(False)
            self.ok.setEnabled(False)
            self.notice.setStyleSheet(f"color:{AMBER}; font-weight:600;")
            self.notice.setText(self.access.text()+" 每 2 秒复检，解除后仍需手动确认。")
            self.notice.setToolTip(self.access.details())
            if not self.watch.isActive():self.watch.start()
        else:
            self.watch.stop()
            self.notice.setStyleSheet(f"color:{SEA}; font-weight:600;")
            self.notice.setText(f"{len(self.paths)} 条目标视频均可用，尚未写入。")
            self.notice.setToolTip("")
        return not problems

    def accept(self):
        if self.paths and (not self.refresh_access() or not self.confirm.isChecked()):return
        super().accept()

class Backups(Dialog):
    def __init__(self,parent,runs):
        super().__init__(parent,'备份与还原',690)
        self.runs=runs
        self.sub("每次原位替换按工作目录单独备份。还原前会核对当前内容，保留后续有改动的文件。")
        self.rows=QListWidget();self.rows.setMinimumHeight(175)
        self.l.addWidget(self.rows)
        for p,m in runs:
            stamp=p.name
            v=QListWidgetItem(f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}   {stamp[9:11]}:{stamp[11:13]}     {m['state']}    {len(m['files'])} 条    {m['folder']}")
            v.setToolTip(m["folder"]);self.rows.addItem(v)
        self.files=QPlainTextEdit();self.files.setReadOnly(True);self.files.setMinimumHeight(115)
        self.l.addWidget(self.files)
        self.footer('还原本批',btn("打开备份","folder",self.open))
        self.rows.currentRowChanged.connect(self.updatefiles)
        if runs:self.rows.setCurrentRow(0)
        else:
            self.files.setPlainText("暂无备份。执行第一次原位替换后可在这里还原。")
            self.ok.setEnabled(False)
        self.resize(690,475)
    def open(self):
        if self.runs:showfile(self.runs[self.rows.currentRow()][0])
        else:warn(self,'暂无备份','执行一次原位替换后将自动创建备份。')
    def updatefiles(self,i):
        self.selected=self.runs[i]
        d,m=self.selected;self.ok.setEnabled(m['state']!='已还原')
        self.files.setPlainText(m['folder']+"\n\n"+"\n".join(x["name"] for x in m["files"]))
    def accept(self):
        msg=QMessageBox(self);msg.setWindowTitle("还原素材");dark(msg)
        msg.setText("请先退出剪映。确认还原此批次仍匹配的素材？")
        confirm=msg.addButton("确认还原",QMessageBox.AcceptRole)
        msg.setDefaultButton(msg.addButton("取消",QMessageBox.RejectRole));msg.exec()
        if msg.clickedButton()==confirm:
            super().accept()
class Busy(Dialog):
    def __init__(self,parent,title):
        super().__init__(parent,title,500)
        self.l.addWidget(label(title,WHITE,16,True))
        self.note=label("正在读取本地文件…",DIM)
        self.note.setFixedWidth(450);self.l.addWidget(self.note)
        self.bar=QProgressBar();self.bar.setRange(0,0);self.l.addWidget(self.bar)
        self.setWindowFlag(Qt.WindowCloseButtonHint,False);self.setWindowModality(Qt.ApplicationModal)
    def reject(self):pass
    def closeEvent(self,e):e.ignore()

class Task(QThread):
    progress=Signal(str)
    def __init__(self,parent,fn):
        super().__init__(parent);self.fn=fn;self.err=None;self.result=None
    def run(self):
        class Output:
            def write(_,s):
                if len(s.strip())>4:self.progress.emit(s.strip())
            def flush(_):pass
        old=sys.stdout
        try:
            sys.stdout=Output()
            self.result=self.fn()
        except Exception as ex:self.err=str(ex) or repr(ex)
        finally:sys.stdout=old
