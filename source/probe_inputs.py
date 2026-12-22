"""Discover candidates for an isolated timeline. Add only media verified by Jianying."""
from collections import defaultdict
from pathlib import Path
import re,os,uuid
import project_index as pi
from split_sources import enhanced
from verify_media import digest,require,plain
from pair_recovery import stable_digest,usable
from swap import backup_file
from contextlib import contextmanager

@contextmanager
def early_reads(session):
    # Some decoders release the last clip before the render service starts.
    # A blank, owned one-tab copy has no other imported media to thumbnail.
    import threading
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    from render_evidence import pids
    req=pi.plain_json(session.job/'split.json')
    if req.get('mode')!='keep' or not req.get('candidates'):
        yield
        return
    paths=[Path(v) for v in req['candidates']]
    require(len(paths)<=2048 and all(p.is_absolute() and len(p.drive)==2 and p.suffix.lower()=='.mp4'
        and p.resolve()==p and plain(p) for p in paths),'待核验的本地路径已变化。')
    end=threading.Event()
    hits=session.observed_sources=Counter()
    # A small hot set keeps short-lived decoder opens observable even in
    # long series. configure() still checks all paths including shared clips.
    import timeline_catalog as tc
    tabs=tc.ordered(session.folder)
    labels=tc.labels(tabs[0]['name']) if len(tabs)==1 else ()
    fast=[i for i,p in enumerate(paths) if (m:=SERIES.match(p.name)) and int(m[2]) in labels]
    order=fast or list(range(len(paths)))
    def sample():
        with ThreadPoolExecutor(max_workers=min(8,len(order))) as pool:
            while not end.wait(.07):
                if not session.pid or not (session.folder/'.locked').is_file():continue
                todo=[i for i in order if hits[i]<4]
                if not todo:break
                for i,owners in zip(todo,pool.map(pids,(paths[i] for i in todo))):
                    if session.pid in owners:hits[i]+=1
    thread=threading.Thread(target=sample,daemon=True)
    thread.start()
    try:yield
    finally:
        end.set();thread.join(12)
        require(not thread.is_alive(),'核验读取未结束，本条时间线已停止。')

SERIES=re.compile(r'^(.{2,140}[-_ ])第\s*(\d{1,4})\s*(?:补镜)?集(?=[-_ ])')

def neighbors(folder,rows):
    """No recursive scans. Require multiple known clips from the exact show and directory."""
    import timeline_catalog as tc
    episodes={n for t in tc.ordered(folder) for n in tc.labels(t.get('name',''))}
    roots=defaultdict(set)
    names=set()
    for r in rows:
        names.add(r.name.casefold())
        if r.obj.get('_evidence')!='unavailable' or not r.obj.get('found') or r.obj.get('blocked'):continue
        p=Path(r.obj['found'])
        m=SERIES.match(r.name)
        if not m or p.name!=r.name or int(m[2]) not in episodes or len(p.drive)!=2 or not p.is_absolute():continue
        if p.is_relative_to(folder) or p.is_relative_to(pi.HOME) or p.is_relative_to(pi.BASIC):continue
        if not usable(p) or p.resolve()!=p or enhanced(p):continue
        roots[p.parent,m[1]].add(r.name)
    found=defaultdict(set)
    for (parent,prefix),known in roots.items():
        if len(known)<2 or any((a/pi.HERE).exists() or (a/'draft_content.json').exists() for a in (parent,*parent.parents)):continue
        try:
            for p in parent.glob('*.mp4'):
                if not p.name.startswith(prefix) or p.name.casefold() in names:continue
                m=SERIES.match(p.name)
                if m and m[1]==prefix and int(m[2]) in episodes and not enhanced(p) and usable(p) and p.resolve()==p:
                    found[p.name.casefold()].add(p)
        except OSError:continue
    return {p for paths in found.values() if len(paths)==1 for p in paths}

