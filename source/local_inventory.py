"""Match opaque draft-local media to its own original bytes. Never supplies write targets."""
from collections import defaultdict
from pathlib import Path
import re
from verify_media import EXT,plain,digest,stamp,require

def family(name):
    p=Path(name)
    return re.sub(r'\s+\(\d+\)$','',p.stem).casefold(),p.suffix.lower()

def fingerprint(p):
    before=stamp(p)
    sha=digest(p)
    require(before==stamp(p),'核对期间素材发生变化，请重新搜索 '+p.name)
    return sha

def outside_drafts(path):
    if not path.is_absolute() or str(path).startswith('\\\\') or path.resolve()!=path:return False
    if re.search(r'超分|视频增强|(?:^|[/\\ _.-])(?:upscaled?|enhanced?)(?:[/\\ _.-]|$)',str(path),re.I):return False
    return not any((q/'Timelines/project.json').is_file() or (q/'draft_content.json').is_file() for q in path.parents)

def segment_names(folder):
    from project_index import plain_json
    lookup=plain_json(folder/'key_value.json')
    if not isinstance(lookup,dict):return set()
    ids=set()
    for file in (folder/'Timelines').glob('*/common_attachment/attachment_id_mapping.json'):
        obj=plain_json(file)
        if not isinstance(obj,dict):continue
        for v in (obj.get('id_mapping') or {}).get('mapping') or []:
            if isinstance(v,dict) and v.get('uuid'):ids.add(str(v['uuid']).casefold())
    return {v.get('materialName') for sid,v in lookup.items() if isinstance(v,dict)
            and isinstance(v.get('materialName'),str) and
            (sid.casefold() in ids or str(v.get('segmentId','')).casefold() in ids)}

class PackedInventory:
    def __init__(self,live,selected):
        from project_index import local_media,numbered_lines,plain_json
        self.wanted=defaultdict(set)
        self.locals=defaultdict(lambda:defaultdict(list))
        self.external=defaultdict(list)
        self.labels={}
        self.used={}
        self.selected=selected
        self.seen=set()
        self.verified={}
        self.duplicates={}
        self.problems=[]
        for folder in live:
            base=local_media(folder)
            if not base:continue
            labels=numbered_lines(folder)
            if not labels or (selected and not labels.intersection(selected)):continue
            # A complete, readable material manifest takes precedence over directory contents.
            meta=plain_json(folder/'draft_meta_info.json')
            if isinstance(meta,dict) and isinstance(meta.get('draft_materials'),list):continue
            self.labels[folder]=labels
            self.used[folder]=segment_names(folder)
            for path in sorted(base.iterdir()):
                ext=path.suffix.lower()
                if ext not in EXT or not plain(path) or path.resolve()!=path:continue
                if not re.fullmatch(r'(?i)[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',path.stem):continue
                if re.search(r'超分|视频增强',folder.name):continue
                if not path.stat().st_size:continue
                sha=fingerprint(path)
                self.locals[folder][sha].append(path)
                self.wanted[(path.stat().st_size,ext)].add(sha)

    def consider(self,path):
        if not self.wanted:return
        from project_index import episode,numeric_video
        ep=episode(path.name) or numeric_video(path.name)
        if not ep or path in self.seen:return
        candidates=self.wanted.get((path.stat().st_size,path.suffix.lower()))
        if not candidates or not outside_drafts(path):return
        self.seen.add(path)
        sha=fingerprint(path)
        if sha in candidates:self.external[sha].append((ep,path))

    def integrate(self,raw,origins,numbers,originals,prior,ups):
        from verify_media import key
        # A download suffix is folded only with byte proof, never on a name match alone.
        proofs=defaultdict(list)
        for folder,groups in self.locals.items():
            for sha,local in groups.items():
                hits=self.external[sha]
                if not hits:continue
                identities={(ep,family(p.name)) for ep,p in hits}
                if len(identities)!=1:
                    self.problems.append('同内容对应多个集数或名称，未猜测归属');continue
                ep=hits[0][0]
                if ep not in self.labels[folder] or (self.selected and ep not in self.selected):continue
                names={p.name for _,p in hits}
                def rank(p):
                    return (p.name not in self.used[folder],not bool(ups.get(key(p))),
                            p.name not in prior,p.name not in raw,len(p.name),len(str(p)),str(p))
                best=min((p for _,p in hits),key=rank)
                proofs[best.name].append((folder,sha,local,ep,best,names))
        for name,items in proofs.items():
            if len({it[1] for it in items})!=1:
                self.problems.append('同名内容不一致 '+name);continue
            folders={str(it[0]) for it in items}
            _,sha,_,ep,best,names=items[0]
            if origins[name]-folders or prior.get(name,{}).get('archive') not in (None,'',sha):continue
            if any(plain(p) and fingerprint(p)!=sha for p in raw.get(name,())):continue
            # Preserve every verified local ID, but expose one original per download family.
            copies=[dict(project=str(folder),file=p.name) for folder,_,files,_,_,_ in items for p in files]
            for alias in sorted(names-{name}):
                old=prior.get(alias,{})
                if alias not in raw or old.get('blocked') or old.get('hd'):continue
                if key(Path(alias)) in ups or origins[alias]-folders:continue
                if old.get('archive') not in (None,'',sha):continue
                if any(plain(p) and fingerprint(p)!=sha for p in raw[alias]):continue
                self.duplicates[alias]=name
            self.verified[name]=dict(sha=sha,copies=copies,aliases=sorted(names-{name}),found=str(best))
            raw.setdefault(name,set());numbers[name]=ep
            origins[name].update(folders)
            originals[name.casefold()]=[best]
        for alias in self.duplicates:
            if alias not in self.verified:raw.pop(alias,None)

    def summary(self):
        return dict(local_count=sum(len(v) for g in self.locals.values() for v in g.values()),
                    linked_count=sum(len(v['copies']) for v in self.verified.values()),
                    unique_count=len(self.verified),conflicts=len(self.problems))
