"""Local adapters. Reuse the application's evidence, copy and rollback code."""
import os,re,threading,tempfile
from pathlib import Path
from collections import Counter
import project_index as pi, timeline_catalog as tc, timeline_split as sp, studio,swap
import draft_paths, draft_render as dr, split_native, actual_refs, workflows as flow
from draft_names import draft_name
from material_rows import project_rows
from verify_media import plain,digest,EXT
from agent_protocol import Problem,check,approve,choose,episodes,readable_error

def directory(raw,*,new=False):
    p=Path(raw).absolute()
    check(len(p.drive)==2 and p.is_absolute() and '..' not in p.parts and p.resolve()==p and
          (pi.entry(p) or new and not os.path.lexists(p)),
          'BAD_PATH','只接受现有本机目录或明确指定的新目录，不跟随目录链接。',path=str(p))
    return p

def projects():
    from PySide6.QtCore import QSettings
    cfg=QSettings('FilmTools','ShuoConform')
    def read(name):
        paths=cfg.value(name,[])
        if isinstance(paths,str):paths=[paths]
        return {Path(s) for s in paths or [] if isinstance(s,str) and len(Path(s).drive)==2 and Path(s).is_absolute()}
    return sorted(p for p in (set(pi.BASIC.glob('*'))|read('otherProjects')|read('recent'))-read('hiddenProjects')
                  if pi.entry(p) and plain(p/pi.HERE))

def resolve(text,draft=False,project=None):
    target=Path(text)
    check(bool(text.strip()),'BAD_PATH','工程名称不能为空。')
    if target.is_dir() and (target.is_absolute() or len(target.parts)>1):
        p=directory(target)
    else:
        options=pi.drafts() if draft else projects()
        names=lambda v:{v.name,draft_name(v)} if draft else {v.name}
        matches=[v for v in options if str(target)==str(v) or text in names(v)]
        if not matches and draft and project:
            data=studio.load_project(project)
            previous=data.get('split_old_paths',{})
            ids={str(val) for path,val in previous.items() if Path(path)==target or Path(path).name==text}
            matches=[v for v in options if str(draft_paths.identity(v)) in ids and str(v) in data['projects']]
        check(len(matches)==1,'AMBIGUOUS' if matches else 'NOT_FOUND','未找到唯一匹配的工程。',
              '通过 drafts 或 projects 取得绝对路径。',matches=matches)
        p=directory(matches[0])
    check((not (p/'.jy_preview_owner.json').exists() and
           any(plain(p/n) for n in pi.KNOWN)) if draft else plain(p/pi.HERE),'BAD_PATH','目录不是有效的剪映草稿或映序项目。')
    return p

def lines(folder):
    return [dict(id=r['id'],name=r.get('name',''),episodes=tc.labels(r.get('name',''))) for r in sp.active_lines(folder)]

def list_drafts():
    return [dict(name=draft_name(p),path=p,editing=(p/'.locked').exists(),timelines=len(sp.active_lines(p)))
            for p in pi.drafts() if not (p/'.jy_preview_owner.json').exists()]

def require_idle():
    check(not dr.jy_running(),'EDITOR_BUSY','剪映正在使用草稿。','等待剪映完全退出再重试，不强制关闭。',retry=True)

