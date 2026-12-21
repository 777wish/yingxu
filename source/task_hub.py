"""Local task overview and explicit save-and-quit recovery."""
import dreama_c as c
import threading,os
from datetime import datetime
from skin import *
from panels import Dialog
from PySide6.QtCore import QTimer
from draft_names import draft_name
import draft_render as dr,preview_ui as pv,preview_copy as pc,enhance_ui as ui
import queue_ui as q,resume_queue as recovery,bench
from enhance_jobs import Jobs,message

def busy(m):
    return m.busy or m.render_wait or m.preparing or (m.queue and not m.queue.done)

def startup(m):
    # Testing and preview workers must never connect to a paid queue.
    if os.environ.get('JY_UI_TEST'):return
    announce(m)
    if busy(m):return
    saved=[(path,data) for path,data in recovery.pending() if data.get('restart')]
    if not saved:return
    if len(saved)>1:
        return warn(m,'有多份保存进度','请进入任务中心逐批核对，未自动提交。')
    path,data=saved[0]
    book=None
    if data['owner']:
        if not (c.ROOT/'enhance-c.sqlite3').is_file():
            return warn(m,'缺少本地任务记录','无法核对原回执，已暂停恢复。请保留当前队列。')
        gate=ui.Gate(m)
        if not gate.exec():
            if gate.api:gate.api.close()
            return
        try:book=Jobs(gate.api)
        except Exception:
            gate.api.close()
            return warn(m,'暂时无法恢复','请在任务中心检查本地任务记录。未提交新任务。')
        if book.owner!=data['owner']:
            gate.api.close()
            return warn(m,'已暂停恢复','请用上次的剧梦账号和团队登录，再恢复队列。')
    def work():
        try:
            if recovery.read(path)!=data:raise ValueError('队列已变化，请返回任务中心核对。')
            return recovery.restart_run(data,book,print)
        except Exception:
            if book:book.api.close()
            raise
    def start(run):
        if run is None:
            if book:book.api.close()
            archive_record(path,data)
            m.activity.setText('上次队列已完成，无需再次提交。')
            m.tasks.setText('任务中心')
            return
        if busy(m) or recovery.read(path)!=data:
            if book:book.api.close()
            return warn(m,'队列已变化','请在任务中心核对，未执行自动提交。')
        q.launch(m,run,path,restored=data)
        m.update_state()
    m.job('正在恢复上次任务，核对文件和剧梦回执',work,start)

def announce(m):
    if busy(m):return
    try:data=list(recovery.pending())
    except OSError:return
    if data:
        m.tasks.setText(f'任务中心  ·  {len(data)}')
        m.activity.setText(f"有 {len(data)} 批任务可以核对或恢复。已提交的任务会优先查询原回执。")
        m.actionbtn.setText("查看任务");m.activitybar.show()

def select_previews(m,episodes=None):
    if busy(m):return warn(m,'还有任务在进行','请先在任务中心完成当前操作，再准备成片。')
    if not m.folder:return warn(m,'请选择剪映工程','先打开一个已整理的剪映工程。')
    m.refresh_draft_names()
    d=Dialog(m,'批量准备成片',630)
    d.l.addWidget(label("准备本地成片",WHITE,19,True))
    d.sub("按集依次准备。已有缓存直接复用，其余等待剪映退出后用临时副本导出。可继续在本工具选片。")
    lst=QListWidget();lst.setMinimumHeight(245);d.l.addWidget(lst,1)
    choices=[]
    scope={r.ep for r in m.rows if r.ep}
    if episodes is not None:scope.intersection_update(episodes)
    from timeline_catalog import display
    for ep in dict.fromkeys(r.ep for r in m.rows if r.ep in scope):
        opts=pv.preview_choices(m,ep,session_start=None)
        if not opts:
            missing=QListWidgetItem(display(m,ep)+"     ·     未找到可用时间线，请核对工程来源")
            missing.setFlags(Qt.NoItemFlags);lst.addItem(missing)
        for _,folder,key,title,active,_ in opts:
            it=QListWidgetItem(display(m,ep)+f"     ·     {draft_name(folder)}    /    {title}")
            it.setToolTip(str(folder));it.setFlags(it.flags()|Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if (ep in episodes if episodes is not None else ep==m.ep) and len(opts)==1 else Qt.Unchecked)
            lst.addItem(it);choices.append((it,ep,folder,key,title,len(opts)))
    if any(total>1 for *_,total in choices):
        d.sub("同一集有多个剪映工程，请为要预览的每集勾选一个来源。")
    d.sub("临时工程会短暂出现在剪映首页，结束后移除。成片保存在本机，不上传，不扣积分。")
    def mark():
        for it,*_,count in choices:
            if count==1:it.setCheckState(Qt.Checked)
    d.footer("开始准备",btn('全选单一来源集数',None,mark,'quiet'))
    def refresh(*_):
        eps=[ep for it,ep,*_ in choices if it.checkState()==Qt.Checked]
        valid=len(eps)==len(set(eps))
        d.ok.setEnabled(bool(eps) and valid)
        d.ok.setText(("选择工程来源" if choices else "暂无可用时间线") if not eps else f"准备 {len(eps)} 集" if valid else "每集请选择一个工程")
    lst.itemChanged.connect(refresh);refresh()
    d.resize(630,min(590,QApplication.primaryScreen().availableGeometry().height()-70))
    if not d.exec():return
    rows=[dict(ep=ep,folder=p,key=k,title=title,state="等待中",detail="") for it,ep,p,k,title,_ in choices if it.checkState()==Qt.Checked]
    if rows and not busy(m):begin(m,rows)

