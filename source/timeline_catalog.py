"""A timeline is a saved Jianying tab, independent of episode numbers and archive filenames."""
from pathlib import Path
from collections import Counter,defaultdict
import hashlib,re,os,json
import project_index as pi
from verify_media import plain,EXT,require
from media_search import original_path,GUID
from split_sources import enhanced
from scan_fast import once,ordered_map,reading

BASE=1<<29
def token(v):return hashlib.sha256(str(v).encode('utf8')).hexdigest()
def bound(e):return isinstance(e,int) and e>=BASE
def root_key(folder):
    s=folder.stat()
    return f'{s.st_dev}:{s.st_ino}' if s.st_ino else str(folder).casefold()
def handle(folder,tid):
    # Only an in-memory Qt handle. Always check against the complete tuple before writing.
    return BASE+int(token((root_key(folder),tid.casefold()))[:7],16)

def labels(name):
    name=str(name or '').strip()
    return list(pi.combined(name) or ([pi.timeline_number(name)] if pi.timeline_number(name) else ()))

@once
def ordered(root):
    top=root/'Timelines'
    if not pi.entry(top) or top.resolve()!=top:return []
    data=pi.plain_json(top/'project.json')
    if not isinstance(data,dict) or not isinstance(data.get('timelines'),list):return []
    live={}
    for t in data['timelines']:
        if not isinstance(t,dict) or t.get('is_marked_delete'):continue
        tid=str(t.get('id',''))
        if not re.fullmatch(r'[\w-]{1,135}',tid) or Path(tid).is_reserved():continue
        require(tid.casefold() not in live,'时间线编号有重复，已停止识别该工程')
        live[tid.casefold()]=t
    out=[]
    layout=pi.plain_json(root/'timeline_layout.json')
    try:
        docks=sorted(layout['dockItems'],key=lambda a:int(a.get('dockIndex',0)))
        ids=[str(v).casefold() for dock in docks if isinstance(dock.get('timelineIds'),list) for v in dock['timelineIds']]
    except (AttributeError,KeyError,TypeError,ValueError):ids=[]
    for tid in ids:
        if tid in live:out.append(live.pop(tid))
    return out+list(live.values())

@once
def find(root,e):
    if not bound(e):return None
    lines=[t['id'].casefold() for t in ordered(root) if handle(root,t['id'])==e]
    if not (root/'Timelines').exists() and handle(root,'')==e:lines.append('')
    require(len(lines)==1,'时间线身份已变化，已停止操作，请重新搜索。')
    return lines[0]

def ids(doc,tid,strict=False):
    if not isinstance(doc,dict) or not isinstance(doc.get('tracks'),list) or not isinstance(doc.get('materials'),dict):return
    if tid and (strict or doc.get('id')) and str(doc.get('id','')).casefold()!=tid.casefold():return
    try:
        values=[s.get('id') for t in doc['tracks'] for s in t.get('segments',[])]
        if any(not isinstance(v,str) or not v for v in values) or len(values)!=len(set(values)):return
        return set(values)
    except (TypeError,AttributeError):return

@once
def verified_document(root,tid):
    base=root/'Timelines'/tid if tid else root
    if not pi.entry(base) or base.resolve()!=base:return {},'unavailable',set()
    def read(rel):
        f=base/rel
        return pi.plain_json(f) if plain(f) and f.resolve()==f else {}
    doc=read('draft_content.json')
    if ids(doc,tid) is not None:return doc,'live',set()
    if not tid:return {},'unavailable',set()
    mapping=read('common_attachment/attachment_id_mapping.json')
    try:
        mapped=[v['uuid'] for v in mapping['id_mapping']['mapping']]
        if not mapped or not all(isinstance(v,str) and v for v in mapped) or len(set(mapped))!=len(mapped):return {},'unavailable',set()
    except (TypeError,KeyError):return {},'unavailable',set()
    # Never promote a snapshot to a live reference, even if all IDs agree.
    wanted=set(mapped)
    for n in ('template.json.bak','draft_content.json.bak','template.tmp','template-2.tmp'):
        bak=read(n)
        if ids(bak,tid,True)==wanted:return bak,'backup',wanted
    return {},'unavailable',wanted

def exact(root,raw):
    p=original_path(root,raw)
    if not p and isinstance(raw,str) and raw.replace('\\','/').casefold().startswith(('materials/video/','materials/audio/','media/')):
        if any(c in raw for c in ':\0\r\n') or '..' in Path(raw).parts:return
        p=root/raw
    if p and (p.suffix.lower() not in EXT or '..' in p.parts or p.resolve()!=p):return
    return p

