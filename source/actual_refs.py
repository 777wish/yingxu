"""Match a clip to an actual track path or the writer of an isolated preview.
A filename, catalog import, preview thumbnail, or duplicate hash is never a render receipt.
"""
from pathlib import Path
import os,json,hashlib,uuid,re
import project_index as pi
from draft_links import timelines
from verify_media import plain,require,stamp,digest
from pair_recovery import usable,stable_digest

ROOT=Path(os.environ['LOCALAPPDATA'])/'ShuoConform'/'引用核验'
if os.getenv('JY_UI_TEST'):ROOT=Path(os.environ['JY_UI_TEST']).parent/'引用核验'

def key(*v):
    return hashlib.sha256(json.dumps(v,default=str,sort_keys=True).encode()).hexdigest()

def line_for(folder,ep):
    import timeline_catalog as tc
    if tc.bound(ep):return tc.find(folder,ep)
    lines=timelines(folder)
    matches=[i for i,n,_ in lines if n==ep]
    if len(lines)==1 and not lines[0][1]:matches=[lines[0][0]]
    require(not lines or len(matches)==1,'工程中未找到唯一对应的分集时间线。')
    line=matches[0] if matches else ''
    require(not line or (Path(line).name==line and line not in ('.','..')),'时间线编号异常。')
    return line

def document(folder,line):
    return (folder/'Timelines'/line if line else folder)/'draft_content.json'

def version(folder,line):
    p=document(folder,line)
    require(usable(p),'无法读取选中时间线，未执行替换。')
    return key(folder,folder.stat().st_ino,line,digest(p),*(digest(folder/n) if plain(folder/n) else ''
             for n in ['draft_meta_info.json','draft_agency_config.json','key_value.json']))

def tracked(folder,line):
    import timeline_catalog as tc
    doc=pi.plain_json(document(folder,line))
    if not isinstance(doc,dict) or not isinstance(doc.get('tracks'),list):return None
    try:
        videos=doc.get('materials',{}).get('videos',[])
        media={m['id']:m.get('path') for m in videos}
        if len(media)!=len(videos):return None
        paths=set()
        for track in doc['tracks']:
            if track.get('type')!='video' or track.get('visible') is False:continue
            for seg in track['segments']:
                if seg.get('visible') is False:continue
                value=media[seg['material_id']]
                if not value:return None
                precise=tc.exact(folder,value)
                if precise:
                    paths.add(precise)
                    continue
                value=re.sub(r'^##_draftpath_placeholder_[^/\\]*?_##[/\\]','',value,flags=re.I)
                p=Path(value)
                if '..' in p.parts:return None
                if not p.is_absolute():
                    if not p.parts or p.parts[0].casefold()!='resources':return None
                    p=folder/p
                paths.add(p)
        return paths
    except (KeyError,AttributeError,TypeError):return None

def needed(folder,row):
    if not folder:return False
    if any(k in row for k in ('found','paths','source_candidates','download_aliases')):return True
    if plain(folder/'draft_meta_info.json'):return True
    try:return tracked(folder,line_for(folder,row['ep'])) is not None
    except (ValueError,OSError):return True

def possible(folder,row):
    # Never search the disk by name to select a write target.
    opts=[row.get('found'),row.get('_index_target',row.get('target'))]
    for k in ('paths','source_candidates','download_aliases'):
        opts.extend(row.get(k) or [])
    paths={Path(s) for s in opts if isinstance(s,str) and s}
    root=pi.local_media(folder)
    if root:
        for ref in row.get('local_copies',[]):
            name=ref['file']
            if Path(name).name==name and (Path(ref['project'])==folder or plain(root/name)):
                paths.add(root/name)
        if Path(row['name']).name==row['name'] and plain(root/row['name']):paths.add(root/row['name'])
    return {p for p in paths if p.suffix.lower()=='.mp4' and p.is_absolute() and len(p.drive)==2 and '..' not in p.parts}

def record_path(folder,row):
    return ROOT/key(str(folder).casefold())/(key(row['ep'],row['name'],row['archive'])+'.json')

def preview_inputs(folder):
    # Each confirmed external swap or subsequent restore must invalidate cached
    # renders. Include current stamps, not only the path recorded at import.
    directory=ROOT/key(str(folder).casefold())
    parts=[]
    if pi.entry(directory) and directory.resolve()==directory:
        for receipt in sorted(directory.glob('*.json')):
            data=pi.plain_json(receipt)
            if not isinstance(data,dict) or not isinstance(data.get('path'),str):continue
            p=Path(data['path'])
            if p.is_absolute() and len(p.drive)==2 and p.suffix.lower()=='.mp4':
                try:parts.append((str(p),file_state(p)))
                except OSError:parts.append((str(p),None))
    return key(parts).encode() if parts else b''

def file_state(p):
    return list(stamp(p)) if usable(p) else None

