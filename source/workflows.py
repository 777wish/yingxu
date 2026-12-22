"""Approved selection, cloud queue admission, receipt tracking and conform."""
from pathlib import Path
from dataclasses import dataclass,replace
from collections import defaultdict,Counter
import os,uuid,time
from project_index import group,local_media,plain_json,HERE
from draft_links import timelines
from pair_recovery import linked_folders,stable_digest
from verify_media import digest,plain,stamp,require,DONE,READY,EXT,MISSING
import studio,media_access,dreama_c as c,film,swap,auto_replace,actual_refs
import timeline_catalog as tc
from scan_fast import reading,ordered_map
from enhance_jobs import validate_dest,message

def timeline_sources(folder,ep):
    # A readable segment list is stronger than an import manifest.
    options=[folder/'Timelines'/i/'draft_content.json' for i,e,n in timelines(folder) if e==ep and Path(i).name==i]
    if len(options)>1:return None
    # The root document of a multi-timeline draft can be the first episode,
    # even when Jianying's selected tab is on a different episode.
    for path in options or [folder/'draft_content.json']:
        doc=plain_json(path)
        if not isinstance(doc,dict) or not isinstance(doc.get('tracks'),list):continue
        materials=doc.get('materials',{})
        used=set()
        lookup={m.get('id'):m for m in materials.get('videos',[]) if isinstance(m,dict)}
        for tr in doc['tracks']:
            if tr.get('type')!='video':continue
            for seg in tr.get('segments',[]):
                if seg.get("visible") is False:continue
                m=lookup.get(seg.get("material_id"))
                if not m or not m.get('path'):return None
                used.add(Path(m['path']).name.casefold())
        return used
    return None

def changes(folder,views,eps=None):
    targets=[folder/HERE]
    for hd in (False,True):targets+=list(group(folder,0,hd).glob("*"))
    for e,ctx in views.items():
        if not e or (eps is not None and e not in eps):continue
        for h in [False,True]:targets+=list(group(folder,e,h).glob("*"))
        folders=linked_folders(ctx)
        if not folders and (master:=master_source(ctx,e)):folders=[master]
        for p in folders:
            if p/'draft_content.json' in targets:continue
            targets.extend([p/'draft_content.json',p/'Timelines'/'project.json'])
            targets+=list((p/'Timelines').glob('*/draft_content.json'))
            targets+=list((p/'Resources'/'local').glob('*'))
    out=[]
    for p in sorted(set(targets)):
        try:
            if plain(p) and p.suffix.lower() not in (".part",".tmp"):out.append((str(p),stamp(p)))
        except OSError:pass
    return tuple(out)

@dataclass
class Item:
    ep:int
    name:str
    project:Path|None=None
    folder:Path|None=None
    target:Path|None=None
    evidence:str=''
    status:str=''
    clip:object=None
    sha:str=''
    hd:Path|None=None
    hdsha:str=''
    approval:object=None
    detail:str=''
    auto:bool=False
    existing:object=None
    source_item:object=None
    retries:int=0
    replacement:object=None
    paired_clip:object=None
    from_master:bool=False
    manual_paths:tuple=()
    output_dir:Path|None=None
    timeline_scope:tuple=()
    def eligible(self):return self.status in ('待超分','可回套','复用结果','恢复下载','跟踪原任务','共用结果')
    def price(self,p):return self.clip.cost(p) if self.status=='待超分' else 0
    def confirm_source(self,*,targets=True):
        if self.approval:self.approval.check()
        if self.output_dir:auto_replace.check_output(self)
        if self.replacement:
            if targets:auto_replace.check_targets(self)
        elif self.target and self.sha:
            require(local_media(self.folder)==self.target.parent and plain(self.target) and digest(self.target)==self.sha,"草稿内原片已变动")
        if self.clip:
            self.clip.unchanged()
            require(digest(self.clip.src)==self.sha,"已选原片变动，停止提交")

def master_source(view,ep):
    folder=getattr(view,'named_folder',None)
    if not folder or view.uncertain:return None
    if not any(not ref.offline and ref.folder==folder and ref.meaning.startswith("整理来源") for ref in view.refs):return None
    if tc.bound(ep):return folder
    return folder if sum(n==ep for _,n,_ in timelines(folder))==1 else None

