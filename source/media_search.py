"""Read-only media discovery. Finding an input never grants permission to replace a file."""
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote,urlsplit
import os,re,ctypes,threading,time
from verify_media import plain,EXT,digest
from split_sources import enhanced
from project_index import entry,local_media,HERE,SKIPNAMES,emit,group,unique

GUID=re.compile(r'(?i)[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
NAMES={'materialname','material_name','extra_info','file_name','filename','original_name'}
PATHS={'file_path','source_path','path','local_path','original_path','filepath','sourcepath','localpath'}
SKIP=SKIPNAMES|{'program files (arm)','recovery','windows.old','msocache','perflogs','windowsapps',
    'venv','cache','proxy','proxies','缓存','com.lveditor.draft','jianyingpro drafts','预览缓存'}

def fixed_drives():
    if os.name!='nt':return []
    api=ctypes.windll.kernel32
    return [Path(f'{c}:/') for i,c in enumerate('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
            if api.GetLogicalDrives() & (1<<i) and api.GetDriveTypeW(f'{c}:\\')==3]

def usable(p):
    try:
        return (p.is_absolute() and not str(p).startswith('\\\\') and p.suffix.lower() in EXT and
                not enhanced(p) and plain(p) and p.stat().st_size>0 and p.resolve()==p)
    except (OSError,ValueError,RuntimeError):return False

def original_path(folder,s):
    if not isinstance(s,str) or not s or len(s)>2000:return
    if s.lower().startswith('file:'):
        try:u=urlsplit(s)
        except ValueError:return
        if u.netloc not in ('','localhost') or u.query or u.fragment:return
        s=re.sub(r'^/([a-zA-Z]:/)',r'\1',unquote(u.path))
    if '://' in s or any(c in s for c in '\r\n\0'):return
    p=Path(re.sub(r'^##_draftpath_placeholder_[^/\\]*?_##[/\\]','',s,flags=re.I))
    if (p.suffix.lower() not in EXT or '..' in p.parts or str(p).startswith('\\\\') or ':' in p.name
            or any(':' in v for v in p.parts[1:]) or p.name!=p.name.strip()):return
    if p.is_absolute():return p
    if not p.drive and not p.root and len(p.parts)>1 and p.parts[0].casefold()=='resources':return folder/p

def matches(roots,names,sizes,exclude,stop):
    """Search fixed local volumes once for all unresolved clips, not once per row."""
    tick=0
    home=Path.home()
    for root in roots:
        stack=[root]
        while stack:
            if stop.is_set():return
            d=stack.pop()
            if d in exclude:continue
            if time.monotonic()-tick>.45:
                emit('查找本机原片',d.drive or d.name,'·',len(names),'个文件名待匹配')
                tick=time.monotonic()
            try:
                if not entry(d):continue
                sub=[];files=[]
                with os.scandir(d) as it:
                    for x in it:
                        if stop.is_set():return
                        name=x.name.casefold()
                        if name in (HERE,'draft_content.json','draft_meta_info.json','manifest.json'):
                            sub=[];files=[];break
                        if name.startswith(('.','$')) or name in SKIP or '同名工作版' in name or '同名成套' in name:continue
                        if x.is_dir(follow_symlinks=False):
                            if d.name.casefold()=='users' and Path(x.path)!=home:continue
                            if not enhanced(name) and not getattr(x.stat(follow_symlinks=False),'st_file_attributes',0)&0x400:
                                sub.append(Path(x.path))
                        elif name.endswith(tuple(EXT)) and (name in names or
                                (sizes and (x.stat(follow_symlinks=False).st_size,os.path.splitext(name)[1]) in sizes)):
                            files.append(Path(x.path))
                stack.extend(sub)
                for p in files:
                    if usable(p):yield p
            except (OSError,ValueError):continue

class Search:
    def __init__(self,*,timelines=False):
        self.timelines=timelines
        self.asset_paths={}
        self.stop=threading.Event()
        self.paths=defaultdict(set)
        self.ids=defaultdict(set)
        self.local=defaultdict(set)
        self.proof=defaultdict(set)
        self.dims=defaultdict(set)
        self.sizes=defaultdict(set)
        self.notes={}
        self.unknown=set()
        self.scanned=False

    def record(self,folder,row):
        info={k.casefold():v for k,v in row.items() if isinstance(v,(str,int,float))}
        if not info.keys() & (NAMES|PATHS):return
        paths={p for k in PATHS if (p:=original_path(folder,info.get(k)))}
        names={s for k in NAMES if isinstance(s:=info.get(k),str) and len(s)<256 and not any(c in s for c in '\r\n\0:/\\')
               and s==s.strip() and Path(s).suffix.lower() in EXT and not GUID.fullmatch(Path(s).stem)}
        if len(names)>1:return
        if names:name=next(iter(names))
        elif len(paths)==1:name=next(iter(paths)).name
        else:return
        if enhanced(name):return
        tag=folder,name.casefold()
        try:
            w,h=int(info.get('width',0)),int(info.get('height',0))
            if min(w,h)>0:self.dims[tag].add(tuple(sorted([w,h])))
        except (ValueError,TypeError,OverflowError):pass
        for k in ('file_size','file_size_bytes','filesize'):
            v=str(info.get(k,''))
            if v.isdecimal() and len(v)<17 and int(v)>0:self.sizes[tag].add(int(v))
        for k in ('local_material_id','material_id','materialid','id'):
            ident=str(info.get(k,'')).lower()
            if GUID.fullmatch(ident) and ident.replace('-','').strip('0'):
                self.ids[folder,ident.replace('-','')].add(name.casefold())
        for p in paths:
            if enhanced(p) or p.suffix.lower()!=Path(name).suffix.lower():continue
            if p.name.casefold()==name.casefold() or (p.parent==folder/'Resources'/'local' and GUID.fullmatch(p.stem)):
                self.paths[tag].add(p)
        return name if self.paths.get(tag) else None

    def compatible(self,p,name,origins):
        if not usable(p):return False
        sizes=set();dims=set()
        for folder in origins:
            k=Path(folder),name.casefold()
            sizes.update(self.sizes.get(k,()))
            dims.update(self.dims.get(k,()))
        if sizes and p.stat().st_size not in sizes:return False
        if dims:
            try:
                import av
                with av.open(str(p)) as video:
                    c=video.streams.video[0].codec_context
                    if tuple(sorted((c.width,c.height))) not in dims:return False
            except (OSError,ValueError,IndexError):return False
        return True

    def prepare(self,raw,origins,prior,projects,selected,numbers):
        from project_index import numbered_lines,episode,numeric_video,plain_json
        emit('优先核对工程内视频、素材编号和原始路径')
        saved=defaultdict(set)
        for n,r in prior.items():
            if r.get('archive'):saved[r['archive']].add(n)
        indexed={Path(v) for values in origins.values() for v in values}
        for folder in projects:
            root=local_media(folder)
            if not root:continue
            labels=numbered_lines(folder)
            manifest=plain_json(folder/'draft_meta_info.json')
            readable=isinstance(manifest,dict) and isinstance(manifest.get('draft_materials'),list)
            for p in root.iterdir():
                if not usable(p):continue
                self.paths[folder,p.name.casefold()].add(p)
                if GUID.fullmatch(p.stem):
                    names=self.ids[folder,p.stem.lower().replace('-','')]
                    if len(names)==1:self.paths[folder,next(iter(names))].add(p)
                    self.unknown.add(p)
                elif not readable and folder not in indexed and p.name not in raw:
                    ep=episode(p.name) or numeric_video(p.name)
                    if ep and ep in labels and (not selected or ep in selected):
                        raw[p.name]
                        numbers[p.name]=ep
                        origins[p.name].add(str(folder))
        for name,recorded in raw.items():
            for s in origins[name]:
                folder=Path(s)
                if folder not in projects:continue
                for p in self.paths[folder,name.casefold()]|recorded:
                    if p.suffix.lower()!=Path(name).suffix.lower() or not self.compatible(p,name,origins[name]):continue
                    if self.asset_paths.get(name) and p!=Path(self.asset_paths[name]) and plain(Path(self.asset_paths[name])):continue
                    if p.parent==folder/'Resources'/'local':self.local[name].add(p)
                    elif p.is_relative_to(folder) and p.relative_to(folder).parts[0].casefold() in ('materials','media'):
                        self.proof[name].add(p)
                    elif not any(q in projects or (q/'draft_content.json').is_file() or (q/'draft_meta_info.json').is_file()
                            or (q/HERE).is_file() for q in p.parents):
                        self.proof[name].add(p)
            self.unknown.difference_update(self.local[name])
        self.saved=saved

    def redundant(self,raw,prior):
        # Some agency manifests list the local GUID as a second imported clip.
        # Remove only bookkeeping aliases, never an existing user's archive.
        linked={p for n,files in self.local.items() if not GUID.fullmatch(Path(n).stem) for p in files}
        return [n for n in raw if GUID.fullmatch(Path(n).stem) and not prior.get(n,{}).get('archive')
                and self.local[n] and self.local[n]<=linked and not self.proof[n]]

    def expand(self,raw,origins,prior,originals,packed,exclude,out,assigned):
        sizes=set()
        for folder,items in packed.locals.items():
            for sha,paths in items.items():
                known=self.saved.get(sha,set())
                if len(known)==1 and str(folder) in origins[next(iter(known))]:
                    self.local[next(iter(known))].update(paths)
                    self.unknown.difference_update(paths)
                if not packed.external[sha] and self.unknown.intersection(paths):
                    sizes.add((paths[0].stat().st_size,paths[0].suffix.lower()))
        missing=set()
        for n in raw:
            prev=prior.get(n,{})
            if prev.get('archive') and plain(group(out,prev.get('ep') or assigned(n))/n):continue
            if self.local[n] or self.proof[n]:continue
            if not any(self.compatible(p,n,origins[n]) for p in originals.get(n.casefold(),[])):missing.add(n.casefold())
        if not missing and not sizes:return
        self.scanned=True
        emit('仍有未匹配项，自动检查本机固定磁盘')
        for p in matches(fixed_drives(),missing,sizes,exclude,self.stop):
            if p.name.casefold() in missing:originals[p.name.casefold()].append(p)
            if sizes:packed.consider(p)
        if self.stop.is_set():emit('已停止扩大搜索，正在整理已核实的素材')

    def choose(self,name,origins,prev,hits,verified):
        direct=self.proof[name]|self.local[name]
        if verified:direct.add(Path(verified['found']))
        candidates=direct or {p for p in hits if self.compatible(p,name,origins) and
                         not any((q/'draft_content.json').is_file() or (q/'draft_meta_info.json').is_file()
                                 or (q/HERE).is_file() for q in p.parents)}
        if prev.get('archive') and not direct:candidates={p for p in candidates if digest(p)==prev['archive']}
        try:
            src=unique(candidates)
            if src and not prev.get('archive'):
                import av
                with av.open(str(src),options={'protocol_whitelist':'file'}) as video:
                    if not video.streams.video or next(video.decode(video=0),None) is None:raise ValueError()
        except (OSError,ValueError,IndexError,RuntimeError):
            self.notes[name]='文件无法读取或没有可解码的视频画面，已跳过'
            return None
        if not src and candidates:reason='同名文件内容不同，已跳过，其他素材继续处理'
        elif not src and hits:reason='候选文件与工程记录或原片校验值不符'
        elif not src:reason='已停止扩大搜索' if self.stop.is_set() else '未找到与工程记录相符的原片'
        elif src in self.local[name]:reason='已从剪映工程内找回原片'
        elif src in direct:reason='已核实工程记录'
        else:reason='已在本机找到同名素材，回套时另核对轨道引用'
        self.notes[name]=reason
        return src
