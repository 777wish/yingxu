"""Read-only recovery of the original media behind in-place replacements."""
from collections import defaultdict
from pathlib import Path
import re,os
import draft_paths
import project_index as pi
import verify_media as vm

def sha(value):
    return isinstance(value,str) and bool(re.fullmatch('[0-9a-f]{64}',value))

def receipts(folders):
    # Older desktop releases placed their backup store next to 剪映分集素材.
    # Only consult local, known stores. Never follow paths supplied by a receipt.
    bases=[vm.BACKUPS,vm.BACKUPS.parent.parent/'备份']
    for folder in folders:
        if folder.parent.name=='剪映分集素材':
            bases.append(folder.parent.parent/'剪映超分替换助手'/'备份')
    for base in dict.fromkeys(bases):
        if not base.is_absolute() or len(base.drive)!=2 or not pi.entry(base) or base.resolve()!=base:continue
        for manifest in base.glob('*/manifest.json'):
            if not vm.plain(manifest) or manifest.resolve()!=manifest:continue
            data=pi.plain_json(manifest)
            if not isinstance(data,dict) or data.get('version')!=1 or data.get('state')!='已替换':continue
            if not isinstance(data.get('folder'),str) or not isinstance(data.get('files'),list):continue
            target=Path(data['folder'])
            if len(target.drive)!=2 or not target.is_absolute() or '..' in target.parts:continue
            valid=[]
            for item in data['files']:
                if not isinstance(item,dict):continue
                n=item.get('name')
                if not isinstance(n,str) or not n or Path(n).name!=n or any(c in n for c in '\0:'):continue
                old,new=item.get('old'),item.get('new')
                if sha(old) and sha(new) and old!=new:valid.append(item)
            if valid:yield manifest.parent,dict(data,files=valid)

class Lineage:
    def __init__(self,folders):
        self.entries=list(receipts(folders))
        self.paths=defaultdict(set)
        self.enhanced=set()
        for _,data in self.entries:
            for item in data['files']:
                path=Path(data['folder'])/item['name']
                self.paths[path].add((item['old'],item['new']))
                self.enhanced.add(item['new'])

    def matches(self,path,old,new):
        # A matching filename or matching new bytes alone cannot bind an original.
        links=self.paths.get(path,())
        return {a for a,b in links if b==new}=={old} and old not in self.enhanced

    def include_renames(self,doc,src,base):
        history=doc.get('split_old_paths')
        if not isinstance(history,dict) or not history:return
        key=doc.get('draft_keys',{}).get(str(src))
        if not key or key!=draft_paths.identity(src) or base!=src/'Resources/local':return
        for name,prior in history.items():
            if not isinstance(name,str) or prior!=key:continue
            old=Path(name)
            if old.parent!=src.parent or old==src or os.path.lexists(old):continue
            for p,links in list(self.paths.items()):
                if p.parent==old/'Resources/local' and re.fullmatch(r'[a-f0-9-]{24,40}\.(mp4|mov|m4v)',p.name,re.I):
                    # replacement_inventory below still checks *both* the current
                    # bytes and the original's archive digest, rejecting conflicts.
                    self.paths[base/p.name].update(links)