def source_folder(view,ep):
    folders=linked_folders(view)
    if len(folders)==1:return folders[0]
    return master_source(view,ep) if not folders else None

def master_items(project,folder,ep,batch,preset,*,master=True,save_only=False,scope=()):
    active=None if tc.bound(ep) else timeline_sources(folder,ep)
    for r in batch:
        if r.obj.get('_pool') and r.obj.get('_evidence')=='unavailable' and not plain(actual_refs.record_path(folder,r.obj)):
            # Do not reparse the same opaque timeline for every unrelated candidate.
            continue
        x=Item(ep,r.name,project,folder,status="需核对",from_master=master)
        x.timeline_scope=tuple(scope) if tc.bound(ep) else ()
        output=group(project,r.obj.get('_store_ep',ep),True)
        if r.obj.get('_copy_confirmed'):
            x.status='已保存';x.evidence='已核对工程副本，本次不提交'
            yield x
            continue
        try:
            require(plain(r.a) and not r.obj.get("other_version"),"原片缺失或版次不一致")
            require(not r.obj.get("blocked"),"原片存在冲突，请重新搜索素材")
            observed=None
            if tc.bound(ep) and r.obj.get('_evidence') in ('backup','unavailable'):
                observed=actual_refs.lookup(folder,r.obj)
                require(observed,'未确认此时间线正在使用该文件，已跳过')
            x.sha=stable_digest(r.a)[0]
            require(x.sha==r.obj.get("archive"),"归档内容已变化，请重新搜索素材")
            proof=actual_refs.needed(folder,r.obj)
            if tc.bound(ep):
                require('_line' in r.obj,'缺少时间线记录')
                tc.confirm(folder,r.obj)
                if r.obj['_evidence']!='live' or not r.obj.get('target'):
                    observed=observed or actual_refs.lookup(folder,r.obj)
                    require(observed and stable_digest(observed[1])[0] in {x.sha,stable_digest(r.b)[0] if r.b else ''},
                            '未确认此时间线正在使用该文件，已跳过')
            if proof and save_only:
                if r.b:
                    x.status='已保存';x.hd=r.b;x.evidence='已有高清'
                else:
                    require(r.state==MISSING,"请核对原片版本")
                    x.clip=c.inspect(r.a,output,'原素材',preset)
                    x.status='待超分';x.evidence='核实后另存' if tc.bound(ep) else '仅另存'
                yield x
                continue
            if proof:
                if active==set():
                    x.status='未在时间线';x.detail='本集没有可见视频片段'
                    yield x
                    continue
                observed=observed or actual_refs.lookup(folder,r.obj)
                require(observed,'没有唯一的导出读取记录。可能未上时间线或引用已变化，本次不替换。')
                x.evidence=observed[0]
            if r.b:
                require(plain(r.b),"超分文件已移动")
                x.hd=r.b;x.hdsha=stable_digest(r.b)[0]
                root=local_media(folder)
                names={v["file"] for v in r.obj.get("local_copies",[]) if Path(v["project"])==folder}
                if proof and actual_refs.confirmed(folder,r.obj,r.b):
                    x.target=observed[1];x.status='已回套'
                    yield x
                    continue
                if not proof and names and root:
                    targets=sorted(root/n for n in names if Path(n).name==n)
                    require(len(targets)==len(names) and all(plain(p) for p in targets),"草稿副本已变化")
                    if all(digest(p)==x.hdsha for p in targets):
                        x.target=targets[0];x.status='已回套';x.evidence='高清内容一致'
                        yield x
                        continue
                require(r.valid() and r.state not in ('跳过','需选草稿','草稿另版'),"需要确认原片版本")
                x.paired_clip=replace(c.inspect(r.a,r.b.parent,'原素材',None),dest=r.b)
                if r.obj.get('_saved') and r.b.parent!=output:x.output_dir=r.b.parent
            else:
                require(r.state==MISSING,"请先核对重名、缺失或素材版次")
                x.clip=c.inspect(r.a,output,'原素材',preset)
            b=auto_replace.resolve(x)
            x.replacement=b;x.target=b.paths[0]
            names={p.name.casefold() for p in b.paths}|{r.name.casefold()}
            if active is not None and not active.intersection(names):
                x.status='未在时间线';x.detail="本集可读轨道未引用此素材"
            else:
                x.status='可回套' if r.b else '待超分'
                x.evidence=b.kind if proof else '时间线已确认' if active is not None else '总工程匹配'
                if len(b.paths)>1:x.evidence+=f" × {len(b.paths)}"
        except Exception as exc:
            x.detail=str(exc) if isinstance(exc,(ValueError,c.Issue)) else message(exc)
        yield x