def store(folder,row,ver,path,candidates):
    dst=record_path(folder,row)
    dst.parent.mkdir(exist_ok=True,parents=True)
    data=dict(version=ver,path=str(path),files={str(p):file_state(p) for p in candidates})
    tmp=dst.with_suffix('.'+uuid.uuid4().hex+'.part')
    tmp.write_text(json.dumps(data),encoding='utf-8')
    os.replace(tmp,dst)

def lookup(folder,row,*,line=None,active=...,ver=None):
    if line is None:line=line_for(folder,row['ep'])
    if '_line' in row:
        import timeline_catalog as tc
        tc.confirm(folder,row)
        if row['_evidence']!='live':active=None
    if active is ...:active=tracked(folder,line)
    options=possible(folder,row)
    if active is not None:
        hits=({Path(row['_asset'])}&active if '_line' in row else
              {p for p in active if p in options or p.name.casefold()==row['name'].casefold()})
        require(len(hits)==1,'轨道引用不唯一，未自动替换。' if hits else '本集可读轨道未引用此素材。')
        target=next(iter(hits))
        mode='轨道'
    else:
        data=pi.plain_json(record_path(folder,row))
        if not isinstance(data,dict) or not data.get('path'):return None
        if ver is None:ver=version(folder,line)
        if data.get('version')!=ver:return None
        target=Path(data['path'])
        if target not in options or data.get('files')!={str(p):file_state(p) for p in options}:return None
        mode='导出'
    require(usable(target),'剪映引用的原片缺失或路径重定向。')
    inside=target.parent==pi.local_media(folder)
    require(inside or not (target.parent.name.casefold()=='local' and target.parent.parent.name.casefold()=='resources'),
            '引用其他草稿的内部文件，未自动替换。')
    return mode+('副本' if inside else '外链'),target,ver or version(folder,line)

def confirmed(folder,row,hd):
    result=lookup(folder,row)
    if not result:return False
    p=result[1]
    return p!=hd and plain(hd) and p.stat().st_size==hd.stat().st_size and stable_digest(p)[0]==stable_digest(hd)[0]

def refresh_after(folder,row,path,ver):
    if not folder:return
    line=line_for(folder,row['ep'])
    require(version(folder,line)==ver,'写入期间时间线已变化，请重新核验。')
    if tracked(folder,line) is None:
        require(path in possible(folder,row),'原片记录已变动。')
    store(folder,row,ver,path,possible(folder,row))
    evidence=lookup(folder,row)
    require(evidence and evidence[1]==path,'实际引用路径已变化，请核对备份。')

def probe(folder,ep,rows,notify,stop):
    import draft_render as dr,preview_copy as pc
    from render_evidence import Observation
    line=line_for(folder,ep)
    require(line,'找不到独立时间线，无法核验剪映引用。')
    ver=version(folder,line)
    require(tracked(folder,line) is None,'时间线已可读取，请重新核对。')
    before=dr.revision(folder)
    raw={r.name:possible(folder,r.obj) for r in rows}
    candidates=set().union(*raw.values())
    prior={p:file_state(p) for p in candidates}
    require(any(prior.values()),'未找到可核验的本地文件，请先重新搜索素材。')
    require(not dr.jy_running(),'请保存并退出剪映，再核验实际引用。')
    require(dr.find_exe(),'未找到本机剪映。')
    with pc.snapshot(folder,line,before,notify,stop) as draft:
        paths={p:p for p in candidates if prior[p]}
        for p in list(paths):
            if p.is_relative_to(folder) and p.relative_to(folder).parts[0].casefold() in ('resources','materials','media'):
                temp=draft/p.relative_to(folder)
                require(usable(temp) and digest(temp)==digest(p),'副本素材发生变化。')
                paths[temp]=p
        observed=Observation(paths)
        result,_=dr.export_saved(draft,notify,stop,dr.CACHE,dr.revision(draft),line,observe=observed)
        used=observed.proven(result)
        from jy_local_export import checkmovie
        checkmovie(result)
        dr.confirm_line(draft,line)
        # The probe is disposable. Never clean up an arbitrary prior output.
        dr.release_stage(result,stamp(result))
    require(not stop.is_set() and dr.revision(folder)==before and version(folder,line)==ver and
            prior=={p:file_state(p) for p in candidates},'工程或素材已变化，请重新核验。')
    count=0
    for r in rows:
        hits=raw[r.name]&used
        if len(hits)!=1:continue
        path=next(iter(hits))
        match=stable_digest(path)[0]
        if match!=r.obj.get('archive') and not (r.b and plain(r.b) and match==stable_digest(r.b)[0]):continue
        store(folder,r.obj,ver,path,raw[r.name])
        count+=1
    return count

def needs_probe(folder,ep,rows):
    line=line_for(folder,ep)
    if not line or tracked(folder,line) is not None:return []
    ver=version(folder,line)
    return [r for r in rows if not r.obj.get('blocked') and r.obj.get('archive') and 
            not r.obj.get('other_version') and not lookup(folder,r.obj,line=line,active=None,ver=ver)]
