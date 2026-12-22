"""Use the desktop ledger and encrypted checkpoints. Never recreate a missing receipt."""
from collections import Counter
from contextlib import closing,contextmanager
from pathlib import Path
import sqlite3,time,uuid,re
import dreama_c as c,enhance_jobs as ej,workflows as flow,resume_queue as rq
from verify_media import plain,digest,stamp
from agent_protocol import check,approve,plan_id,Problem,readable_error
import agent_local as local

def records():
    db=c.ROOT/'enhance-c.sqlite3'
    if not db.exists():return []
    check(plain(db),'BAD_LEDGER','本地回执文件不是普通文件。')
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=3)) as conn:
            conn.row_factory=sqlite3.Row
            return [dict(r) for r in conn.execute('SELECT * FROM jobs ORDER BY started DESC')]
    except sqlite3.Error:
        raise Problem('LEDGER_BUSY','无法确认历史任务，已禁止提交。','稍后查询 queue。',retry=True)

def batches():
    return [dict(id=p.stem,project=d.get('project',''),mode=d['preset'],count=len(d['rows']),
                 states=dict(Counter(r['state'] for r in d['rows'])),restart=d.get('restart',False))
            for p,d in rq.pending()]

def queue(a):
    rows=records()
    if a.id:rows=[r for r in rows if r['req']==a.id]
    keys=('req','task','src','dest','saved','state','started','priority','cost')
    return dict(batches=batches(),tasks=[{k:r.get(k) for k in keys} for r in rows[:a.limit]],
                total=len(rows),states=dict(Counter(r['state'] for r in rows)))

class Ledger:
    def __init__(self,ticket):
        self.owner=ej.identity(ticket) if ticket else ''
        self.all=records()
    def rows(self):
        return [r for r in self.all if r['owner']==self.owner]

@contextmanager
def session(ticket,needed,notify):
    if not needed:
        yield None;return
    check(ticket,'AUTH_REQUIRED','未找到本周有效的剧梦验证。','在映序验证令牌后重新预检。不要把令牌放入命令。')
    validated,_=c.verify(ticket.token,cached=ticket,progress=notify)
    service=c.Service(validated)
    try:
        service.connect()
        yield ej.Jobs(service)
    finally:service.close()

def refresh(a,notify):
    found=[r for r in records() if r['req']==a.id]
    check(len(found)==1,'NOT_FOUND','没有对应回执。','使用 queue 返回的 req。')
    row=found[0]
    state=row['state']
    result=dict(req=a.id,state=state,task=row['task'],destination=row['saved'] or row['dest'],new_submissions=0)
    if not a.apply:return result
    check(state not in ('失败','已取消','需核对'),'RECEIPT_UNCERTAIN','该回执需要人工核对，未重提。',
          '检查原任务结果和本地文件。',result=result)
    if state=='已保存' and plain(Path(result['destination'])):return result
    ticket=c.Ticket.load()
    check(ticket and ej.identity(ticket)==row['owner'],'AUTH_REQUIRED','请重新验证原任务所属的剧梦账号和团队。')
    with session(ticket,True,notify) as book:
        for attempt in range(3):
            try:
                book.refresh_one(row,notify);break
            except c.Network:
                if attempt==2:raise
                time.sleep(2**attempt)
        now=next(r for r in book.rows() if r['req']==a.id)
        result.update(state=now['state'],destination=now['saved'] or now['dest'],task=now['task'])
        if now['state'] in ('待确认','需核对','查询异常','失败','已取消'):
            raise Problem('RECEIPT_UNCERTAIN','未确认唯一结果，禁止再次提交。','稍后按相同 req 复查。',result=result)
        return result

def item_info(x,mode):
    clip=x.clip or x.paired_clip
    targets=list(x.replacement.paths) if x.replacement else [x.target] if x.target else []
    return dict(name=x.name,group=x.ep,kind=clip.kind if clip else None,source=clip.src if clip else None,sha=x.sha,
                destination=clip.dest if clip else x.hd,output_sha=x.hdsha,
                targets=targets,evidence=x.evidence,status=x.status,reason=x.detail,
                prior=x.existing.get('req') if x.existing else None,points=x.price(mode))

def guard_history(items,ledger):
    for x in items:
        if not x.eligible() or not x.clip:continue
        prior=next((r for r in ledger.all if r['sha']==x.sha),None)
        if prior and (prior['owner']!=ledger.owner or prior['state'] in ('失败','已取消','需核对','待确认')):
            x.status='需核对'
            x.detail='已有历史任务，禁止自动重付。先按原请求号核对。'

