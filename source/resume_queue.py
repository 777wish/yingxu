"""Per-batch local checkpoints. No service credentials or result URLs in the payload."""
from pathlib import Path
from dataclasses import asdict
import json,os,time,uuid
import dreama_c as c,workflows as flow,auto_replace as ar
from verify_media import plain,digest,stamp,require
from enhance_jobs import message

def location():
    return (Path(os.environ['JY_UI_TEST']).parent if os.getenv("JY_UI_TEST") else c.ROOT)/'待恢复队列'

def describe(x):
    clip=x.clip or x.paired_clip
    return dict(ep=x.ep,name=x.name,src=str(clip.src) if clip else '',dest=str(clip.dest) if clip else '',
                kind=clip.kind if clip else '',paired=bool(x.paired_clip),sha=x.sha,
                auto=x.auto,folder=str(x.folder or ''),project=str(x.project or ''),target=str(x.target or ''),
                master=x.from_master,evidence=x.evidence,hd=str(x.hd or ''),hdsha=x.hdsha,timeline_scope=list(x.timeline_scope),
                binding=asdict(x.replacement) if x.replacement else None,
                manual_paths=[str(p) for p in x.manual_paths],output_dir=str(x.output_dir or ''),
                approval=asdict(x.approval) if x.approval else None,state=x.status)

