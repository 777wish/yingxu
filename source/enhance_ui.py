"""Desktop panels for the paid Dreama video enhancement C workflow."""
from skin import *
import bench
import preview_ui,workflows as flow,auto_replace
from panels import Dialog,choose
from PySide6.QtCore import QThread,Signal,QTimer
from project_index import group
from verify_media import MISSING
from datetime import datetime
import time
import dreama_c as c
from enhance_jobs import Jobs, message

class Worker(QThread):
    status=Signal(str)
    def __init__(self,w,work):
        super().__init__(w)
        self.work=work
        self.error=self.result=None
    def run(self):
        try:self.result=self.work(self.status.emit)
        except Exception as ex:self.error=ex
        finally:self.work=None

class Window(Dialog):
    busy=None
    def reject(self):
        if not self.busy:super().reject()
    def closeEvent(self,event):
        if self.busy:event.ignore()
        else:super().closeEvent(event)
    def run(self,note,work,ok,fail):
        if self.busy:return
        self.task=Worker(self,work)
        self.busy=True
        self.lock(True)
        self.status(note)
        self.task.status.connect(self.status)
        def finish():
            worker=self.task
            self.task=None
            self.busy=False
            self.lock(False)
            worker.deleteLater()
            if worker.error:fail(worker.error)
            else:ok(worker.result)
        self.task.finished.connect(finish)
        self.task.start()