@reading
def inventory(project,views,rows,eps,progress,preset="low",*,save_only=False):
    output=[]
    episodes=list(dict.fromkeys([e for e in views if e in eps]+sorted(eps)))
    batches=defaultdict(list)
    for r in rows:batches[r.ep].append(r)
    if len(episodes)>1 and all(tc.bound(e) and master_source(views.get(e),e) for e in episodes):
        progress(f'并行核对 {len(episodes)} 条时间线和原片')
        @reading
        def inspect_tab(e):
            return list(master_items(project,master_source(views[e],e),e,batches[e],preset,
                                      save_only=save_only,scope=eps))
        for result in ordered_map(inspect_tab,episodes):output.extend(result)
        episodes=[]
    for ep in episodes:
        batch=batches[ep]
        folders=linked_folders(views.get(ep))
        master=master_source(views.get(ep),ep) if not folders else None
        if master:
            caption=batch[0].obj.get('_tab_title') if batch else ''
            progress('正在核对时间线和原片 · '+(caption or str(ep)))
            output.extend(master_items(project,master,ep,batch,preset,save_only=save_only,scope=eps))
            continue
        folder=folders[0] if len(folders)==1 else None
        if folder and any(actual_refs.needed(folder,r.obj) for r in batch):
            progress(f"正在核对第 {ep} 集的实际引用")
            output.extend(master_items(project,folder,ep,batch,preset,master=False,save_only=save_only))
            continue
        root=local_media(folder) if folder else None
        active=timeline_sources(folder,ep) if folder else None
        local=defaultdict(list);seen=set()
        progress(f'正在核对第 {ep} 集的草稿副本与归档')
        if root:
            for p in root.iterdir():
                if p.suffix.lower() in EXT and plain(p):
                    try:local[stable_digest(p)[0]].append(p)
                    except (OSError,ValueError):continue
        for r in batch:
            x=Item(ep,r.name,project,folder,status="需核对")
            output.append(x)
            try:
                require(root,"未能唯一匹配分集草稿，请在替换预检中选择。")
                require(plain(r.a) and not r.obj.get("other_version"),'草稿使用其他版次或原片丢失')
                require(not r.obj.get("blocked") or r.state in ("已找回原片",DONE),'原片归档存在冲突')
                x.sha=stable_digest(r.a)[0]
                require(r.state=="已找回原片" or x.sha==r.obj.get("archive"),"归档内容已变动")
                if r.b:
                    x.hd=r.b;x.hdsha=stable_digest(r.b)[0]
                    if local[x.hdsha] and (not local[x.sha] or x.sha==x.hdsha) and len(local[x.hdsha])==1:
                        x.target=local[x.hdsha][0];seen.add(x.target);x.status="已回套";x.evidence="高清内容一致";continue
                hits=local[x.sha]
                require(len(hits)==1 and not local.get(x.hdsha),"草稿内没有唯一匹配的原片")
                x.target=hits[0];seen.add(x.target)
                require(x.target.suffix.lower()==r.a.suffix.lower(),"副本格式不符")
                if active is not None and not active.intersection({x.target.name.casefold(),x.name.casefold()}):
                    x.status="未在时间线";continue
                x.evidence="时间线已确认" if active else "草稿内匹配"
                if r.b:
                    require(r.valid() and r.state not in ('跳过','需选草稿','草稿另版'),"需要确认原片版本")
                    x.status='可回套'
                else:
                    require(r.state==MISSING and r.a.suffix.lower()=='.mp4',"请先核对重名、缺失或视频格式")
                    x.clip=c.inspect(r.a,group(project,ep,True),'原素材',preset)
                    x.status='待超分'
            except Exception as exc:x.detail=str(exc) if isinstance(exc,(c.Issue,ValueError)) else message(exc)
        for p in sorted({v for vs in local.values() for v in vs}-seen):
            output.append(Item(ep,p.name,project,folder,p,status="待整理",detail="草稿含未匹配的本地视频，请重新搜索素材或核对版本"))
    if any(tc.bound(ep) for ep in eps):
        hidden={r.uid for r in rows if r.obj.get('_pool')}
        merged=[];seen={}
        for x in output:
            if (x.ep,x.name) in hidden and not x.eligible() and x.status!='已回套':continue
            clip=x.clip or x.paired_clip
            if x.eligible() and clip:
                k=(clip.src,x.sha,x.target)
                if k in seen:
                    seen[k].evidence='多条时间线共用'
                    continue
                seen[k]=x
            merged.append(x)
        output=merged
    def targets(x):return x.replacement.paths if x.replacement else (x.target,)
    counts=Counter(p for x in output if x.eligible() for p in targets(x) if p)
    for x in output:
        if any(counts[p]>1 for p in targets(x)):x.status='需核对';x.detail='同一个目标对应多个素材，已暂停。'
    return output