def inventory(a,notify):
    if getattr(a,'file',None):
        check(not a.auto_replace and a.output,'BAD_SCOPE','单文件需指定独立输出目录，不支持直接覆盖输入文件。')
        src=Path(a.file).absolute()
        out=local.directory(a.output,new=True)
        check(src.resolve()==src and len(src.drive)==2,'BAD_PATH','请选择本地视频文件。')
        kind='粗剪成片' if a.screened else '原素材'
        clip=c.inspect(src,out,kind,a.mode)
        x=flow.Item(0,src.name,status='待超分',clip=clip,sha=digest(src))
        if a.screened:
            from preview_ui import Approval
            x.approval=Approval(src,stamp(src),x.sha,None,'')
        return None,[x]
    check(not getattr(a,'screened',False) and not getattr(a,'output',None),'BAD_SCOPE','--screened 和 --output 仅用于 --file。')
    check(a.episodes,'BAD_SCOPE','按项目操作必须指定 --episodes。')
    p=local.resolve(a.project)
    meta,views,rows,eps=local.view(p,a.episodes)
    check(rows and eps,'NO_MEDIA','这些集数没有可读素材。','使用 inspect 和 repair 核对索引。')
    items=flow.inventory(p,views,rows,set(eps),notify,a.mode,save_only=not a.auto_replace)
    if a.cmd=='replace':
        items=[x for x in items if not x.clip and x.status!='待超分']
    return p,items

def drive(run,path,project,wait,notify):
    def persist():
        rq.checkpoint(run,path,project,restart=False)
        check(rq.read(path).get('remaining')==max(0,run.cap-run.reserved),'SAVE_FAILED','队列写入未验证，暂停后续提交。')
    def summary():
        history={}
        if run.book:
            for r in run.book.rows():
                if r['state'] not in ('失败','已取消'):history.setdefault(r['sha'],r)
        rows=[]
        for x in run.items:
            item=item_info(x,run.priority)
            if x.clip and x.sha in history:
                item.update(req=history[x.sha]['req'],task=history[x.sha]['task'])
            rows.append(item)
        return dict(batch=path.stem,reserved=run.reserved,waiting=len(run.pending()),reason=run.wait_reason,
                    counts=dict(Counter(x.status for x in run.items)),
                    items=rows)
    deadline=time.monotonic()+wait
    try:
        persist()
        while run.pending():
            run.pump(notify)
            persist()
            if not run.pending():break
            if run.can_feed() and not run.wait_reason:continue
            left=deadline-time.monotonic()
            if left<=0:break
            if getattr(run,'quick_poll',False):continue
            time.sleep(min(20,left))
    except (Exception,KeyboardInterrupt) as exc:
        info=readable_error(exc)
        raise Problem('CHECKPOINT_HOLD','操作中断，先检查当前队列及原回执。','查询 queue 和 resume，不要重新提交。',batch=path.stem,cause=info) from exc
    try:result=summary()
    except Exception as exc:
        raise Problem('CHECKPOINT_HOLD','任务已保存，暂时无法读取回执。','按批次查询 queue 和 resume。',batch=path.stem,cause=readable_error(exc)) from exc
    if result['counts'].get('需核对'):
        raise Problem('TASK_REVIEW','存在需核对的任务。','优先根据原回执恢复，未确认的任务不重新提交。',result=result)
    if result['waiting']:result.update(next_action='resume',poll_after_seconds=20)
    return result

