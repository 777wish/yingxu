"""Rebind renamed Jianying draft directories in memory. Never match a title alone."""
from functools import lru_cache
from pathlib import Path
import os,re
from collections import defaultdict
from verify_media import plain,digest,stamp
import project_index as pi

def identity(folder):
    try:
        if not pi.entry(folder) or folder.resolve()!=folder:return {}
        doc=pi.plain_json(folder/'Timelines/project.json')
        key=doc.get('id') if isinstance(doc,dict) else None
        st=folder.stat()
        if key and st.st_ino and isinstance(key,str):
            return dict(volume=str(st.st_dev),file=str(st.st_ino),project=key.casefold())
    except OSError:pass
    return {}

def remember(data):
    markers=dict(data.get('draft_keys') or {})
    for path in data['projects']:
        match=identity(Path(path))
        if match:markers[path]=match
    return dict(data,draft_keys=markers) if markers else data

@lru_cache(maxsize=128)
def _sample(path,version):
    sha=digest(path)
    return sha if stamp(path)==version else None

def _legacy(data,old,possible,*,receipts=None):
    # Older indexes include randomized local filenames and archive digests but
    # no stable project ID. Require a unique set, matching episodes and content.
    files={};episodes=set()
    for row in data['rows']:
        for local in row.get('local_copies') or ():
            if Path(local.get('project',''))!=old:continue
            name=local.get('file','')
            if not re.fullmatch(r'[a-fA-F0-9-]{24,40}\.(?:mp4|mov|m4v)',name,re.I):return
            sha=row.get('archive')
            if not sha or files.setdefault(name,sha)!=sha:return
            if row.get('ep'):episodes.add(row['ep'])
    if len(files)<2 or not episodes or len(set(files.values()))<2:return
    found=[]
    for p in possible:
        root=pi.local_media(p)
        if not root or not all(plain(root/name) for name in files):continue
        if not episodes.issubset(pi.numbered_lines(p)):continue
        found.append(p)
    if len(found)!=1:return
    p=found[0];media=pi.local_media(p)
    if not media:return
    # When an entire renamed project has been conformed the archived originals
    # no longer match. Only accept an exact, completed old -> new backup entry
    # for the same local file after verifying its current bytes.
    import swap
    changes={}
    for _,meta in (swap.history() if receipts is None else receipts):
        if meta.get('state')!='已替换' or Path(meta['folder'])!=media:continue
        for item in meta['files']:
            if not isinstance(item,dict):continue
            name=item.get('name')
            if name in files and item.get('old')==files[name]:
                changes.setdefault(name,set()).add(item.get('new'))
    verified=set()
    for name,sha in files.items():
        if sha in verified:continue
        probe=media/name
        actual=_sample(probe,stamp(probe))
        if actual and (actual==sha or actual in changes.get(name,())):
            verified.add(sha)
            if len(verified)==2:return p

def reconnect(data,*,receipts=None):
    """Only consider siblings of missing paths. Ambiguous projects stay offline."""
    live,missing=pi.split_projects(data['projects'])
    if not missing:return data
    links={}
    for old in missing:
        try:
            if not old.is_absolute() or os.path.lexists(old) or not pi.entry(old.parent) or old.parent.resolve()!=old.parent:continue
            possible=[p for p in old.parent.iterdir() if p not in live and not p.name.startswith('.')
                      and pi.entry(p) and not (p/'.jy_preview_owner.json').exists()
                      and plain(p/'Timelines/project.json') and p.resolve()==p]
            key=data.get('draft_keys',{}).get(str(old))
            if key:
                hits=[p for p in possible if identity(p)==key]
                match=hits[0] if len(hits)==1 else None
            else:
                match=_legacy(data,old,possible,receipts=receipts)
            if match:links[old]=match
        except (ValueError,OSError,TypeError,AttributeError):continue
    if not links or len(set(links.values()))!=len(links):return data
    def mapped(s):return str(links[Path(s)]) if s and Path(s) in links else s
    rows=[]
    for r in data['rows']:
        row=dict(r)
        if r.get('source_projects'):row['source_projects']=[mapped(s) for s in r['source_projects']]
        if r.get('local_copies'):row['local_copies']=[dict(c,project=mapped(c['project'])) for c in r['local_copies']]
        rows.append(row)
    new=dict(data,projects=[mapped(s) for s in data['projects']],rows=rows)
    # Keep historical receipt locations only on an identity-proven rename.
    # They are read-only hints for recovering originals, never live targets.
    history=dict(data.get('split_old_paths') or {})
    for old,current in links.items():
        key=data.get('draft_keys',{}).get(str(old))
        if key and key==identity(current):history[str(old)]=key
    if history:new['split_old_paths']=history
    if data.get('timeline_catalog'):
        new['timeline_catalog']=dict(data['timeline_catalog'],tabs=[dict(t,project=mapped(t['project'])) for t in data['timeline_catalog']['tabs']])
    if data.get('draft_keys'):new['draft_keys']={mapped(k):v for k,v in data['draft_keys'].items()}
    return remember(new)