def clips(folder,doc):
    indexed=defaultdict(list)
    for v in doc['materials'].get('videos') or []:
        if isinstance(v,dict) and v.get('id'):indexed[v['id']].append(v)
    seq=[];errors=[]
    for j,tr in enumerate(doc['tracks']):
        if tr.get('type')!='video':continue
        for i,seg in enumerate(tr.get('segments',[])):
            mid=seg.get('material_id')
            entries=indexed.get(mid,[])
            if len(entries)!=1:errors.append('素材编号缺失或重复');continue
            v=entries[0]
            if v.get('type') in ('photo','image','still'):continue
            raw=v.get('path')
            try:p=exact(folder,raw)
            except (OSError,ValueError,RuntimeError):p=None
            if not p:
                errors.append('素材路径不可用');continue
            if enhanced(p):errors.append('增强素材未作为原片');continue
            name=v.get('material_name') or p.name
            if not isinstance(name,str) or Path(name).name!=name or any(c in name for c in ':\r\n\0') or Path(name).suffix.lower()!=p.suffix.lower():name=p.name
            try:
                start=int((seg.get('target_timerange') or {}).get('start') or 0)
                metrics=[int(v.get(k) or 0) for k in ('width','height','duration')]
            except (TypeError,ValueError,OverflowError):
                errors.append('片段时间或尺寸异常');continue
            seq.append(dict(order=[start,j,i],seg=seg['id'],mid=mid,visible=tr.get('visible') is not False and seg.get('visible') is not False,
                            path=str(p),display=name,metrics=metrics))
    return sorted(seq,key=lambda r:r['order']),errors

def scan(root):
    timeline=ordered(root)
    if not timeline and not (root/'Timelines').exists() and ids(pi.plain_json(root/'draft_content.json'),'') is not None:
        timeline=[dict(id='',name=root.name)]
    lookup=pi.plain_json(root/'key_value.json')
    if not isinstance(lookup,dict):lookup={}
    def inspect_line(line):
        tid=line['id']
        title=str(line.get('name') or '未命名时间线')
        nums=labels(title) if tid else ([pi.episode(title)] if pi.episode(title) and not re.search(r'\d\s*[-至~]\s*\d+\s*集',title) else [])
        tab=dict(project=str(root),line=tid,handle=handle(root,tid),title=title,episodes=nums,refs=[],hints=[],errors=[])
        try:
            doc,state,segments=verified_document(root,tid)
            if doc:tab['refs'],tab['errors']=clips(root,doc)
            else:
                for sid,v in lookup.items():
                    if not isinstance(v,dict):continue
                    if sid not in segments and v.get('segmentId') not in segments:continue
                    n=v.get('materialName')
                    if isinstance(n,str) and Path(n).name==n and Path(n).suffix.lower() in EXT and n not in tab['hints']:tab['hints'].append(n)
            tab['state']=state
        except (OSError,KeyError,TypeError,AttributeError,ValueError,RuntimeError):
            tab.update(state='unavailable',errors=['无法核对时间线结构'])
        return tab
    yield from ordered_map(inspect_line,timeline)

def discover(projects,selected,prior,raw,origins,numbers,searcher):
    tabs=[];seen=set()
    for folder in projects:
        try:part=list(scan(folder))
        except (ValueError,OSError):part=[]
        if not part:return [] # mixed legacy sources retain their existing flow
        for tab in part:
            require(tab['handle'] not in seen,'时间线身份冲突，未合并任何标签。')
            seen.add(tab['handle'])
        tabs.extend(part)
    aliases={};occupied={}
    for n,r in prior.items():
        if r.get('asset_path'):aliases[Path(r['asset_path'])]=n;occupied[n.casefold()]=Path(r['asset_path'])
    for tab in tabs:
        folder=Path(tab['project'])
        for ref in tab['refs']:
            p=Path(ref['path'])
            name=aliases.get(p)
            if not name:
                title=ref['display']
                if title in prior and not prior[title].get('asset_path'):
                    row=prior[title]
                    prior_paths={Path(v) for v in [row.get('found'),*row.get('paths',[])] if v}
                    if prior_paths and p not in prior_paths:occupied.setdefault(title.casefold(),next(iter(prior_paths)))
                name=title
                if name.casefold() in occupied and occupied[name.casefold()]!=p:
                    name=Path(title).stem[:125]+'__'+token(str(p).casefold())[:10]+p.suffix
                require(occupied.get(name.casefold(),p)==p,'同名素材标识冲突，已阻止合并。')
                occupied[name.casefold()]=p;aliases[p]=name
            ref['name']=name
            if selected and not selected.intersection(tab['episodes']):continue
            raw[name].add(p);origins[name].add(str(folder))
            searcher.paths[folder,name.casefold()].add(p)
            numbers.setdefault(name,pi.episode(name) or (tab['episodes'][0] if len(tab['episodes'])==1 else 0))
    searcher.asset_paths={n:str(p) for p,n in aliases.items()}
    return tabs