def archive_observed(project,folder,ep,ver,used,prior,*,native=False):
    """Add only paths observed on the isolated timeline. No write to draft or originals."""
    if not used:return 0
    import actual_refs as ar
    index=project/pi.HERE
    require(plain(index) and index.resolve()==index,'映序清单路径不安全。')
    before=digest(index)
    data=pi.plain_json(index)
    require(str(folder) in data['projects'] and any(t['handle']==ep and Path(t['project'])==folder
            for t in data['timeline_catalog']['tabs']),'清单已更换，未补录。')
    known={r['name'].casefold():r for r in data['rows']}
    added=[];receipts=[]
    for p in sorted(used):
        require(prior.get(p) and ar.file_state(p)==prior[p] and plain(p) and p.resolve()==p,'剪映正在使用的素材已变化。')
        sha=stable_digest(p)[0]
        rec=known.get(p.name.casefold())
        if rec:
            require(rec['archive']==sha and p in ar.possible(folder,rec),'同名文件有冲突，未自动加入。')
        else:
            number=int(SERIES.match(p.name)[2])
            root=pi.group(project,number)
            for directory in (root,pi.group(project,number,True)):
                directory.mkdir(exist_ok=True)
                require(pi.entry(directory) and directory.resolve()==directory,'整理目录已重定向。')
            dst=root/p.name
            if not os.path.lexists(dst):
                tmp=root/('.probe-'+uuid.uuid4().hex+'.part')
                try:
                    backup_file(p,tmp,sha)
                    require(not os.path.lexists(dst),'归档文件已存在。')
                    os.rename(tmp,dst)
                finally:tmp.unlink(missing_ok=True)
            require(plain(dst) and digest(dst)==sha,'原片归档冲突。')
            rec=dict(name=p.name,ep=number,source_projects=[str(folder)],target='',paths=[],found=str(p),
                     hd='',archive=sha,note='剪映核验时确认使用',blocked=False,source_candidates=[str(p)],
                     enhanced_candidates=[],discovery='核验时补录')
            added.append(rec)
        receipts.append((dict(rec,ep=ep),p))
    require(ar.version(folder,ar.line_for(folder,ep))==ver and all(ar.file_state(p)==prior[p] for p in used),
            '核验期间工程或素材已变化。')
    if added:
        snapshot=project/('.index-before-probe-'+before+'.json')
        if not os.path.lexists(snapshot):backup_file(index,snapshot,before)
        require(plain(snapshot) and digest(snapshot)==before and digest(index)==before,'清单已更新，请重新核验。')
        data['rows'].extend(added)
        pi.save_meta(index,data)
    for row,path in receipts:ar.store(folder,row,ver,path,ar.possible(folder,row),native=native)
    return len(receipts)

def native_once(folder,line,before,candidates,notify,stop):
    import draft_render as dr,preview_copy as pc,split_native as sn,timeline_split as sp
    def build(src,selected,stage,temp,token,report):
        part=sp.Part(src,selected,temp.name,sp.number(selected['name']),mode='keep')
        part.markers=sp.evidence(src,selected['id'])
        part.seal()
        return sp.write_line(part,stage,temp)
    with pc.snapshot(folder,line,before,notify,stop,builder=build) as tmp:
        require(not sn.media_ids(tmp) and not sp.media_inputs(tmp),'核验副本必须从空素材库开始。')
        ids,seen=sn.run(tmp,notify,stop,'keep',candidates=sorted(candidates))
        files=sp.media_inputs(tmp)
        require(len(ids)==len(set(ids)) and not files and set(ids)==set(sn.media_ids(tmp)) and
                len(sp.active_lines(tmp))==1,'剪映实际登记的素材数与时间线不一致。')
        dr.confirm_line(tmp,line)
        if not ids:
            owner=pi.plain_json(tmp/pc.MARKER)
            records=[r for r in pi.plain_json(sp.ROOT_META).get('all_draft_store',[]) if
                     r.get('draft_id')==owner['id'] and Path(r.get('draft_fold_path',''))==tmp and r.get('draft_name')==tmp.name]
            require(len(records)==1 and records[0].get('tm_duration')==0 and not seen,
                    '剪映未返回素材清单，暂无法确认是否为空。')
            notify('本条时间线在剪映中时长为零，没有素材。')
            return 0,set()
        notify(f'剪映使用 {len(ids)} 项素材，已核验 {len(seen)} 个原片路径')
        return len(ids),seen

def native(folder,line,before,candidates,notify,stop):
    import draft_render as dr
    count,seen=native_once(folder,line,before,candidates,notify,stop)
    if len(seen)<count and not stop.is_set():
        require(not dr.jy_running() and dr.revision(folder)==before,'剪映正在使用或源工程已改变。')
        notify('部分片段打开时间很短，正在用新的单时间线副本复核')
        n,again=native_once(folder,line,before,candidates,notify,stop)
        require(n==count,'两次核验的素材数量不一致。')
        seen=seen|again
    require(len(seen)==count,f'剪映登记 {count} 项，确认 {len(seen)} 个原片路径。请检查音频、离线素材或其他来源。')
    return seen