def prepare(rows,stop,progress):
    for i,row in enumerate(rows):
        if stop.is_set():break
        try:
            p=row['folder'];key=row['key']
            if pc.selected(p,key)['name']!=row['title']:raise ValueError('时间线名称已变化，请重新选择。')
            row['state']='准备中'
            def notify(note):
                row['detail']=note
                progress(f"成片 {i+1}/{len(rows)}    {row['title']}    "+note)
            notify("核对本地成片")
            path,ver=dr.render(p,notify,stop,lineid=key,copy_line=True)
            row.update(path=path,ver=ver,state="可播放",detail="已核对本地成片")
            notify("已准备好")
        except Exception as e:
            row.update(state="已停止" if stop.is_set() else "需核对",detail=str(e) if isinstance(e,ValueError) else message(e))
    for row in rows:
        if row['state']=='等待中':row.update(state="已停止")
    return rows

def begin(m,rows):
    m.motion.pause();m.preview_rows=rows;m.preview_home=m.folder
    stop=threading.Event();m.preview_cancel=stop
    task=m.preparing=ui.Worker(m,lambda report:prepare(rows,stop,report))
    m.activitybar.show();m.actionbtn.setText("查看任务")
    def progress(msg):
        elide(m.activity,msg,max(350,m.width()-245))
        if m.preview_home==m.folder:
            m.ready_eps.update(r['ep'] for r in rows if r['state']=='可播放');m.update_state()
    def finished():
        m.preparing=None
        count=sum(r['state']=='可播放' for r in rows)
        progress(f"本地成片已就绪 {count}/{len(rows)} 集    ·    点「预览成片」播放，或在任务中心查看详情")
        task.deleteLater()
        if m.exit_after_preview:QTimer.singleShot(0,m.close)
    task.status.connect(progress);task.finished.connect(finished)
    progress("正在准备本地成片");task.start()

def resume(m,path):
    if busy(m):return
    try:data=recovery.read(path)
    except Exception:return warn(m,'无法读取恢复记录','请从剧梦任务记录查询，避免重复提交。')
    if not data['rows'] or data['stopped']:return
    book=None;account={}
    if data['owner']:
        gate=ui.Gate(m)
        if not gate.exec():return
        book=Jobs(gate.api);account=gate.account
        if book.owner!=data['owner']:
            gate.api.close()
            return warn(m,"请切换账号","原任务属于其他账号或团队，未执行操作。")
    def work():
        try:return recovery.restore(data,book,print)
        except Exception:
            if book:book.api.close()
            raise
    def review(items):
        if not any(x.eligible() for x in items):
            if book:book.api.close()
            issues=[bench.short(x.name)+'    '+x.detail for x in items if x.status=='需核对']
            if not issues:
                data['rows']=[]
                archive_record(path,data)
            return warn(m,"核对结果",'\n'.join(issues[:6]) or '任务已经完成，不需要再次提交。')
        if q.review(m,items,book,data['preset'],account,path,cloud_limit=data.get('cloud_limit')):
            m.queue.project=Path(data['project']) if data.get('project') else None
        elif book:book.api.close()
    m.job('正在核对已提交记录与本地文件',work,review)

def archive_record(path,data):
    import json,uuid
    import dreama_c as c
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.part')
    with tmp.open('xb') as f:f.write(c.protect(json.dumps(dict(data,stopped=True)).encode()))
    os.replace(tmp,path)