def plan(items,book,priority,report):
    # The rendered bill is also the submission set, never append newly detected items.
    records=book.rows() if book else []
    live={r['sha']:r for r in records if r['state'] not in ('已取消','失败')}
    dests={Path(r['dest']):r['sha'] for r in live.values()}
    seen={};out=set()
    for x in items:
        if not x.eligible():continue
        try:
            report('检查版本及重复任务  ·  '+x.name)
            x.confirm_source()
            if x.status=='可回套':
                require(x.hd and digest(x.hd)==x.hdsha,"高清文件已变化");continue
            require(x.clip.kind!="粗剪成片" or (x.approval and x.approval.path==x.clip.src),"请先播放并确认成片")
            require(x.status=='待超分' and book is not None,"请先连接剧梦")
            c.mode(priority).validate(x.clip.size,x.clip.duration,x.clip.rate)
            validate_dest(x.clip)
            require(x.clip.dest not in out and dests.get(x.clip.dest,x.sha)==x.sha,"目标位置已有其他任务")
            out.add(x.clip.dest)
            prev=live.get(x.sha)
            if prev and prev.get("priority",priority)!=priority:
                raise ValueError("已有"+c.mode_label(prev.get("priority"))+"任务，与本次选择不同。未复用或重复扣费，请核对任务记录。")
            if x.sha in seen:
                x.source_item=seen[x.sha];x.status="共用结果";continue
            if prev:
                x.existing=prev
                if prev['state']=='已保存':
                    old=Path(prev['saved'] or prev['dest'])
                    if plain(old):x.status="复用结果"
                    else:
                        require(bool(prev['task']),"历史编号不完整，暂停")
                        x.status='恢复下载'
                else:
                    require(prev['state'] not in ('需核对','待确认'),'剧梦历史记录待核对，已拦截重复付费')
                    x.status='跟踪原任务'
            seen[x.sha]=x
        except Exception as exc:
            x.status="需核对";x.detail=str(exc) if isinstance(exc,(ValueError,c.Issue)) else message(exc)
    return sum(x.price(priority) for x in items)

def reuse(x,source):
    from tempfile import TemporaryDirectory
    dest=x.clip.dest
    # Save a verified result even while a draft is locked. Check the targets again at commit.
    x.confirm_source(targets=False)
    require(plain(source),"找不到已下载的结果")
    old=digest(source)
    if source!=dest:
        validate_dest(x.clip)
        film.compare(x.clip.src,source)
        dest.parent.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=dest.parent,prefix=".jy_reuse_") as tmp:
            p=Path(tmp)/dest.name
            swap.backup_file(source,p,old)
            require(not dest.exists(),'已有同名结果，未覆盖')
            os.rename(p,dest)
    require(digest(dest)==old,'结果已变化')
    x.hdsha=old;x.hd=dest