class Gate(Window):
    def __init__(self,parent,renew=False):
        super().__init__(parent,"剧梦令牌验证",510)
        self.setFixedWidth(510)
        self.api=None
        self.account={}
        self.cache=None if renew else c.Ticket.load()
        self.state="input"
        self.automatic=bool(self.cache)
        self.action="更新验证" if renew else "进入视频超分"
        self.l.addWidget(label("剧梦视频增强",WHITE,18,True))
        self.sub("令牌在本机加密保存，每 7 天验证一次。验证不上传视频，也不扣费。")
        self.field_token=QLineEdit()
        self.field_token.setEchoMode(QLineEdit.Password)
        self.field_token.setMaxLength(4096)
        self.field_token.setPlaceholderText("粘贴剧梦 CLI 令牌")
        self.field_token.returnPressed.connect(self.accept)
        self.l.addWidget(self.field_token)
        self.panel,l=box("v",m=(14,12,14,12),gap=6)
        self.panel.setObjectName("feedback")
        line1,row=box(gap=8)
        self.head=label("",WHITE,15,True)
        self.elapsed=label("",DIM,12)
        row.addWidget(self.head)
        row.addStretch()
        row.addWidget(self.elapsed)
        l.addWidget(line1)
        self.info=label("",WHITE,13)
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.PlainText)
        self.info.setMinimumHeight(23)
        l.addWidget(self.info)
        self.loader=QProgressBar()
        self.loader.setRange(0,0)
        self.loader.setTextVisible(False)
        self.loader.setFixedHeight(4)
        self.loader.setStyleSheet("QProgressBar{border:0;background:#EAF0F0}QProgressBar::chunk{background:#1B8073}")
        self.loader.hide()
        l.addWidget(self.loader)
        self.panel.hide()
        self.l.addWidget(self.panel)
        footer,f=box(gap=9)
        self.back=btn("关闭",None,self.reject)
        self.ok=btn("验证令牌",None,self.accept,"primary")
        self.again=btn("换令牌",None,self.reset_input,"quiet")
        self.again.hide()
        f.addWidget(self.again)
        f.addStretch()
        f.addWidget(self.back)
        f.addWidget(self.ok)
        self.l.addWidget(footer)
        self.watch=QTimer(self)
        self.watch.setInterval(250)
        self.watch.timeout.connect(self.tick)
        self.since=0
        if self.cache:
            self.field_token.hide()
            QTimer.singleShot(0,self.accept)
    def tick(self):
        seconds=int(time.monotonic()-self.since)
        self.elapsed.setText(f"已等待 {seconds} 秒" if seconds else "连接中")
    def display(self,title,body,color):
        bg,edge={SEA:("#ecf7f2","#c4e4d7"),DANGER:("#fff4f2","#ebcac4"),
                 AMBER:("#fff8ed","#ecdac2")}[color]
        self.panel.setStyleSheet(f"QFrame#feedback{{background:{bg};border:1px solid {edge};border-radius:5px;}}")
        self.head.setStyleSheet(f"color:{color};font-size:15px;font-weight:600;")
        self.head.setText(title)
        self.info.setText(body)
        self.panel.show()
        self.adjustSize()
    def lock(self,v):
        self.ok.setEnabled(not v)
        self.back.setEnabled(not v)
        self.again.setEnabled(not v)
        self.field_token.setEnabled(not v)
        self.loader.setVisible(v)
        if v:
            self.since=time.monotonic()
            self.tick()
            self.watch.start()
            self.ok.setText("连接中…" if self.api else "验证中…")
        else:
            self.watch.stop()
            self.elapsed.clear()
    def status(self,text):
        if self.state=="web":
            self.display("令牌验证成功，等待网页登录",text,AMBER)
        elif self.api:
            self.display("令牌验证成功，正在连接视频增强",text,SEA)
        else:self.display("正在验证令牌",text,AMBER)
    def reset_input(self):
        if self.busy:return
        if self.api:self.api.close()
        self.api=None
        self.account={}
        self.cache=None
        self.automatic=False
        self.state="input"
        self.again.hide()
        self.panel.hide()
        self.field_token.show()
        self.field_token.clear()
        self.field_token.setFocus()
        self.ok.setText("验证令牌")
        self.adjustSize()
    def problem(self,err):
        self.cache=None
        self.automatic=False
        detail=message(err)
        if self.api and not isinstance(err,c.Verify):
            self.field_token.clear()
            self.field_token.hide()
            self.again.show()
            if isinstance(err,c.WebNeeded) or self.state=="web":
                self.state="web"
                self.ok.setText("登录剧梦官网")
                if isinstance(err,c.WebNeeded):
                    self.display("令牌验证成功，还需登录官网","视频增强需要网页授权。请登录同一剧梦账号，再点「已登录，连接」。",AMBER)
                else:self.display("令牌有效，网页登录未完成",detail,DANGER)
            else:
                self.state="connect"
                self.ok.setText("重试连接")
                self.display("令牌验证成功，增强服务连接失败",detail,DANGER)
            return
        if self.api:self.api.close()
        self.api=None
        self.state="input"
        self.again.hide()
        self.ok.setText("重新验证")
        self.field_token.show()
        title="令牌验证失败" if isinstance(err,c.Verify) else "暂时无法验证"
        if isinstance(err,FileNotFoundError):
            detail="本机缺少验证所需的文件，请检查工具安装目录。"
        if detail.startswith("令牌有效"):title="令牌有效，本机保存失败"
        self.display(title,detail,DANGER)
        self.field_token.setFocus()
        self.field_token.selectAll()
    def accept(self):
        if self.busy:return
        if self.state=="ready":
            try:self.api.ticket.guard()
            except c.Verify as e:return self.problem(e)
            super().accept()
            return
        if self.state=="web":
            self.run("请在剧梦窗口内登录，然后点击「已登录，连接」。",lambda _:self.api.login(),self.success,self.problem)
            return
        if self.state=="connect":
            self.run("正在重新检查视频增强的任务权限…",lambda _:self.api.connect(),self.success,self.problem)
            return
        cached=self.cache
        text=cached.token if cached else self.field_token.text().strip()
        if not text:
            self.display("还没有输入令牌","请先粘贴剧梦 CLI 令牌，再点「验证令牌」。",DANGER)
            self.field_token.setFocus()
            return
        def work(progress):
            ticket,info=c.verify(text,cached,progress)
            self.api=c.Service(ticket)
            self.account=info
            progress("正在检查队列和任务权限…")
            self.api.connect()
        self.run("正在向剧梦核对账号…",work,self.success,self.problem)
    def success(self,_):
        self.cache=None
        self.field_token.clear()
        self.field_token.hide()
        self.state="ready"
        if self.automatic:
            super().accept()
            return
        self.again.show()
        self.ok.setText(self.action)
        self.ok.setFocus()
        name=account_text(self.account)
        due=datetime.fromtimestamp(self.api.ticket.until).strftime("%Y-%m-%d %H:%M")
        self.display("令牌验证成功，视频增强已连接",f"{name}\n有效期至 {due}",SEA)