def checkpoint(run,path,project=None,stopped=False,*,restart=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    rows=[describe(x) for x in run.items if x.status in flow.CLOUD or x.status=='需核对']
    # Only a deliberate save-and-quit permits unattended spending. Legacy snapshots
    # and user-stopped queues remain manual. A second save may only reduce the budget.
    for x,row in zip((x for x in run.items if x.status in flow.CLOUD or x.status=='需核对'),rows):
        row['approved']=x.clip.cost(run.priority) if x.status=='待提交' else 0
    data=dict(version=1,started=time.time(),preset=run.priority,owner=run.book.owner if run.book else '',
              project=str(project or ''),cap=run.cap,stopped=stopped,rows=rows,cloud_limit=run.cloud_limit,
              remaining=max(0,run.cap-run.reserved),
              restart=bool(restart and not stopped and run.pending()))
    raw=c.protect(json.dumps(data,ensure_ascii=False,default=str).encode())
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.part')
    with tmp.open('xb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
    if restart:require(read(path)==json.loads(json.dumps(data,ensure_ascii=False,default=str)),'未能核实保存的进度，请勿退出。')

def read(p):
    require(plain(p) and p.stat().st_size<16*1024**2,'队列记录不可用')
    d=json.loads(c.protect(p.read_bytes(),True))
    require(d['version']==1 and d['preset'] in c.MODES and isinstance(d['rows'],list),'记录版本不符')
    return d

def pending():
    for p in sorted(location().glob('*.batch'),key=lambda p:p.stat().st_mtime,reverse=True):
        try:
            data=read(p)
            if data['rows'] and not data['stopped']:yield p,data
        except (ValueError,OSError,c.Issue,KeyError,TypeError):continue

def restore(data,book,report,*,automatic=False):
    """Recreate the review, not the charge. Server receipts take precedence over a stale checkpoint."""
    require((book.owner if book else '')==data['owner'],'请使用原剧梦账号和团队恢复。')
    mode=data['preset'];out=[];seen=set()
    records=book.rows() if book else []
    for row in data['rows']:
        x=flow.Item(row['ep'],row['name'],sha=row['sha'],status='需核对',from_master=row['master'])
        x.timeline_scope=tuple(row.get('timeline_scope',[]))
        out.append(x)
        try:
            report('重新核对原任务  ·  '+x.name)
            if automatic:require(row['state'] in flow.CLOUD,'上次已标记为需核对，未自动执行。')
            for name in ('project','folder','target'):
                if row[name]:setattr(x,name,Path(row[name]))
            x.manual_paths=tuple(Path(p) for p in row.get('manual_paths',[]))
            if row.get('output_dir'):x.output_dir=Path(row['output_dir'])
            require(not x.manual_paths or row['binding'] and tuple(map(str,x.manual_paths))==tuple(row['binding']['paths']),
                    '手动确认的替换范围与原记录不同。')
            src=Path(row['src']);dst=Path(row['dest'])
            prior=next((r for r in records if r['sha']==x.sha and r['priority']==mode),None)
            if prior:require(prior['state'] not in ('失败','已取消'),'原任务已失败或取消，请单独核对后决定是否重新提交。')
            if x.target and row['auto'] and plain(x.target) and row['hdsha'] and digest(x.target)==row['hdsha']:
                targets=(row['binding'] or {}).get('paths') or [x.target]
                require(all(plain(Path(t)) and digest(Path(t))==row['hdsha'] for t in targets),'部分目标已更新，需核对')
                x.status='已回套';continue
            if row['src']:
                require(src.is_absolute() and plain(src) and digest(src)==x.sha,'原片内容或路径已变化。')
                # A completed download may already exist while a target is locked.
                # Verify against its saved hash or receipt below before any reuse.
                clip=c.inspect(src,dst.parent,row['kind'],None)
                if row['paired']:
                    from dataclasses import replace
                    x.paired_clip=replace(clip,dest=dst)
                else:
                    clip=clip.for_mode(mode)
                    require(clip.dest==dst,'结果路径已变化。');x.clip=clip
            if row['approval']:
                import preview_ui
                a=row['approval']
                x.approval=preview_ui.Approval(Path(a['path']),tuple(a['stamp']),a['sha'],Path(a['project']) if a['project'] else None,a['version'])
                x.approval.check()
            x.evidence=row['evidence']
            saved=Path(row['hd']) if row['hd'] else dst
            if row['hdsha']:
                require(plain(saved) and digest(saved)==row['hdsha'],'已保存的文件发生变化。')
                x.hd=saved;x.hdsha=row['hdsha']
            elif row['dest'] and plain(dst):
                require(prior and prior['state']=='已保存' and Path(prior['saved'] or prior['dest'])==dst,'本地已有同名文件，请核对原任务。')
                x.hd=dst;x.hdsha=digest(dst)
            if row['binding']:
                new=ar.resolve(x)
                require(json.loads(json.dumps(asdict(new),default=str))==row['binding'],'替换位置或文件已经改变，请重新预检。')
                x.replacement=new
            if x.target and row['auto']:
                x.confirm_source()
                paths=set(x.replacement.paths) if x.replacement else {x.target}
                require(not (paths & seen),'其他素材已指向该文件。');seen.update(paths)
            if x.hd:
                x.status='可回套' if row['auto'] and x.target else '已保存'
                continue
            require(x.clip and book,'本地结果缺失，请重新核对。')
            if prior and prior['state'] in ('待确认','查询异常'):
                book.refresh_one(prior,report)
                current=next((r for r in book.rows() if r['req']==prior['req']),None)
                require(current and current['state'] not in ('失败','已取消','待确认','需核对'),'原任务回执待核对，已阻止再次提交。')
                if current['state']=='已保存' and Path(current['saved'] or current['dest'])==dst:
                    require(plain(dst),'原任务结果不可用，请核对。')
                    x.hd=dst;x.hdsha=digest(dst)
                    x.status='可回套' if row['auto'] and x.target else '已保存'
                    continue
            if not prior:
                require(row['state'] in ('待提交','共用结果'),'未找到原回执，已阻止重复提交。')
            x.status='待超分'
        except c.Verify:raise
        except Exception as exc:
            x.status='需核对';x.detail=str(exc) if isinstance(exc,(ValueError,c.Issue)) else message(exc)
    flow.plan(out,book,mode,report)
    for x,row in zip(out,data['rows']):
        if x.status=='待超分' and (row['state'] not in ('待提交','共用结果') or
                any(r['sha']==x.sha and r['priority']==mode for r in records)):
            x.status='需核对';x.detail='不能确认原任务状态，已阻止重复提交。'
    return out

def restart_run(data,book,report):
    require(data.get('restart') and not data['stopped'] and data['rows'],'这批任务没有自动恢复授权。')
    require(bool(data['owner'])==bool(book),'请先验证原剧梦账号。')
    budget=data.get('remaining')
    require(type(budget) is int and 0<=budget<=data['cap'],'剩余预算无法核对。')
    items=restore(data,book,report,automatic=True)
    for x,row in zip(items,data['rows']):
        if x.status=='待超分':
            require(row['state']=='待提交' and x.price(data['preset'])==row.get('approved')
                    and x.sha==row['sha'] and bool(x.sha),'素材或扣费金额已变化，请重新核对。')
        if x.eligible() and row['auto']:
            require(x.target and (x.folder or x.replacement) and not x.approval,'无法核对之前的替换目标。')
    issues=[x for x in items if x.status=='需核对']
    if not any(x.eligible() for x in items):
        require(not issues,'任务未能恢复，请在任务中心核对。'+(issues[0].detail if issues else ''))
        return None
    run=flow.Run(items,book,data['preset'],budget,cloud_limit=data['cloud_limit'],
                 approved_auto={id(x) for x,row in zip(items,data['rows']) if row['auto']})
    # Keep held rows visible without considering them for payment or replacement.
    run.items.extend(issues)
    return run