def timeline(a,notify):
    project=resolve(a.project) if getattr(a,'project',None) else None
    src=resolve(a.draft,True,project)
    info=lines(src)
    if a.cmd=='timelines':return dict(draft=src,title=draft_name(src),timelines=info)
    if a.timeline:
        keys=[r['id'] for r in info if a.timeline in (r['id'],r['name'])]
        check(len(keys)==1,'BAD_SCOPE','无法唯一匹配时间线。','使用 timelines 返回的时间线 ID。')
    else:
        keys=choose({r['id']:r['episodes'] for r in info},a.episodes)
    check(keys,'BAD_SCOPE','未找到指定时间线。')
    picked=[r for r in sp.active_lines(src) if r['id'] in keys]
    check(len(picked)==len(keys),'SOURCE_CHANGED','工程已变化，请重新核对。')
    if a.cmd=='preview':
        check(len(keys)==1,'BAD_SCOPE','预览需指定一条时间线。')
        import preview_copy
        cached,_=preview_copy.lookup(src,keys[0],dr.CACHE)
        data=dict(timeline=keys[0],draft=src,cached=bool(cached),video=cached)
        if a.apply and not cached:
            require_idle()
            data['video'],_=dr.render(src,notify,threading.Event(),lineid=keys[0],copy_line=True)
        return data
    dest=directory(a.output or src.parent)
    check(not dest.is_relative_to(src) and (not a.register or dest==src.parent),
          'BAD_PATH','新工程必须位于总工程之外，登记首页需使用原草稿根目录。')
    names=[r['name']+a.suffix for r in picked]
    check(all(sp.valid_name(n) for n in names) and len(set(n.casefold() for n in names))==len(names)
          and all(dest/n!=src for n in names),'NAME_CONFLICT','分集名称无效、重复或与原工程冲突。','更改 --suffix。')
    if a.apply:require_idle()
    mode='keep' if a.keep else 'copy'
    archive=sp.Originals(src) if a.keep else sp.original_index(src,project,others=projects())
    index=pi.plain_json(sp.ROOT_META)
    parts=[sp.analyze(src,r,n,mode=mode,index=index,archive=archive) for r,n in zip(picked,names)]
    plan=[]
    for part in parts:
        path=dest/part.title
        existing=os.path.lexists(path)
        status='new' if part.ready() else 'blocked'
        issue=' '.join(part.problems)
        if existing:
            try:split_native.resume(part,path);status='resume'
            except Exception as exc:status='conflict';issue=readable_error(exc)['message']
        plan.append(dict(id=part.line['id'],path=path,status=status,native=part.native,reason=issue))
    data=dict(draft=src,mode=mode,parts=plan,register=a.register)
    if not a.apply:return data
    check(not any(r['status'] in ('conflict','blocked') for r in plan),'SPLIT_CONFLICT',
          '存在同名工程或无法拆分的时间线，已保留所有文件。','检查 parts，更改后缀或选择可用的集数。',parts=plan)
    result=sp.split_batch(parts,dest,notify)
    data.update(saved=list(result.ready),resumed=result.resumed,failed=result.failed)
    if a.register and result.ready:
        try:data['registered']=sp.register([dest/n for n in result.ready])
        except Exception as exc:result.failed['首页登记']=readable_error(exc)['message']
    if result.failed:
        raise Problem('SPLIT_PARTIAL','部分分集尚未通过核验。','检查失败原因，保留相同范围、后缀和输出位置续拆。',result=data)
    return data

def collect(a,notify):
    from media_search import Search
    search=Search(timelines=True)
    if a.cmd=='collect':
        src=resolve(a.draft,True)
        out=directory(a.output,new=True)
        check(not out.is_relative_to(src) and (not out.exists() or not any(out.iterdir())),
              'BAD_PATH','请选总工程之外的空目录或新目录。')
        roots=[directory(d) for d in a.search]
        episodes(a.episodes)
        if not a.apply:return dict(draft=src,project=out,episodes=a.episodes,additional_roots=roots)
        notify('正在整理剪映原片')
        doc=pi.collect([src],out,roots,a.episodes,searcher=search)
    else:
        out=resolve(a.project)
        doc=studio.load_project(out)
        if not a.apply:return dict(project=out,drafts=doc['projects'],entries=len(doc['rows']))
        notify('正在刷新素材索引')
        doc=pi.refresh_index(out,doc,searcher=search)
    return dict(project=out,entries=len(doc['rows']),blocked=sum(bool(r.get('blocked')) for r in doc['rows']))

def view(project,expr=''):
    meta=tc.project(studio.load_project(project),receipts=True,history_root=project)
    for obj in meta['rows']:
        check(sp.valid_name(obj['name']),'BAD_INDEX','素材名称不能含有目录。')
    rows,views=project_rows(project,meta)
    labels={e:tab['episodes'] for e,tab in meta.get('_tabs',{}).items()}
    for r in rows:labels.setdefault(r.ep,[r.ep])
    selected=choose(labels,expr)
    return meta,views,[r for r in rows if r.ep in selected],selected

