"""Match a clip to an actual track path or the writer of an isolated preview.
A filename, catalog import, preview thumbnail, or duplicate hash is never a render receipt.
"""
from pathlib import Path
import os,json,hashlib,uuid,re
import project_index as pi
from draft_links import timelines
from verify_media import plain,require,stamp,digest
from pair_recovery import usable,stable_digest
from scan_fast import once,reading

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

@once
def version(folder,line):
    p=document(folder,line)
    require(usable(p),'无法读取选中时间线，未执行替换。')
    return key(folder,folder.stat().st_ino,line,digest(p),*(digest(folder/n) if plain(folder/n) else ''
             for n in ['draft_meta_info.json','draft_agency_config.json','key_value.json']))

@once
def map_stamp(folder,line):
    p=document(folder,line).parent/'common_attachment'/'attachment_id_mapping.json'
    return digest(p) if plain(p) else ''

@once
def dependency(folder,line):
    """Secondary signature for a previously witnessed, unchanged tab only.
    Unknown structures never attest to a path. The full version is still pinned
    during native discovery, plan confirmation, submission and final write.
    """
    if not line:return ''
    try:
        tab=document(folder,line)
        ids=tab.parent/'common_attachment'/'attachment_id_mapping.json'
        if not usable(tab) or not usable(ids):return ''
        mapping=pi.plain_json(ids)['id_mapping']['mapping']
        parts={r['uuid'] for r in mapping}
        if len(parts)!=len(mapping) or not all(isinstance(i,str) and i for i in parts):return ''
        lookup=pi.plain_json(folder/'key_value.json')
        if not isinstance(lookup,dict):return ''
        relevant={};covered=set();names=set()
        for k,v in lookup.items():
            if not isinstance(v,dict):continue
            sid=v.get('segmentId')
            if k not in parts and sid not in parts:continue
            relevant[k]=v
            covered.add(k if k in parts else sid)
            if not v.get('materialName'):return ''
            names.add(Path(v['materialName']).name.casefold())
        # A partial side index cannot rule out a changed link elsewhere.
        if covered!=parts:return ''
        deps=[folder,folder.stat().st_dev,folder.stat().st_ino,line,digest(tab),mapping,relevant]
        # Keep unstructured/import metadata in the signature. Never infer an
        # unchanged target from equal names or unchanged segment counts.
        meta=folder/'draft_meta_info.json'
        if plain(meta):
            info=pi.plain_json(meta)
            if isinstance(info,dict) and isinstance(info.get('draft_materials'),list):
                # Include unknown metadata. Ignore other media rows only when
                # names are explicit. Keep all local aliases and unknown rows.
                groups=[]
                for group in info['draft_materials']:
                    keep=[]
                    for v in group['value']:
                        path=v.get('file_Path') or v.get('file_path')
                        display=v.get('extra_info')
                        if (not path or not display or Path(path).name.casefold() in names or
                            Path(display).name.casefold() in names):keep.append(v)
                    groups.append(dict(group,value=keep))
                deps.append(dict(info,draft_materials=groups))
            else:deps.append(digest(meta))
        agency=folder/'draft_agency_config.json'
        if plain(agency):
            cfg=pi.plain_json(agency)
            entries=cfg.get('marterials') if isinstance(cfg,dict) else None
            if isinstance(entries,list) and all(isinstance(v,dict) and isinstance(v.get('source_path'),str) for v in entries):
                deps.extend(({k:v for k,v in cfg.items() if k!='marterials'},
                             [v for v in entries if Path(v['source_path']).name.casefold() in names]))
            else:deps.append(digest(agency))
        return key('observed-tab-6',*deps)
    except (OSError,TypeError,KeyError,ValueError,AttributeError):return ''

def matches(folder,line,data,ver):
    if 'map_stamp' in data and data['map_stamp']!=map_stamp(folder,line):return False
    if data.get('version')==ver:
        if 'tab' not in data:return True  # v5, strictly exact versions only
        return data['tab']==dependency(folder,line)
    prior=data.get('tab')
    return bool(prior and data.get('native') and prior==dependency(folder,line))

@once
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

def store(folder,row,ver,path,candidates,*,native=False):
    dst=record_path(folder,row)
    dst.parent.mkdir(exist_ok=True,parents=True)
    data=dict(version=ver,path=str(path),files={str(p):file_state(p) for p in candidates},native=native)
    if native:
        line=line_for(folder,row['ep'])
        data.update(tab=dependency(folder,line),map_stamp=map_stamp(folder,line))
    tmp=dst.with_suffix('.'+uuid.uuid4().hex+'.part')
    tmp.write_text(json.dumps(data),encoding='utf-8')
    os.replace(tmp,dst)

def lookup(folder,row,*,line=None,active=...,ver=None):
    if (active is None or '_line' in row and row.get('_evidence')!='live') and not plain(record_path(folder,row)):
        return None
    if line is None:line=line_for(folder,row['ep'])
    if '_line' in row:
        import timeline_catalog as tc
        tc.confirm(folder,row)
        if row['_evidence']!='live':active=None
    if active is ...:active=tracked(folder,line)
    if active is not None:
        options=possible(folder,row)
        hits=({Path(row['_asset'])}&active if '_line' in row else
              {p for p in active if p in options or p.name.casefold()==row['name'].casefold()})
        require(len(hits)==1,'轨道引用不唯一，未自动替换。' if hits else '本集可读轨道未引用此素材。')
        target=next(iter(hits))
        mode='轨道'
    else:
        data=pi.plain_json(record_path(folder,row))
        if not isinstance(data,dict) or not data.get('path'):return None
        if ver is None:ver=version(folder,line)
        if not matches(folder,line,data,ver):return None
        options=possible(folder,row)
        target=Path(data['path'])
        if target not in options or data.get('files')!={str(p):file_state(p) for p in options}:return None
        mode='剪映' if data.get('native') else '导出'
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
    previous=pi.plain_json(record_path(folder,row))
    native=bool(isinstance(previous,dict) and previous.get('native') and matches(folder,line,previous,ver))
    store(folder,row,ver,path,possible(folder,row),native=native)
    evidence=lookup(folder,row)
    require(evidence and evidence[1]==path,'实际引用路径已变化，请核对备份。')