def supplement(searcher,packed,tabs,raw,origins,prior,numbers):
    # Opaque GUID copies remain probe candidates. They are never assigned by folder order.
    known={Path(c['project'])/'Resources'/'local'/c['file'] for v in packed.verified.values() for c in v['copies']}
    known.update(Path(r['path']) for t in tabs for r in t['refs'])
    roots={Path(t['project']) for t in tabs if t['state']=='unavailable'}
    for p in sorted(searcher.unknown-known):
        root=p.parents[2]
        if root not in roots:continue
        name=p.name
        if name in raw and p not in raw[name] and raw[name]:continue
        raw[name].add(p);origins[name].add(str(root));numbers[name]=0
        searcher.local[name].add(p)
        searcher.asset_paths[name]=str(p)

def metrics(file, expected):
    if not any(expected) or not plain(file):return ''
    try:
        import av
        with av.open(str(file),options={'protocol_whitelist':'file'}) as c:
            s=c.streams.video[0];v=s.codec_context
            duration=float(s.duration*s.time_base) if s.duration and s.time_base else (c.duration or 0)/1e6
            w,h,d=expected
            if w and h and sorted([v.width,v.height])!=sorted([w,h]):return '分辨率与时间线记录不符'
            if d and duration and abs(d/1e6-duration)>.13:return '时长与时间线记录不符'
    except (ValueError,OSError,IndexError,RuntimeError):return '视频不可读'
    return ''

def attach(meta,tabs,searcher,out):
    rows={r['name']:r for r in meta['rows']}
    for n,r in rows.items():
        if n in searcher.asset_paths:r['asset_path']=searcher.asset_paths[n]
    cache={}
    for tab in tabs:
        for ref in tab['refs']:
            n=ref['name'];r=rows.get(n)
            if not r or not r.get('archive'):continue
            k=n,tuple(ref['metrics'])
            if k not in cache:cache[k]=metrics(pi.group(out,r['ep'])/n,k[1])
            if cache[k]:ref['warning']=cache[k]
    meta['timeline_catalog']={'schema':1,'tabs':tabs}

def contexts(data):
    from draft_links import Context,Reference
    refs=tuple(Reference(Path(p),'整理来源',offline=not Path(p).is_dir()) for p in data['projects'])
    views={None:Context('{title}' if len(refs)==1 else f'{len(refs)} 个来源工程',refs,False,refs[0].folder if len(refs)==1 else None)}
    for tab in data['_tabs'].values():
        folder=Path(tab['project'])
        ref=Reference(folder,'整理来源','时间线 '+tab['title'],not folder.is_dir())
        views[tab['handle']]=Context('{title}',(ref,),ref.offline,folder)
    return views

@reading
def project(data,*,receipts=False,history_root=None):
    cat=data.get('timeline_catalog',{})
    if cat.get('schema')!=1 or not cat.get('tabs'):return data
    if history_root and all(t['state']=='unavailable' for t in cat['tabs']):
        from split_lineage import replacement_inventory
        data=replacement_inventory(history_root,data)
    from actual_refs import lookup
    requested=pi.epset(data.get('eps',''))
    tabs={};output=[]
    byname={r['name']:r for r in data['rows']}
    owners=defaultdict(set)
    for t in cat['tabs']:
        for ref in t['refs']:owners[Path(ref['path'])].add(t['handle'])
    for value in data['projects']:
        root=Path(value)
        subset=[t for t in cat['tabs'] if Path(t['project'])==root]
        if not subset:continue
        order={t['id'].casefold():(j,t.get('name')) for j,t in enumerate(ordered(root))} if root.is_dir() else {}
        subset.sort(key=lambda t:order.get(t['line'].casefold(),(len(order),''))[0])
        related=[r for r in byname.values() if value in r.get('source_projects',())]
        for t in subset:
            tab=dict(t)
            if tab['line'] and order:
                title=order.get(tab['line'].casefold(),(0,''))[1]
                if title:tab.update(title=title,episodes=labels(title))
            if requested and not requested.intersection(tab['episodes']):continue
            tid=tab['line'].casefold();e=tab['handle']
            require(e not in tabs,'时间线标识重复，请重新整理。')
            tabs[e]=tab
            tab['_candidates']=0
            grouped=defaultdict(list)
            for ref in t['refs']:
                if ref['visible']:grouped[ref['name']].append(ref)
            hidden={r['name'] for r in t['refs'] if not r['visible']}
            if tab['state']=='unavailable':
                for r in related:
                    if r.get('_copy_confirmed') and r['ep'] not in tab['episodes'] and r['name'] not in t['hints']:continue
                    if r['name'] not in hidden:grouped[r['name']]
            first=len(output)
            for n,refs in grouped.items():
                base=byname.get(n)
                if not base:continue
                path=Path(refs[0]['path']) if refs else None
                r=dict(base,ep=e,_store_ep=base['ep'],_line=tid,_tab_title=tab['title'],_evidence=tab['state'],
                       _source=value,_segments=[(ref['seg'],ref['mid']) for ref in refs],
                       _owners=sorted(owners[path]) if path else [],_asset=str(path or ''),
                       _index_target=base.get('target',''),target='')
                title=refs[0]['display'] if refs else n
                if GUID.fullmatch(Path(title).stem):
                    title='工程副本 '+Path(title).stem[-7:]+Path(title).suffix
                elif path and title!=n:title=Path(title).stem+' · '+path.parent.name+Path(title).suffix
                r['_display']=title
                if path:r['note']=tab['title']+' · '+str(path)+'\n'+r.get('note','')
                reason=next((v['warning'] for v in refs if v.get('warning')),'')
                if reason:r.update(blocked=True,note=reason,_warning=reason)
                if path and tab['state']=='live' and plain(path) and not reason:
                    r['target']=str(path)
                if tab['state']!='live':
                    result=None
                    from actual_refs import record_path
                    if receipts and r.get('archive') and not r.get('blocked') and root.is_dir() and plain(record_path(root,r)):
                        try:result=lookup(root,r)
                        except (OSError,ValueError):pass
                    if result:
                        r.update(target=str(result[1]),_proven=True,note='剪映实际读取已核实')
                    elif not refs and n not in t['hints'] and not (base['ep'] and base['ep'] in tab['episodes']
                            and sum(base['ep'] in u['episodes'] for u in subset)==1):
                        r['_pool']=True
                        tab['_candidates']+=1
                    elif not r.get('_copy_confirmed'):r['note']='待核验实际引用 · '+r.get('note','')
                output.append(r)
            if receipts and tab['state']=='unavailable' and root.is_dir():
                from actual_refs import proven_scope
                group=output[first:]
                used=proven_scope(root,e,group)
                if used is not None:
                    tab['_complete']=True
                    tab['_empty']=not used
                    tab['_candidates']=0
                    for r in group:
                        if not r.get('_proven'):r['_pool']=True
    if not tabs:return data
    return dict(data,rows=output,_tabs=tabs)