def show(m):
    if m.busy:return
    d=Dialog(m,"任务中心",810)
    d.resize(810,min(615,QApplication.primaryScreen().availableGeometry().height()-65))
    head,h=box(gap=12);d.l.addWidget(head);h.addWidget(label("任务中心",WHITE,20,True));h.addStretch()
    available=not busy(m)
    def after(fn):
        d.accept();QTimer.singleShot(0,fn)
    batch=btn("准备多集成片","film",lambda:after(m.previews))
    history=btn("剧梦任务记录","cloud",lambda:after(lambda:ui.open_enhance(m,history=True)))
    for b in (batch,history):b.setEnabled(available);h.addWidget(b)
    text=label('',DIM,13);text.setWordWrap(True);d.l.addWidget(text)
    table=ui.table(['任务','素材 / 工程','进度','状态'],[110,0,105,126]);d.l.addWidget(table,1)
    detail=label('',DIM,12);detail.setWordWrap(True);detail.setMinimumHeight(40);d.l.addWidget(detail)
    bar,h=box(gap=10);d.l.addWidget(bar)
    secondary=btn("",None,None,'quiet');action=btn("",None,None,"primary")
    h.addWidget(secondary);h.addStretch();h.addWidget(btn("关闭",None,d.reject));h.addWidget(action)
    history_rows=list(recovery.pending()) if available else []
    rows=[]
    def focus(*_):
        i=table.currentRow()
        action.hide();secondary.hide()
        if not 0<=i<len(rows):detail.clear();return
        *_,note,call,extra=rows[i]
        detail.setText(note[:180]);detail.setToolTip(note)
        for b,pair in ((action,call),(secondary,extra)):
            if pair:b.setText(pair[0]);b.show()
    def handle(idx):
        i=table.currentRow()
        if 0<=i<len(rows) and rows[i][idx]:rows[i][idx][1]()
    action.clicked.connect(lambda:handle(-2));secondary.clicked.connect(lambda:handle(-1))
    def play(r):
        try:p,v=pc.lookup(r['folder'],r['key'],dr.CACHE)
        except (ValueError,OSError):p=None
        if not p:
            r.update(state="需核对",detail="成片或工程有变化，请重新准备。")
            m.ready_eps.discard(r['ep']);m.update_state()
            return warn(d,'需要更新',r['detail'])
        dlg=pv.Screening(d,p,clip_only=True);dlg.setWindowTitle(r['title']+' · 本地播放')
        dlg.exec();dlg.deleteLater()
    def draw():
        rows.clear()
        if m.render_wait:
            spin=m.render_wait
            rows.append(('成片预览',spin.display_name,'单集','准备中' if spin.task.isRunning() else '可播放',spin.tip.text(),('查看预览',lambda:after(m.screen_draft)),None))
        for i,r in enumerate(m.preview_rows):
            rows.append(('本地预览',draft_name(r['folder'])+'  /  '+r['title'],f"{i+1}/{len(m.preview_rows)}",r['state'],r['detail'],
                         ('播放本集',lambda x=r:play(x)) if r['state']=='可播放' else None,
                         ('停止准备',m.preview_cancel.set) if m.preparing else None))
        if m.queue:
            mgr=m.queue
            for i,x in enumerate(mgr.run.items):
                rows.append(('剧梦超分' if x.clip else '高清回套',bench.short(x.name),f"{i+1}/{len(mgr.run.items)}",x.status,x.detail or mgr.note,
                             ('查看队列',lambda:after(mgr.show)),('打开目录',lambda p=x.hd:showfile(p.parent)) if x.hd else None))
        for path,a in history_rows:
            name=Path(a['project']).name if a['project'] else '本地素材'
            rows.append(('待恢复',name+'   ·   '+datetime.fromtimestamp(a['started']).strftime('%m/%d %H:%M'),str(len(a['rows']))+' 条','等待核对',
                         '核查历史回执与文件变化。未提交的费用和替换目标需要再次确认。',('核对并恢复',lambda p=path:after(lambda:resume(m,p))),None))
        text.setText('关闭窗口不影响后台任务。双击查看详情。' if rows else '暂无本地任务。可准备多集成片，或查看剧梦历史记录。')
        i=table.currentRow();table.blockSignals(True)
        table.setRowCount(len(rows))
        for n,r in enumerate(rows):
            for j,s in enumerate(r[:4]):
                col=(SEA if s in ('可播放','已保存','已回套') else AMBER if s in ('需核对','等待核对','等待释放') else BLUE) if j==3 else (WHITE if j==1 else DIM)
                it=brush(s,col);it.setToolTip(r[4]);table.setItem(n,j,it)
        if rows:table.setCurrentCell(max(0,min(i,len(rows)-1)),1)
        table.blockSignals(False);focus()
        for b in (batch,history):b.setEnabled(not busy(m))
    table.currentCellChanged.connect(focus);table.cellDoubleClicked.connect(lambda *_:handle(-2))
    timer=QTimer(d);timer.timeout.connect(draw);timer.start(1000);draw();d.exec();timer.stop();d.deleteLater()