def replacement_inventory(folder,doc,ledger=None):
    """Recover the project-local file state. This never proves an opaque timeline's playback path."""
    from local_inventory import family
    from pair_recovery import usable,stable_digest
    import result_index
    if not folder or len(doc.get('projects',()))!=1:return doc
    src=Path(doc['projects'][0])
    base=pi.local_media(src)
    if not base:return doc
    ledger=ledger or Lineage([folder])
    ledger.include_renames(doc,src,base)
    changes={p:pairs for p,pairs in ledger.paths.items() if p.parent==base and p.suffix.lower() in vm.EXT}
    if not changes:return doc
    rows=doc.get('rows',[])
    originals=defaultdict(list)
    for r in rows:
        n=r.get('name')
        if not isinstance(n,str) or Path(n).name!=n or ':' in n or not sha(r.get('archive')):continue
        if not r.get('ep') or r['archive'] in ledger.enhanced:continue
        if any(Path(s)!=src for s in r.get('source_projects',())):continue
        originals[r['archive']].append(r)
    if not originals:return doc
    local=defaultdict(list)
    for p,changeset in changes.items():
        for before,after in changeset:
            if before in originals:local[before].append(p)
    if not local:return doc
    known=result_index.records()
    eps=pi.numbered_lines(src)
    selected={}
    for before,paths in local.items():
        options=originals[before]
        if len({(r['ep'],family(r['name'])) for r in options})!=1 or options[0]['ep'] not in eps:continue
        def original(r):return pi.group(folder,r.get('_archive_ep',r['ep']))/r['name']
        options=sorted(options,key=lambda r:((original(r),before) not in known,not r.get('local_copies'),r['name']))
        row=next((r for r in options if usable(original(r))),None)
        if not row:continue
        expected={base/c['file'] for r in options for c in r.get('local_copies',[])
                  if Path(c.get('project',''))==src and c.get('file')}
        candidates=set(paths)
        if not expected<=candidates:continue
        selected[before]=(row,options,original(row),sorted(candidates))
    if not selected:return doc
    def read(p):
        try:return stable_digest(p)[0] if usable(p) else None
        except (OSError,ValueError):return None
    from concurrent.futures import ThreadPoolExecutor
    targets=sorted({p for _,_,a,paths in selected.values() for p in (a,*paths)})
    with ThreadPoolExecutor(max_workers=3) as pool:
        hashes=dict(zip(targets,pool.map(read,targets)))
    replace={};omit=set();consumed=set()
    for before,(row,options,archive,paths) in selected.items():
        if hashes[archive]!=before or not all(ledger.matches(p,before,hashes[p]) for p in paths):continue
        other=[r['name'] for r in options if r is not row]
        aliases=set(other)
        for r in options:aliases.update(r.get('download_aliases',[]))
        copies=[dict(project=str(src),file=p.name) for p in paths]
        replace[row['name']]=dict(row,source_projects=[str(src)],blocked=False,
            local_copies=copies,download_aliases=sorted(aliases-{row['name']}),
            _copy_confirmed=str(paths[0]),_copy_sha=hashes[paths[0]],
            note='已核对归档原片、替换记录和当前工程副本。当前轨道实际读取路径另行核验。')
        omit.update(other)
        consumed.update(paths)
    if not replace:return doc
    def redundant(r):
        if r['name'] in omit:return True
        if r.get('ep') or not r.get('asset_path'):return False
        p=Path(r['asset_path'])
        return p in consumed and p.name==r['name'] and r.get('archive')==hashes[p]
    return dict(doc,rows=[replace.get(r['name'],r) for r in rows if not redundant(r)])

def exclude_swapped_inputs(folder,live,searcher,raw,prior):
    """Do not copy an already replaced local GUID into unclassified originals."""
    from pair_recovery import stable_digest,usable
    ledger=Lineage([folder])
    roots={pi.local_media(p) for p in live}
    for p,links in ledger.paths.items():
        if p.parent not in roots or not re.fullmatch(r'[\da-f-]{24,40}\.(?:mp4|mov|m4v)',p.name,re.I):continue
        try:
            if not usable(p):continue
            current=stable_digest(p)[0]
        except (OSError,ValueError):continue
        if not any(b==current for a,b in links):continue
        searcher.unknown.discard(p)
        r=prior.get(p.name)
        if r and not r['ep'] and Path(r.get('asset_path',''))==p and r.get('archive')==current and raw.get(p.name,set())<={p}:
            raw.pop(p.name,None)

def snapshots(data):
    # A refresh after enhancement can no longer match local copies to the old
    # bytes. Keep the last source inventory separate from live billing targets.
    if not isinstance(data,dict):return
    for doc in (data,data.get('split_inventory')):
        if isinstance(doc,dict) and isinstance(doc.get('rows'),list) and doc['rows'] and doc.get('projects'):
            yield doc

def preserve(old,new):
    if old.get('split_old_paths'):new['split_old_paths']=old['split_old_paths']
    snapshots0=list(snapshots(old))
    if not snapshots0:return
    best=max(snapshots0,key=coverage)
    if coverage(best)>coverage(new):
        new['split_inventory']={k:best[k] for k in ('projects','rows','draft_keys','split_old_paths') if k in best}

def coverage(doc):
    return sum(len(r.get('local_copies') or ()) for r in doc['rows'] if r.get('archive') and r.get('ep') and not r.get('blocked'))

def select(src,primary,others):
    """A missing old folder may be rebound only by identity or verified local copies."""
    folders=list(dict.fromkeys(Path(p) for p in (primary,*others) if p))
    folders=[p for p in folders if len(p.drive)==2 and p.is_absolute() and pi.entry(p)
             and p.resolve()==p and vm.plain(p/pi.HERE)]
    evidence=Lineage(folders)
    candidates=[]
    for f in folders:
        for raw in snapshots(pi.plain_json(f/pi.HERE)):
            doc=draft_paths.reconnect(raw,receipts=evidence.entries)
            if not any(Path(p)==src for p in doc['projects']):continue
            identity=doc.get('draft_keys',{}).get(str(src))
            if identity and draft_paths.identity(src)!=identity:continue
            doc=replacement_inventory(f,doc,evidence)
            # An unrelated project in a multi-project index is not a source.
            local=[r for r in doc['rows'] if str(src).casefold() in
                   {str(Path(s)).casefold() for s in r.get('source_projects',())}]
            if local:candidates.append((f,dict(doc,rows=local)))
    if not candidates:return None,None,evidence
    # Keep one internally consistent inventory. No importing files across drafts.
    f,doc=max(candidates,key=lambda v:(coverage(v[1]),v[0]==primary))
    return f,doc,evidence