def execute(a,notify):
    project,items=inventory(a,notify)
    ticket=c.Ticket.load()
    ledger=Ledger(ticket) if a.cmd=='enhance' else None
    if ledger:guard_history(items,ledger)
    cost=flow.plan(items,ledger,a.mode,notify)
    selected=[x for x in items if x.eligible() and (x.status!='可回套' or a.auto_replace)]
    if a.cmd=='replace':
        check(all(x.status=='可回套' and not x.clip for x in selected),'BAD_SCOPE','本地回套不能创建云任务。')
    needs_service=any(x.clip for x in selected)
    plan=dict(project=project,mode=a.mode,auto_replace=a.auto_replace,cloud_limit=a.cloud_limit,points=cost,
              auth_ready=bool(ticket) if needs_service else None,eligible=len(selected),
              items=[item_info(x,a.mode) for x in items])
    unverified=[x for x in items if x.status in ('需核对','待整理')]
    partial=getattr(a,'verified_only',False)
    if partial:
        check(project and a.auto_replace and all(x.target and x.replacement and x.timeline_scope for x in selected),
              'BAD_SCOPE','仅支持按时间线核验并自动替换，未提交。')
        plan['verified_only']=True
        plan['skipped']=[item_info(x,a.mode) for x in unverified]
    plan['plan_id']=approve(a,[plan,ledger.owner if needs_service else ''])
    if not a.apply:return plan
    check(selected,'NO_ELIGIBLE','没有可执行的素材。','检查原片、历史任务和引用。',plan=plan)
    check(not unverified or partial,'REVIEW_REQUIRED',
          '有素材未能核实，未提交本批。','用 inspect、repair 或 probe 核实后重新预检。',plan=plan)
    check(cost<=a.budget,'BUDGET','未授权足够积分，尚未提交。',needed=cost)
    if a.auto_replace:local.require_idle()
    with session(ticket,needs_service,notify) as book:
        if book:
            check(book.owner==ledger.owner,'AUTH_REQUIRED','账号已变化。')
            current=records()
            relevant=lambda records:[(r['req'],r['state'],r['task']) for r in records if r['sha'] in {x.sha for x in selected}]
            check(relevant(current)==relevant(ledger.all),'PLAN_CHANGED','历史记录已变化，重新核对。')
        run=flow.Run(selected,book,a.mode,cost,auto=a.auto_replace,cloud_limit=a.cloud_limit)
        result=drive(run,rq.location()/(uuid.uuid4().hex+'.batch'),project,a.wait,notify)
        if partial:result['skipped']=plan['skipped']
        return result

def resume(a,notify):
    check(re.fullmatch('[a-f0-9]{32}',a.id),'BAD_SCOPE','无效的队列编号。')
    p=rq.location()/(a.id+'.batch')
    data=rq.read(p)
    check(not data['stopped'],'STOPPED','用户已停止此队列。')
    if not data['rows']:return dict(batch=a.id,complete=True,points=0)
    ledger=Ledger(c.Ticket.load()) if data['owner'] else None
    history=ledger.all if ledger else []
    scope={row['sha'] for row in data['rows']}
    receipts=[(r['req'],r['sha'],r['state'],r['task']) for r in history if r['sha'] in scope]
    fresh={row['sha']:row.get('approved',0) for row in data['rows'] if row['state']=='待提交'
           and not any(r['sha']==row['sha'] for r in history)}
    points=sum(fresh.values())
    plan=dict(batch=a.id,mode=data['preset'],points=points,items=[
        dict(name=r['name'],state=r['state'],source=r['src'],dest=r['dest'],auto=r['auto'],
             targets=(r.get('binding') or {}).get('paths') or ([r['target']] if r.get('target') else [])) for r in data['rows']])
    plan['plan_id']=approve(a,[a.id,digest(p),receipts,plan])
    if not a.apply:return plan
    check(points<=a.budget and points<=data['remaining'],'BUDGET','待提交任务超过本次或原始预算。',needed=points)
    if any(r['auto'] for r in data['rows']):local.require_idle()
    ticket=c.Ticket.load() if ledger else None
    check(not ledger or ticket and data['owner']==ej.identity(ticket),'AUTH_REQUIRED','需要原剧梦账号。')
    with session(ticket,bool(ledger),notify) as book:
        items=rq.restore(data,book,notify,automatic=True)
        for x,old in zip(items,data['rows']):
            if x.status=='待超分':
                check(old['state']=='待提交' and old['sha']==x.sha and fresh.get(x.sha)==x.price(data['preset']),
                      'RECEIPT_UNCERTAIN','旧提交状态不确定，未再次提交。')
        blocked=[item_info(x,data['preset']) for x in items if x.status=='需核对']
        check(not blocked,'RECEIPT_UNCERTAIN','原任务未通过核对。','请按原 req 查询，禁止重新付费。',items=blocked)
        if not any(x.eligible() for x in items):
            check(all(x.status in ('已保存','已回套') for x in items),'CHECK_FAILED','队列存在无法核对的记录。')
            class Finished:
                priority=data['preset'];cap=reserved=cloud_limit=0
            done=Finished();done.items=items;done.book=book
            rq.checkpoint(done,p,data['project'])
            return dict(batch=a.id,complete=True,points=0)
        run=flow.Run(items,book,data['preset'],points,cloud_limit=data.get('cloud_limit',0),
                     approved_auto={id(x) for x,r in zip(items,data['rows']) if r['auto']})
        return drive(run,p,data['project'],a.wait,notify)