def conform(x):
    if x.replacement:return auto_replace.apply(x)
    require(x.target and x.project and x.folder and x.hd and x.auto,'未批准回套')
    require(local_media(x.folder)==x.target.parent and x.target.resolve()==x.target,'剪映位置已变化')
    require(digest(x.hd)==x.hdsha,"高清文件已更换")
    if digest(x.target)==x.hdsha:return "已回套"
    if media_access.inspect_files([x.target],identify=False).files:
        x.detail=media_access.inspect_files([x.target]).text();return "等待释放"
    x.confirm_source()
    plans,_,report=studio.print_plan(x.project,work=x.folder,selection={(x.ep,x.name)},save_report=False)
    selected=[(d/r.name,r) for d,batch in plans.items() for r in batch]
    require(len(selected)==1 and selected[0][0]==x.target,report[0][-1] if report else '目标不唯一')
    _,row=selected[0]
    require(row.old==x.sha and row.new==x.hdsha and row.src==x.hd,'提交后文件对应关系已变化')
    studio.commit(plans,True)
    x.detail="已自动备份并核对写入结果"
    return "已回套"

CLOUD={"待提交","增强中","恢复下载","跟踪原任务","复用结果","共用结果","等待释放","待回套"}
IN_FLIGHT={"增强中","跟踪原任务","恢复下载"}
class HoldSubmission(Exception):pass