def table(titles,widths,stretch=1):
    t=QTableWidget(0,len(titles))
    t.setHorizontalHeaderLabels(titles)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(44)
    h=t.horizontalHeader()
    h.setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
    h.setFixedHeight(32)
    h.setSectionResizeMode(QHeaderView.Fixed)
    h.setSectionResizeMode(stretch,QHeaderView.Stretch)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setShowGrid(False)
    t.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    for i,w in enumerate(widths):
        if i!=stretch:t.setColumnWidth(i,w)
    return t

def stamp(epoch):return datetime.fromtimestamp(epoch).strftime("%m-%d %H:%M")
def account_text(account):
    return "  ·  ".join(str(x) for x in (account.get("userName") or account["userId"],account.get("teamName")) if x)
def balance(account):
    val=account.get("balance")
    return f"可用 {val} 积分" if val is not None else "余额以剧梦为准"

class ModeCombo(QComboBox):
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("QComboBox::down-arrow{image:none;} QComboBox:hover{border-color:#59606a;}")
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        icon("down","#55767a").paint(painter,self.width()-24,(self.height()-16)//2,16,16)
        painter.end()
    def wheelEvent(self,event):
        if self.view().isVisible():super().wheelEvent(event)
        else:event.ignore()

class Options(QWidget):
    """One validated choice shared by direct enhancement and the episode queue."""
    changed=Signal()
    def __init__(self,compact=False):
        super().__init__()
        lay=QVBoxLayout(self);lay.setContentsMargins(0,0,0,0);lay.setSpacing(6)
        row,h=box(gap=10);lay.addWidget(row)
        h.addWidget(label("套餐",DIM,12))
        self.package=ModeCombo()
        self.package.addItem("视频增强 C",c.TYPE)
        self.package.addItem("视频增强 A",c.TYPE_A)
        self.package.setMinimumWidth(140)
        self.package.setItemData(0,"适合真人剧素材，提升画面细节",Qt.ToolTipRole)
        self.package.setItemData(1,"按目标分辨率提升清晰度",Qt.ToolTipRole)
        h.addWidget(self.package)
        h.addSpacing(6)
        self.caption=label("",DIM,12)
        h.addWidget(self.caption)
        self.variant=ModeCombo();self.variant.setMinimumWidth(126);h.addWidget(self.variant)
        self.price=label("",SEA,13,True);h.addWidget(self.price)
        h.addStretch()
        self.limit=label("",DIM,12)
        (lay if compact else h).addWidget(self.limit)
        self.previous={}
        self.package.currentIndexChanged.connect(self.variants)
        self.variant.currentIndexChanged.connect(self.sync)
        self.variants()
    def code(self):return self.variant.currentData()
    def variants(self,*_):
        typ=self.package.currentData()
        self.caption.setText("分辨率" if typ==c.TYPE_A else "生成模式")
        self.variant.blockSignals(True)
        self.variant.clear()
        for key,spec in c.MODES.items():
            if spec.task_type==typ:self.variant.addItem(spec.title,key)
        self.variant.setCurrentIndex(max(0,self.variant.findData(self.previous.get(typ,""))))
        self.variant.blockSignals(False)
        self.sync()
    def sync(self,*_):
        spec=c.mode(self.code())
        self.previous[spec.task_type]=spec.code
        self.price.setText(f"{spec.rate} 积分 / 秒")
        self.limit.setText(spec.limits)
        self.changed.emit()

class Enhance(Window):
    def __init__(self,parent,api,account,db_root=c.ROOT,initial=None,history=False):
        super().__init__(parent,"视频超分   ·   剧梦",940)
        self.resize(940,min(660,QApplication.primaryScreen().availableGeometry().height()-70))
        self.setMinimumSize(825,520)
        self.main=parent
        self.api=api
        self.account=account
        self.book=Jobs(api,db_root)
        self.changed=False;self.transferred=False;self.approvals={}
        self.mode=0
        self.sources=[[],[]]
        self.extra=[[],[]]
        self.loaded=[False,False]
        self.out=None
        self.rows=[]
        self.l.setSpacing(10)
        bar,b=box(gap=10)
        b.addWidget(label("视频超分",WHITE,18,True))
        b.addSpacing(5)
        self.name=label("",DIM,12)
        elide(self.name,account_text(account),215)
        b.addWidget(self.name)
        b.addStretch()
        self.credit=label(balance(account),SEA,12)
        b.addWidget(self.credit)
        self.renew=btn("已验证 · 至 "+stamp(api.ticket.until),"check",self.change,"quiet","剧梦令牌验证成功，点击可重新验证")
        self.renew.setStyleSheet("QPushButton{color:#18776f;}")
        b.addWidget(self.renew)
        self.l.addWidget(bar)
        self.body,v=box("v",gap=10)
        self.l.addWidget(self.body,1)
        tabs,t=box(gap=4)
        self.tabs=[]
        for i,k in enumerate(("原素材","粗剪成片","任务记录")):
            a=btn(k,None,lambda j=i:self.switch(j),"quiet")
            a.setCheckable(True)
            a.setMinimumWidth(90)
            self.tabs.append(a)
            t.addWidget(a)
        t.addStretch()
        self.add=btn("选择视频","plus",self.files)
        self.refresh=btn("刷新并下载","refresh",lambda:self.sync(True))
        self.from_draft=btn("预览当前集","film",self.read_episode)
        self.pick=btn("全选素材",None,self.first,"quiet")
        self.clear=btn("清空选择",None,self.none,"quiet")
        for item in (self.pick,self.clear,self.from_draft,self.add,self.refresh):t.addWidget(item)
        v.addWidget(tabs)
        self.options=Options()
        self.picked_rows=bench.chosen_rows(parent) if getattr(parent,"chosen",None) else []
        self.scope_rows=[r for r in self.picked_rows if r.state==MISSING] if self.picked_rows else list(parent.visible)
        self.remembered=[None,None]
        bench.set_options(self.options,parent)
        self.options.changed.connect(self.mode_changed)
        v.addWidget(self.options)
        self.context=label("",DIM,12)
        v.addWidget(self.context)
        self.stack=QStackedWidget()
        self.list=table(["","文件名","分辨率","时长","文件大小","状态"],[40,0,116,92,96,165])
        self.list.itemChanged.connect(self.mark)
        self.list.currentCellChanged.connect(self.detail)
        self.history=table(["创建时间","文件名","来源","套餐 / 模式","预估积分","状态","保存位置"],[112,0,72,150,78,80,105])
        self.history.currentCellChanged.connect(self.detail)
        self.history.cellDoubleClicked.connect(self.open_output)
        self.stack.addWidget(self.list)
        self.stack.addWidget(self.history)
        v.addWidget(self.stack,1)
        w,t=box(gap=8)
        self.path=label("",DIM,12)
        self.path.setMinimumWidth(0)
        self.path.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        t.addWidget(self.path,1)
        self.browse=btn("更改目录","folder",self.change_out,"quiet")
        self.open=btn("打开目录","open",self.open_output,"quiet")
        t.addWidget(self.browse)
        t.addWidget(self.open)
        v.addWidget(w)
        self.replace_row,r=box(gap=12)
        self.replace_after=QCheckBox("超分完成后自动替换")
        self.replace_after.setToolTip("仅对本次勾选的 MP4 原片生效。下一步列出具体位置，确认后才提交。")
        r.addWidget(self.replace_after)
        self.replace_tip=label("",DIM,12)
        r.addWidget(self.replace_tip,1)
        self.replace_after.toggled.connect(self.replace_note)
        self.replace_note(False)
        v.addWidget(self.replace_row)
        self.l.addWidget(line())
        footer,f=box(gap=10)
        self.total=label("",WHITE,13)
        self.go=btn("确认前检查","checklist",self.prepare,"primary")
        f.addWidget(self.total)
        f.addStretch()
        self.exit=btn("关闭",None,self.reject)
        f.addWidget(self.exit)
        f.addWidget(self.go)
        self.note=label("",DIM,12)
        self.note.setMinimumHeight(18)
        self.note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.l.addWidget(self.note)
        self.l.addWidget(footer)
        self.timer=QTimer(self)
        self.timer.setInterval(25000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        pending=any(x["state"] not in ("已保存","需核对","已取消","失败") for x in self.book.rows())
        if initial:self.attach(initial)
        else:self.switch(2 if history or (pending and not self.picked_rows) else (0 if parent.rows else 1))
    def status(self,text):elide(self.note,text,max(460,self.width()-58))
    def replace_note(self,checked):
        self.replace_tip.setText("先核对路径，下载后校验并备份。手动添加的文件会原位替换。" if checked
                                 else "只保存超分结果，保留当前原片。")
    def lock(self,v):
        for w in (self.body,self.renew,self.exit):w.setEnabled(not v)
        self.go.setEnabled(not v and bool(self.checked()))
    def change(self):
        if self.busy:return
        self.timer.stop()
        d=Gate(self,True)
        if d.exec():
            self.api.close()
            self.api=d.api
            self.account=d.account
            self.book=Jobs(self.api)
            elide(self.name,account_text(d.account),215)
            self.credit.setText(balance(d.account))
            self.renew.setText("已验证 · 至 "+stamp(self.api.ticket.until))
            self.switch(self.mode)
        d.deleteLater()
        self.timer.start()
    def fail(self,e):
        self.status(message(e))
        if isinstance(e,c.Verify):self.timer.stop()
        warn(self,"操作未完成",message(e))
    def switch(self,i):
        if self.mode!=2 and self.loaded[self.mode]:self.remembered[self.mode]={v.src for v in self.checked()}
        self.mode=i
        self.replace_row.setVisible(i==0)
        if i!=0:self.replace_after.setChecked(False)
        for j,a in enumerate(self.tabs):a.setChecked(j==i)
        self.stack.setCurrentIndex(int(i==2))
        for w in (self.add,self.pick,self.clear,self.options,self.go):w.setVisible(i!=2)
        self.refresh.setVisible(i==2)
        self.from_draft.setVisible(i==1 and bool(self.main.folder))
        self.browse.setVisible(i==1)
        self.open.setVisible(i!=1)
        self.context.setToolTip("")
        if i==2:
            self.context.setText("当前账号的本机任务   ·   每 25 秒查询一次进行中的任务，双击记录打开保存目录")
            self.history_rows()
            self.status("关闭窗口不取消云端任务。重新进入后可刷新并下载，无需再次提交。")
            return
        self.add.setText("添加原片" if i==0 else "选择成片")
        title=self.main.heading.text() if self.main.rows else "本地文件"
        ctx=self.main.draft_views.get(self.main.ep) if i==0 and self.main.ep is not None else None
        if ctx:
            title+="   /   "+self.context.fontMetrics().elidedText(ctx.label,Qt.ElideMiddle,224)
        self.context.setToolTip(ctx.tip if ctx else "")
        self.context.setText((title+"   ·   跳过已有超分的素材，按集另存结果" if i==0 else
             title+"   ·   可预览本集草稿或选择成片，播放确认后再核对费用")+"   ·   自动分批")
        if i==0 and self.picked_rows:
            self.context.setText(f"主界面已选 {len(self.picked_rows)} 条   ·   本次仅列出 {len(self.scope_rows)} 条待超分素材   ·   按集另存")
        if not self.loaded[i]:self.inspect_files()
        else:self.render(self.remembered[i])
    def read_episode(self):
        self.reject()
        QTimer.singleShot(150,self.main.screen_draft)
    def attach(self,a):
        self.approvals[a.path]=a
        self.remembered[1]=None
        self.extra[1]=[a.path];self.loaded[1]=False
        if a.project:self.out=(self.main.folder or c.ROOT)/"成片超分"/a.project.name
        self.switch(1)
    def files(self):
        files,_=QFileDialog.getOpenFileNames(self,"选择原素材" if not self.mode else "选择已导出的粗剪成片",
                        str(Path.home()/"Desktop"),"视频 (*.mp4 *.mov *.avi)")
        if not files:return
        if self.mode==1:self.extra[1]=[];self.approvals={};self.out=None
        for f in files:
            p=Path(f)
            if p not in self.extra[self.mode]:self.extra[self.mode].append(p)
        self.inspect_files()
    def change_out(self):
        path=choose(self,"选择成片超分保存目录",self.out or Path.home()/"Desktop")
        if path:
            self.out=path
            self.inspect_files()
    def inspect_files(self):
        i=self.mode
        todo=[]
        if i==0:
            for x in list(self.scope_rows):
                dest=self.main.manual[1] if self.main.manual else group(self.main.folder,x.obj.get('_store_ep',x.ep),True)
                reason="" if x.state==MISSING else ("已有超分" if x.b else x.state)
                if x.obj.get('_pool'):continue
                if x.obj.get('_evidence') in ('backup','unavailable') and not x.obj.get('_proven'):reason='先在首页核验时间线引用'
                if x.obj.get("other_version"):reason="草稿用第"+x.obj["other_version"]+"版"
                if x.obj.get("blocked"):reason="素材有冲突，请先核对"
                todo.append((x.a,dest,reason))
        for p in self.extra[i]:
            if any(p==f for f,d,t in todo):continue
            dest=(self.out or p.parent/"成片超分") if i else p.parent/"超分素材"
            todo.append((p,dest,""))
        def work(report):
            data=[]
            for src,dest,why in todo:
                clip=None
                if not why:
                    try:clip=c.inspect(src,dest,"粗剪成片" if i else "原素材",None)
                    except Exception as e:why=message(e)
                data.append((src,dest,clip,why))
            return data
        def done(items):
            self.sources[i]=items
            self.loaded[i]=True
            initial=self.remembered[i]
            if i==0 and self.picked_rows and initial is None:initial={r.a for r in self.scope_rows}
            self.render(initial)
        if todo:self.run("读取视频信息…",work,done,self.fail)
        else:done([])
    def mode_changed(self):
        if self.mode==2 or not self.loaded[self.mode]:return
        selected={x.src for x in self.checked()}
        self.render(selected)
        removed=len(selected)-len(self.checked())
        if removed:self.status(f"有 {removed} 条已选素材不符合当前套餐条件，已取消勾选。请查看状态列。")
    def render(self,selected=None):
        data=self.sources[self.mode]
        t=self.list
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(data))
        tracked={Path(x["dest"]):x for x in self.book.rows() if x["state"] not in ("失败","已取消")}
        self.available={}
        indexed={x.a:x for x in self.scope_rows} if self.mode==0 else {}
        for idx,(src,out,clip,reason) in enumerate(data):
            if clip:
                try:clip=clip.for_mode(self.options.code())
                except c.Issue as e:reason=str(e)
            if clip and not reason and (clip.dest.exists() or clip.dest in tracked):
                previous=tracked.get(clip.dest)
                reason="已有超分" if clip.dest.exists() else "任务"+previous['state']+" · "+c.mode_label(previous['priority']).split(" · ")[-1]
            cb=QTableWidgetItem()
            if clip and not reason:
                self.available[idx]=clip
                cb.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable)
                chosen=src in selected if selected is not None else self.mode and (len(data)==1 or src in self.approvals)
                cb.setCheckState(Qt.Checked if chosen else Qt.Unchecked)
            else:cb.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
            t.setItem(idx,0,cb)
            meta=(f"{clip.width} × {clip.height}",f"{clip.duration:.2f} 秒",f"{clip.size/1048576:.1f} MB") if clip else ("—",)*3
            row=indexed.get(src)
            caption=("预览已确认" if src in self.approvals else "提交前预览") if self.mode else ("草稿内匹配" if row and row.obj.get("in_draft") else "可提交")
            for j,val in enumerate([bench.short(row.name if row else src.name),*meta,reason or caption],1):
                color=(DIM if reason else SEA if j==5 else WHITE)
                if reason and j==5 and reason!="已有超分":color=AMBER
                item=brush(val,color)
                item.setToolTip(str(src)+"\n保存到 "+str(out) if j==1 else val)
                t.setItem(idx,j,item)
        t.blockSignals(False)
        if data:t.setCurrentCell(next(iter(self.available),0),1)
        self.mark()
        self.detail()
        self.status(("支持 MP4、MOV、AVI   ·   确认前可设置云端排队上限并核对预估积分"
            if data else "点击右上角「"+self.add.text()+"」选择本地 MP4、MOV 或 AVI 视频。"))
    def checked(self):
        if self.mode==2:return []
        return [a for i,a in getattr(self,"available",{}).items() if self.list.item(i,0) and self.list.item(i,0).checkState()==Qt.Checked]
    def mark(self,it=None):
        items=self.checked()
        p=self.options.code()
        self.total.setText(f"已选 {len(items)} 条     {sum(x.duration for x in items):.2f} 秒     预估 {sum(x.cost(p) for x in items)} 积分")
        self.go.setText("播放并确认" if self.mode==1 and any(x.src not in self.approvals for x in items) else "确认前检查")
        self.go.setEnabled(bool(items) and not self.busy)
    def first(self):
        self.none()
        for i in list(self.available):self.list.item(i,0).setCheckState(Qt.Checked)
    def none(self):
        for i in self.available:self.list.item(i,0).setCheckState(Qt.Unchecked)
    def output(self):
        if self.mode==2:
            i=self.history.currentRow()
            if 0<=i<len(self.rows):return Path(self.rows[i]["saved"] or self.rows[i]["dest"]).parent
        else:
            i=self.list.currentRow()
            if 0<=i<len(self.sources[self.mode]):return self.sources[self.mode][i][1]
            if self.mode==1:return self.out
    def detail(self,*args):
        directory=self.output()
        extra=""
        if self.mode==2 and 0<=self.history.currentRow()<len(self.rows):
            row=self.rows[self.history.currentRow()]
            extra=row["note"]+"    " if row["note"] else ""
        text=extra+("保存到   "+str(directory) if directory else
              ("默认另存到视频旁的「成片超分」目录" if self.mode==1 else ""))
        elide(self.path,text,max(410,self.width()-205))
        self.open.setEnabled(bool(directory and directory.is_dir()))
    def open_output(self,*args):
        p=self.output()
        if p:showfile(p)
    def history_rows(self):
        tbl=self.history
        tbl.blockSignals(True)
        sel=tbl.currentRow()
        self.rows=self.book.rows()
        tbl.setRowCount(0)
        tbl.setRowCount(len(self.rows))
        for i,row in enumerate(self.rows):
            target=Path(row["saved"] or row["dest"])
            preset=c.mode_label(row["priority"])
            values=[stamp(row["started"]),Path(row["src"]).name,row["kind"],preset,row["cost"],row["state"],target.parent.name]
            for j,val in enumerate(values):
                color=WHITE if j!=5 else (SEA if val=="已保存" else DANGER if val in ("查询异常","失败") else AMBER)
                x=brush(val,color)
                x.setToolTip("\n".join([preset,row["name"],row["task"] or "待核对",row["src"],str(target),row["note"]]))
                tbl.setItem(i,j,x)
        tbl.blockSignals(False)
        if self.rows:tbl.setCurrentCell(max(0,min(sel,len(self.rows)-1)),1)
        self.detail()
        self.total.setText(f"本机共 {len(self.rows)} 条记录")
    def prepare(self,*,verified=None):
        import queue_ui
        clips=self.checked()
        if not clips:return
        p=self.options.code()
        replace=self.mode==0 and self.replace_after.isChecked()
        project=self.main.folder
        direct=set(self.extra[0])
        indexed={}
        if replace:
            for row in self.scope_rows:
                if self.main.manual:
                    direct.add(row.a)
                    continue
                view=self.main.draft_views.get(row.ep)
                draft=flow.source_folder(view,row.ep)
                indexed[row.a]=(row.ep,row.name,draft)
            if verified is None and project and indexed:
                selection={x.src for x in clips}
                rows=[r for r in self.scope_rows if r.a in selection and r.a in indexed]
                def resume(errors):
                    if not self.isVisible() or selection!={x.src for x in self.checked()}:return
                    self.prepare(verified=errors)
                return queue_ui.checked_scan(self.main,rows,self.main.draft_views,lambda v:v,resume)
        if self.mode==1:
            for clip in clips:
                if clip.src in self.approvals:continue
                record=preview_ui.screen(self,clip.src)
                if not record:return
                self.approvals[clip.src]=record
        def check(report):
            _,account=c.verify(self.api.ticket.token,self.api.ticket)
            items=[]
            for clip in clips:
                row=next((r for r in self.scope_rows if r.a==clip.src),None) if not self.mode else None
                item=flow.Item(row.ep if row else 0,clip.src.name,status="待超分",clip=clip,sha=c.digest(clip.src))
                if clip.kind=="粗剪成片":
                    item.approval=self.approvals[clip.src];item.evidence="预览已确认"
                items.append(item)
            if replace:auto_replace.bind(items,project,indexed,direct,report)
            if verified:
                for item in items:
                    if item.status=='需核对' and item.ep in verified:item.detail=verified[item.ep]
            flow.plan(items,self.book,p,report)
            return account,items
        def confirm(result):
            account,items=result
            self.credit.setText(balance(account))
            self.timer.stop()
            if queue_ui.review(self.main,items,self.book,p,account):
                self.transferred=True
                self.accept()
            else:self.timer.start()
        self.run("检查文件、队列与账户…",check,confirm,self.fail)
    def tick(self):
        if self.busy or not self.isVisible() or QApplication.activeModalWidget()!=self:return
        try:self.api.ticket.guard()
        except c.Verify:
            self.timer.stop()
            self.renew.setText("重新验证")
            self.status("已满 7 天，点击右上角重新验证后继续。云端任务不会重复提交。")
            return
        if any(r["state"] in ("排队中","增强中") for r in self.book.rows()):self.sync(False)
    def sync(self,manual):
        if self.busy:return
        def done(n):
            if n:self.changed=True
            if self.mode==2:self.history_rows()
            self.status(f"任务记录已更新，本次另存 {n} 条。需核对的结果会单独保存。")
        self.run("查询剧梦任务…",lambda r:self.book.refresh(r,manual),done,self.fail)

def open_enhance(main,approval=None,history=False):
    import queue_ui
    if queue_ui.active(main):return
    if hasattr(main,'motion'):main.motion.reset()
    gate=Gate(main)
    if not gate.exec():
        gate.deleteLater()
        return
    api,account=gate.api,gate.account
    gate.deleteLater()
    dlg=None
    try:
        dlg=Enhance(main,api,account,initial=approval,history=history)
        dlg.exec()
        dlg.timer.stop()
        if dlg.changed and (main.folder or main.manual):main.reload()
    finally:
        if dlg:
            if not dlg.transferred:dlg.api.close()
            dlg.deleteLater()
        else:api.close()