def inspect_project(a,notify):
    project=resolve(a.project)
    meta,views,rows,selection=view(project,a.episodes)
    summary=[]
    for ep in selection:
        subset=[r for r in rows if r.ep==ep and not r.obj.get('_pool')]
        tab=meta.get('_tabs',{}).get(ep,{})
        entry=dict(name=tab.get('title',str(ep)+'集'),episodes=tab.get('episodes',[ep]),
                   timeline=tab.get('line'),count=len(subset),basis=tab.get('state','index'),
                   states=dict(Counter(r.state for r in subset)))
        if tab.get('_complete'):
            entry.update(verified=sum(bool(r.obj.get('_proven')) for r in subset),
                         empty=bool(tab.get('_empty')),pending=0)
        if a.cmd=='probe':
            folder=flow.source_folder(views.get(ep),ep)
            check(folder,'AMBIGUOUS','没有唯一的工程引用，请检查工程路径。')
            candidates=[r for r in rows if r.ep==ep and actual_refs.needed(folder,r.obj)]
            pending=actual_refs.needs_probe(folder,ep,candidates)
            entry['pending']=len(pending)
            if a.apply and pending:
                require_idle()
                notify('核验时间线 '+entry['name'])
                try:
                    entry['verified']=actual_refs.probe(folder,ep,candidates,notify,threading.Event(),project=project)
                    if not entry['verified']:
                        if actual_refs.proven_scope(folder,ep,[r.obj for r in candidates])==set():entry['empty']=True
                        else:entry['error']='剪映未确认本时间线使用的候选原片。'
                except (ValueError,OSError) as exc:
                    if len(selection)==1 or dr.jy_running():raise
                    entry['error']=str(exc)
                    notify(entry['name']+' 核验未完成，继续其他时间线。'+str(exc))
        elif getattr(a,'details',False):
            entry['clips']=[dict(name=r.name,original=r.a,enhanced=r.b,status=r.state) for r in subset]
        summary.append(entry)
    failed=[g for g in summary if g.get('error')]
    check(not failed,'PROBE_PARTIAL','部分时间线未通过核验，已保留成功项。','核对 groups 中的 error，单独重试未通过的时间线。',groups=summary)
    return dict(project=project,drafts=meta['projects'],groups=summary,
                files=len(list(tc.distinct(r for r in rows if not r.obj.get('_pool')))))

def candidate_files(row):
    for k in ('found','target','asset_path'):
        if row.get(k):yield Path(row[k])
    for k in ('paths','source_candidates','download_aliases'):
        for path in row.get(k) or ():
            if isinstance(path,str):yield Path(path)
    for item in row.get('local_copies') or ():
        if sp.valid_name(item['file']):yield Path(item['project'])/'Resources'/'local'/item['file']

def valid_copy(src,sha):
    try:return (src.is_absolute() and len(src.drive)==2 and plain(src) and src.resolve()==src and digest(src)==sha)
    except OSError:return False