def display(m,e):
    t=(getattr(m,'meta',None) or {}).get('_tabs',{}).get(e)
    return t['title'] if t else '全部素材' if e is None else (f'第 {e} 集' if e else '未识别集数')

def distinct(rows):
    seen=set()
    for r in rows:
        k=(r.a if bound(r.ep) else r.uid)
        if k not in seen:
            seen.add(k);yield r

@once
def _live_clips(root,line):
    doc,state,_=verified_document(root,line)
    return state,clips(root,doc)[0] if state=='live' else ()

def confirm(root,row):
    """Re-read a live reference before payment and at commit. Never promote a backup."""
    line=find(root,row['ep'])
    require(line==row['_line'] and Path(row['_source'])==root,'工程或时间线已变化')
    state,values=_live_clips(root,line)
    if state!='live':
        require(row['_evidence']!='live','工程已变化，请重新读取引用。')
        return
    require(row['_evidence']=='live','时间线已更新，请重新搜索。')
    got={(v['seg'],v['mid']) for v in values if v['visible'] and Path(v['path'])==Path(row['_asset'])}
    require(got and got==set(row['_segments']),'当前时间线引用发生变化，已跳过。')

def check_shared(data,row,job,path):
    from actual_refs import lookup
    chosen=set(job.timeline_scope or (job.ep,))
    owners=set(row.get('_owners',()))
    # Detect new references created after the original scan, including unselected tabs.
    for folder in {Path(p) for p in data['projects']}:
        for t in ordered(folder):
            e=handle(folder,t['id'])
            if e in owners or e==job.ep:continue
            base=folder/'Timelines'/t['id']
            if not pi.entry(base) or base.resolve()!=base:continue
            from actual_refs import tracked
            live=tracked(folder,t['id'])
            if live and path in live:owners.add(e)
    for other in data['rows']:
        if other['ep']==job.ep:continue
        if other.get('_asset') and Path(other['_asset'])==path:
            owners.add(other['ep'])
        elif other.get('_evidence')!='live' and other['name']==row['name']:
            try:hit=lookup(Path(other['_source']),other)
            except (OSError,ValueError):hit=None
            if hit and hit[1]==path:owners.add(other['ep'])
    require(owners<=chosen,'其他未选时间线也引用这份文件，已跳过替换。可选择只保存高清。')
    for e in owners-{job.ep}:
        other=next((v for v in data['rows'] if v['ep']==e and v['name']==row['name']),None)
        require(other and not other.get('blocked'),'共用素材包含隐藏或异常引用，已跳过。')
        hit=lookup(Path(other['_source']),other)
        require(hit and hit[1]==path,'其他时间线的共用文件引用已变化，已跳过。')