class Run:
    def __init__(self,items,book,priority,cap,auto=False,*,cloud_limit=0,approved_auto=None):
        self.book=book;self.items=[x for x in items if x.eligible()]
        require(self.items and priority in c.MODES,'没有可执行的素材。')
        self.priority=priority;self.cap=cap;self.reserved=0;self.paused=False;self.receipts={}
        self.set_limit(cloud_limit)
        self.wait_reason='';self.next_poll=time.monotonic()+20;self.last_polled={}
        self.hold_writes=False;self.quick_poll=False;self._round=set()
        require(sum(x.price(priority) for x in self.items)<=cap,"已超过所设积分预算。")
        for x in self.items:
            approved=auto if approved_auto is None else id(x) in approved_auto
            if x.replacement and not approved:
                x.replacement=x.target=x.folder=None
                x.manual_paths=()
                x.evidence="仅另存"
            x.auto=bool(approved and x.target and (x.folder or x.replacement) and not x.approval
                        and (not x.clip or x.clip.kind=="原素材"))
            if x.status=='待超分':x.status='待提交'
            elif x.status=='可回套':x.status='待回套' if x.auto else '可预检'
    def pending(self):return [x for x in self.items if x.status in CLOUD]
    def set_limit(self,n):
        require(type(n) is int and n>=0,'排队上限不可为负数。')
        self.cloud_limit=n
    def in_flight(self):
        return sum(x.status in IN_FLIGHT for x in self.items)
    def room(self):
        return self.cloud_limit==0 or self.in_flight()<self.cloud_limit
    def can_feed(self):
        return self.room() and any(x.status=='待提交' for x in self.items)
    def pump(self,report):
        # The GUI persists a checkpoint between consecutive receipts. No completion barrier.
        self.cycle(report,incremental=True)
    def fail(self,x,exc):
        x.status='需核对';x.detail=str(exc) if isinstance(exc,(c.Issue,ValueError)) else message(exc)
        if x.auto and x.hd:x.detail="超分结果已保存，请核对替换状态。"+x.detail
    def complete(self,x,p):
        reuse(x,p);x.status="待回套" if x.auto else "已保存";x.detail=str(x.hd)
    def settle(self,x,report):
        if self.hold_writes or self.paused or x.status not in ('待回套','等待释放'):return
        report("正在核对替换文件  ·  "+x.name)
        try:x.status=conform(x)
        except Exception as exc:self.fail(x,exc)
    def cycle(self,report,*,incremental=False):
        if self.paused:return
        self.wait_reason='';self.quick_poll=False
        # First recover existing receipts. Never retry the creation of a paid task.
        remote=[x for x in self.pending() if x.status in ("增强中","跟踪原任务","恢复下载","复用结果")]
        if incremental and self._round:
            remote=[x for x in remote if id(x) in self._round]
            self._round.clear()
        elif incremental and remote and self.can_feed():
            now=time.monotonic()
            if now<self.next_poll:remote=[]
            else:
                remote=[min(remote,key=lambda x:self.last_polled.get(id(x),0))]
                self.next_poll=now+20
        if remote:
            self.book.api.ticket.guard()
            history={r['sha']:r for r in self.book.rows() if r['state'] not in ('失败','已取消')}
            for index,x in enumerate(remote):
                if self.paused:return
                self.last_polled[id(x)]=time.monotonic()
                try:
                    r=history.get(x.sha)
                    require(r and (not x.existing or r["req"]==x.existing["req"]),'原任务失败或已取消，请查看记录')
                    require(r.get("priority",self.priority)==self.priority,"原任务套餐或模式不符，请核对任务记录")
                    if x.status=="恢复下载":
                        self.book.refresh_one(dict(r,src=str(x.clip.src),dest=str(x.clip.dest)),report)
                        x.status='跟踪原任务'
                    elif r['state'] not in ('已保存','需核对'):
                        self.book.refresh_one(r,report)
                    r=next(v for v in self.book.rows() if v['req']==r['req'])
                    require(r["state"] not in ("需核对","失败","已取消"),r['note'] or r["state"])
                    if r["state"]=='已保存':
                        self.complete(x,Path(r['saved'] or r['dest']))
                        if incremental:
                            # Return to the caller to checkpoint this download and
                            # conform before fetching the next completed video.
                            self._round={id(z) for z in remote[index+1:]}
                            self.quick_poll=bool(self._round)
                            break
                        self.settle(x,report)
                    elif r["state"]=="待确认":
                        x.retries+=1
                        require(x.retries<=3,"未找到唯一回执，不会重新扣费")
                    else:x.detail=r['state'];x.retries=0
                except c.Verify:raise
                except Exception as exc:
                    if isinstance(exc,(c.Network,OSError)) and x.retries<4:x.retries+=1;x.detail="连接中断，将继续查询原任务"
                    else:self.fail(x,exc)
        for x in self.pending():
            if self.paused:return
            if x.status!='待提交':continue
            if not self.room():break
            committed=False
            try:
                require(x.clip.kind!="粗剪成片" or (x.approval and x.approval.path==x.clip.src),"请先播放并确认成片")
                x.confirm_source();charge=x.clip.cost(self.priority)
                require(self.reserved+charge<=self.cap,'超出预估积分上限')
                batch=self.book.check_batch([x.clip],self.priority,report)
                require(batch[0][1]==x.sha,"素材已变化")
                if self.paused or not self.room():return
                x.confirm_source()
                def before_payment():
                    nonlocal committed
                    if self.paused or not self.room():raise HoldSubmission()
                    x.confirm_source()
                    self.reserved+=charge
                    committed=True
                self.book.submit(batch,self.priority,report,precharge=before_payment)
                x.status="增强中";x.detail="已提交，等待剧梦返回处理进度"
            except c.Verify:raise
            except HoldSubmission:break
            except Exception as exc:
                saved=next((r for r in self.book.rows() if r['sha']==x.sha and r['state'] not in ('失败','已取消')),None)
                if saved and saved.get("priority",self.priority)==self.priority:
                    x.status='跟踪原任务';x.existing=saved
                    if saved['state']=='待确认':
                        self.wait_reason='提交回执待核对'
                        self.next_poll=0.
                        break
                elif not committed and isinstance(exc,(c.QueueFull,c.Network)):
                    self.wait_reason='剧梦队列已满' if isinstance(exc,c.QueueFull) else '连接暂时中断'
                    report(self.wait_reason+'，稍后自动检查')
                    break
                else:self.fail(x,exc)
            if incremental:break
        for x in self.pending():
            if self.paused:return
            try:
                if x.status=='共用结果':
                    first=x.source_item
                    if first.hd and first.hdsha:self.complete(x,first.hd)
                    elif first.status not in CLOUD:raise ValueError("同内容任务未通过校验。")
                if incremental or not any(x is r for r in remote) or x.status=='待回套':
                    self.settle(x,report)
            except Exception as exc:self.fail(x,exc)