def repair(a,notify):
    # doctor reuses this inspection without exposing any mutation switch.
    apply=a.cmd=='repair' and getattr(a,'apply',False)
    project=resolve(a.project)
    index=project/pi.HERE
    prior=digest(index)
    raw=pi.plain_json(index)
    check(raw.get('version')==1 and isinstance(raw.get('rows'),list) and isinstance(raw.get('projects'),list)
          and not any((project/file).exists() for file in pi.KNOWN),'BAD_INDEX','无法识别分集索引或与草稿目录重合。')
    for r in raw['rows']:
        check(sp.valid_name(r['name']) and type(r['ep']) is int and r['ep']>=0,'BAD_INDEX','分集索引含有无效路径。')
    data=draft_paths.reconnect(raw)
    _,missing=pi.split_projects(data['projects'])
    changed=data['projects']!=raw['projects']
    actions=[];pending=[]
    if changed:
        snapshot=project/'.映序修复记录'/('索引-'+prior+'.json')
        actions.append(dict(kind='reconnect',before=raw['projects'],after=data['projects'],backup=snapshot))
        if apply:
            check(digest(index)==prior,'SOURCE_CHANGED','索引已变化，请重新核对。')
            check(snapshot.resolve()==snapshot,'BAD_PATH','备份路径不可用。')
            if not os.path.lexists(snapshot):sp.copy_new(index,snapshot)
            check(valid_copy(snapshot,prior) and digest(index)==prior,'SOURCE_CHANGED','索引备份未通过校验。')
            pi.save_meta(index,data)
            check(pi.plain_json(index)==data,'CHECK_FAILED','新工程路径未能通过回读核对。')
    for path in missing:pending.append(dict(kind='offline',path=path))
    backup=None
    for row in data['rows']:
        name=row['name'];sha=row.get('archive','')
        dst=pi.group(project,row['ep'])/name
        if os.path.lexists(dst):
            if not plain(dst) or dst.resolve()!=dst or sha and digest(dst)!=sha:
                pending.append(dict(kind='changed',path=dst))
            continue
        if not re.fullmatch('[0-9a-f]{64}',sha or '') or dst.suffix.lower() not in EXT:
            pending.append(dict(kind='no_hash',path=dst));continue
        if backup is None:
            backup={}
            for job,doc in swap.history():
                for rec in doc['files']:
                    if sp.valid_name(rec.get('name','')):
                        backup.setdefault(rec.get('old'),[]).append(job/'原片'/rec['name'])
        paths=list(candidate_files(row))+backup.get(sha,[])
        source=next((p for p in dict.fromkeys(paths) if valid_copy(p,sha)),None)
        if not source:
            pending.append(dict(kind='missing',path=dst));continue
        actions.append(dict(kind='restore_archive',path=dst,source=source))
        if apply:
            notify('已核对原片内容，正在补齐归档 '+name)
            check(dst.resolve()==dst and dst.parent.parent==project,'BAD_PATH','归档路径发生变化。')
            dst.parent.mkdir(exist_ok=True)
            check(pi.entry(dst.parent) and not os.path.lexists(dst),'FILE_BUSY','目录或目标已变化。')
            with tempfile.TemporaryDirectory(dir=dst.parent,prefix='.yx_fix_') as tmp:
                f=Path(tmp)/name
                sp.copy_new(source,f)
                check(valid_copy(f,sha) and not os.path.lexists(dst),'CHECK_FAILED','内容发生变化，不覆盖现有文件。')
                os.rename(f,dst)
            check(valid_copy(dst,sha),'CHECK_FAILED','归档回读失败。')
    result=dict(project=project,actions=actions,unresolved=pending)
    if apply and pending:raise Problem('REPAIR_PARTIAL','仍有无法核验的原片或目录。','执行 rescan 预检，保留已变动的文件。',result=result)
    return result

def backups(a):
    rows=swap.history()
    if a.cmd=='backups':
        return [dict(id=p.name,folder=m['folder'],count=len(m['files']),state=m.get('state')) for p,m in rows]
    found=[(p,m) for p,m in rows if p.name==a.id]
    check(len(found)==1,'NOT_FOUND','备份编号不可用。')
    p,m=found[0]
    directory(p);work=directory(m['folder'])
    summary=dict(id=p.name,folder=work,files=[r['name'] for r in m['files']])
    before=[]
    for row in m['files']:
        sha=digest(swap.safe_file(work,row['name']))
        check(sha in (row['new'],row['old']) and valid_copy(p/'原片'/row['name'],row['old']),
              'FILE_CHANGED','备份或工作文件已变化，停止还原。')
        before.append(sha)
    summary['plan_id']=approve(a,[m,before])
    if a.apply:
        require_idle()
        swap.restore(p,m)
        check(all(digest(work/r['name'])==r['old'] for r in m['files']),'CHECK_FAILED','备份还原核对不通过。')
    return summary