def probe(folder,ep,rows,notify,stop,*,project=None):
    import draft_render as dr
    line=line_for(folder,ep)
    require(line,'找不到独立时间线，无法核验剪映引用。')
    ver=version(folder,line)
    require(tracked(folder,line) is None,'时间线已可读取，请重新核对。')
    before=dr.revision(folder)
    raw={r.name:possible(folder,r.obj) for r in rows}
    candidates=set().union(*raw.values())
    extra=set()
    opaque=project and any(r.obj.get('_evidence')=='unavailable' for r in rows)
    if opaque:
        from probe_inputs import neighbors
        extra=neighbors(folder,rows)-candidates
        candidates.update(extra)
    prior={p:file_state(p) for p in candidates}
    require(any(prior.values()),'未找到可核验的本地文件，请先重新搜索素材。')
    require(not dr.jy_running(),'请保存并退出剪映，再核验实际引用。')
    require(dr.find_exe(),'未找到本机剪映。')
    eligible={p for p in candidates if prior[p]}
    direct=bool(opaque and len(eligible)<=2048 and not any(
            p.is_relative_to(folder) for p in eligible) and not pi.local_media(folder))
    if direct:
        from probe_inputs import native
        used=native(folder,line,before,eligible,notify,stop)
    else:
        used=_export_probe(folder,line,before,eligible,notify,stop)
    require(not stop.is_set() and dr.revision(folder)==before and version(folder,line)==ver and
            prior=={p:file_state(p) for p in candidates},'工程或素材已变化，请重新核验。')
    count=0
    if extra & used:
        from probe_inputs import archive_observed
        count=archive_observed(project,folder,ep,ver,extra & used,prior,native=direct)
        notify('已补录剪映实际使用的原片 '+str(count)+' 条')
    for r in rows:
        hits=raw[r.name]&used
        if len(hits)!=1:continue
        path=next(iter(hits))
        match=stable_digest(path)[0]
        if match!=r.obj.get('archive') and not (r.b and plain(r.b) and match==stable_digest(r.b)[0]):continue
        store(folder,r.obj,ver,path,raw[r.name],native=direct)
        count+=1
    if direct:
        require(count==len(used),'已识别剪映路径，但有原片与本机归档不一致，请重新检查。')
        save_scope(folder,ep,ver,used)
    return count

def scope_record(folder,ep):
    return ROOT/key(str(folder).casefold())/(key('used-v1',ep)+'.scope')

def save_scope(folder,ep,ver,paths):
    dst=scope_record(folder,ep)
    dst.parent.mkdir(exist_ok=True,parents=True)
    line=line_for(folder,ep)
    pi.save_meta(dst,dict(version=ver,paths=sorted(map(str,paths)),native=True,
                          tab=dependency(folder,line),map_stamp=map_stamp(folder,line)))

def proven_scope(folder,ep,rows,*,line=None,ver=None):
    """A complete reading only suppresses unused suggestions. Never authorize writes here."""
    info=pi.plain_json(scope_record(folder,ep))
    if not isinstance(info,dict) or not isinstance(info.get('paths'),list):return None
    try:
        line=line or line_for(folder,ep)
        ver=ver or version(folder,line)
        if not matches(folder,line,info,ver):return None
        expected={Path(p) for p in info['paths']}
        if len(expected)!=len(info['paths']):return None
        if not expected:
            doc=pi.plain_json(folder/'Timelines'/line/'common_attachment/attachment_id_mapping.json')
            return set() if doc.get('id_mapping',{}).get('mapping')==[] else None
        hits=set()
        for obj in rows:
            if obj.get('blocked') or not obj.get('archive') or not plain(record_path(folder,obj)):continue
            hit=lookup(folder,obj,line=line,active=None,ver=ver)
            if hit:hits.add(hit[1])
        return expected if hits==expected else None
    except (TypeError,KeyError,OSError,ValueError):return None

def _export_probe(folder,line,before,candidates,notify,stop):
    import draft_render as dr,preview_copy as pc
    from render_evidence import Observation
    with pc.snapshot(folder,line,before,notify,stop) as draft:
        paths={p:p for p in candidates}
        for p in list(paths):
            if p.is_relative_to(folder) and p.relative_to(folder).parts[0].casefold() in ('resources','materials','media'):
                temp=draft/p.relative_to(folder)
                require(usable(temp) and digest(temp)==digest(p),'副本素材发生变化。')
                paths[temp]=p
        observed=Observation(paths)
        result,_=dr.export_saved(draft,notify,stop,dr.CACHE,dr.revision(draft),line,observe=observed)
        saved=stamp(result)
        try:
            used=observed.proven(result)
            from jy_local_export import checkmovie
            checkmovie(result)
            dr.confirm_line(draft,line)
        finally:
            dr.release_stage(result,saved)
    return used

@reading
def needs_probe(folder,ep,rows):
    line=line_for(folder,ep)
    if not line or tracked(folder,line) is not None:return []
    ver=version(folder,line)
    if proven_scope(folder,ep,[r.obj for r in rows],line=line,ver=ver) is not None:return []
    return [r for r in rows if not r.obj.get('blocked') and r.obj.get('archive') and 
            not r.obj.get('other_version') and not lookup(folder,r.obj,line=line,active=None,ver=ver)]
