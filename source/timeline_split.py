"""Create new, single-timeline drafts. Source trees are read-only throughout."""
from pathlib import Path
from dataclasses import dataclass,field
from collections import defaultdict,Counter
from copy import deepcopy
from project_index import plain_json,episode,local_media,entry,group,drafts,timeline_number,numeric_video
from verify_media import require,plain,digest,stamp
import json,re,os,uuid,time,shutil,tempfile
import av

from split_sources import (MEDIA,AUDIO,VIDEO,Originals,original_index,records,media_name,
                           safe_origin,source_path,enhanced)
ROOT_META=Path(os.getenv('LOCALAPPDATA',''))/'JianyingPro/User Data/Projects/com.lveditor.draft/root_meta_info.json'
def uid():return str(uuid.uuid4()).upper()
def valid_name(s):
    return bool(s and len(s)<135 and s.strip().rstrip('.')==s and not Path(s).is_reserved() and not re.search(r'[\\/:*?"<>|\x00-\x1f]',s) and s not in ('.','..'))
def new_json(p,d):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf-8') as f:
        json.dump(d,f,ensure_ascii=False,separators=(',',':'));f.flush();os.fsync(f.fileno())

def active_lines(root):
    from timeline_catalog import ordered
    base=root/'Timelines'
    if not entry(root) or not entry(base):return []
    info=plain_json(base/'project.json')
    layout=plain_json(root/'timeline_layout.json')
    if not isinstance(info,dict):return []
    order=[v['id'] for v in ordered(root)]
    result=[]
    for line in info.get('timelines',[]):
        if not isinstance(line,dict) or line.get('is_marked_delete'):continue
        k=line.get('id','')
        if not valid_name(k):continue
        folder=base/k
        if entry(folder) and folder.resolve()==folder and plain(folder/'draft_content.json'):result.append(line)
    return sorted(result,key=lambda row:order.index(row['id']) if row['id'] in order else len(order))

def number(s):
    return timeline_number(s)

def file_ep(s):
    n=episode(s) or numeric_video(s)
    if n:return n
    m=re.match(r'^(?:第)?(\d{1,4})[-－_]\d+[-－_]',s)
    return int(m[1]) if m else 0

def collect_candidates(src,archive,roots=None):
    """Only discover files explicitly named in this project's own visible media index."""
    from project_index import videos
    lookup=plain_json(src/'key_value.json')
    if not isinstance(lookup,dict):return archive
    named={v.get('materialName','').casefold() for v in lookup.values() if isinstance(v,dict) and isinstance(v.get('materialName'),str)}
    needed={v for v in named if Path(v).suffix.lower() in MEDIA and Path(v).name==v}
    needed.difference_update(p.name.casefold() for e,p in archive if e and plain(p))
    if not needed:return archive
    result=list(archive)
    for p in videos(roots or (),{src}):
        if p.name.casefold() not in needed or safe_origin(src,p):continue
        result.append((file_ep(p.name),p))
    return list(dict.fromkeys(result))

def validate_source(p):
    require(plain(p) and p.resolve(strict=True)==p and p.suffix.lower() in MEDIA,"素材已移动、不是普通文件或位置有重定向。")
    return p

def evidence(src,tid):
    base=src/'Timelines'/tid
    files=[src/'Timelines'/'project.json',src/'timeline_layout.json',src/'draft_content.json',src/'draft_meta_info.json',src/'key_value.json',src/'draft_agency_config.json']
    files.extend(p for p in base.rglob('*') if plain(p))
    return {str(p):stamp(p) for p in files if plain(p)}

def refs(doc):
    stack=[doc]
    while stack:
        x=stack.pop()
        if isinstance(x,dict):stack.extend(x.values())
        elif isinstance(x,list):stack.extend(x)
        elif isinstance(x,str):yield x

def rebase(doc,mapping):
    if isinstance(doc,list):return [rebase(x,mapping) for x in doc]
    if isinstance(doc,dict):return {k:rebase(v,mapping) for k,v in doc.items()}
    if isinstance(doc,str):return mapping.get(doc,doc)
    return doc

def media_id(p):
    return p.stem if re.fullmatch(r'[a-fA-F\d-]{32,36}',p.stem) else uid()

@dataclass
class Asset:
    path:Path
    title:str
    reason:str
    chosen:bool
    fixed:bool=False
    raw:list=field(default_factory=list)
    mark:tuple=()
    material_id:str=''
    original:Path|None=None
    @property
    def content(self):return self.original or self.path
    def __post_init__(self):
        self.mark=stamp(self.path)

@dataclass
class Part:
    src:Path
    line:dict
    title:str
    count:int
    doc:dict|None=None
    files:dict=field(default_factory=dict)
    problems:list=field(default_factory=list)
    note:str=''
    markers:dict=field(default_factory=dict)
    duration:int=0
    originals:Originals|None=None
    approved:dict|None=None
    mode:str='inventory'
    @property
    def native(self):
        return self.doc is None and self.mode in ('keep','copy')
    @property
    def folder(self):return self.src/'Timelines'/self.line['id']
    def choices(self):return [a for a in self.files.values() if a.chosen]
    def add(self,p,why,include=True,*,fixed=False,title='',raw='',mid=''):
        require(self.approved is None,'清单已核对，不能添加工程外素材。')
        bad=safe_origin(self.src,p,title)
        if bad:
            if fixed or include:self.problems.append(f'{p.name} · {bad}')
            return
        p=validate_source(p)
        f=self.files.get(p)
        if not f:
            original=self.originals.restored.get(p) if self.originals else None
            if original:
                why='原片归档 · '+('片段匹配' if '片段' in why or fixed else '集数匹配' if include else why)
            f=self.files[p]=Asset(p,title or p.name,why,include,fixed,material_id=mid,original=original)
        if include:f.chosen=True
        if fixed:f.fixed=True
        if raw and raw not in f.raw:f.raw.append(raw)
        return f
    def seal(self):
        self.approved={p:(a.title,a.mark,self.originals.sha(a.content),a.content,stamp(a.content),
                          self.originals.sha(p)) for p,a in self.files.items()}
    def check(self):
        require(self.mode in ('inventory','keep','copy'),'导入方式无效。')
        require(self.doc is not None or self.native,'旧清单只供查找原片，不能作为拆分依据。请重新选择时间线。')
        require(not self.native or not self.files,'不能向原样时间线写入候选素材。')
        if self.doc is not None:
            require(all(a.fixed and a.chosen and a.raw for a in self.files.values()),'只允许使用实际轨道引用。')
        require(valid_name(self.title),'请修正工程名称')
        require(not self.problems,'、'.join(self.problems[:3]))
        require(evidence(self.src,self.line['id'])==self.markers,'拆分期间工程已更新，请重新扫描。')
        require(self.ready(),'未确认本集原素材。请核对分集清单，单有生成音频不足以创建该工程。')
        require(self.approved is not None,'请重新核对原工程的素材来源。')
        for f in self.choices():
            require(f.path in self.approved and (f.title,f.mark)==self.approved[f.path][:2]
                    and not safe_origin(self.src,f.path,f.title),'已拦截未经原工程核对的素材。')
            require(stamp(validate_source(f.path))==f.mark,'素材已变化，请重新扫描。')
            info=self.approved[f.path]
            require(f.content==info[3] and stamp(validate_source(f.content))==info[4]
                    and not safe_origin(self.src,f.content,f.title),'原片归档有变化，请重新核对。')
    def ready(self):
        if self.problems:return False
        if self.native:return not self.files
        if self.doc is not None:return True
        if any(x.path.suffix.lower() in VIDEO for x in self.files.values()):
            return any(x.path.suffix.lower() in VIDEO for x in self.choices())
        return any(not x.path.is_relative_to(self.src/'ai_material') for x in self.choices())
    def groups(self):
        groups={}
        for a in self.choices():
            groups.setdefault(self.approved[a.path][2],[]).append(a)
        return list(groups.values())
    def relpaths(self):
        pairs={}
        for f,*_ in self.groups():
            p=f.path
            if p.is_relative_to(self.src/'Resources') or p.is_relative_to(self.src/'ai_material'):
                rel=p.relative_to(self.src)
            else:rel=Path('Resources/local')/p.name
            if rel in pairs:
                require(self.doc is not None,'同名素材来自多个位置，请重新确认。')
                rel=rel.with_name(uid()+p.suffix)
            pairs[rel]=f
        return pairs

def read_plain(part):
    d=part.doc
    tracks=d['tracks'];used=set(refs(tracks))
    mats=d.get('materials',{})
    lookup={r['id']:r for g in mats.values() if isinstance(g,list) for r in g if isinstance(r,dict) and r.get('id')}
    keys=set(lookup)&used
    while keys:
        nxt=set()
        for k in keys:nxt.update(refs(lookup[k]))
        keys=(nxt-used)&lookup.keys();used.update(nxt)
    for kind,g in list(mats.items()):
        if isinstance(g,list) and kind in ('videos','audios','images','photos'):
            mats[kind]=[v for v in g if isinstance(v,dict) and v.get('id') in used]
    # Do not walk arbitrary file-like string fields (thumbnails, proxies, history).
    def referenced(v):
        if isinstance(v,list):
            for obj in v:referenced(obj)
        elif isinstance(v,dict):
            raw=v.get('path') or v.get('file_Path') or v.get('source_path')
            p=source_path(part.src,raw)
            if p:
                title=media_name(v.get('material_name')) or p.name
                bad=part.originals.reject(p,title,v.get('width'),v.get('height'))
                if bad:part.problems.append(title+' · '+bad)
                else:part.add(p,'原轨道引用',fixed=True,raw=raw,mid=v.get('local_material_id',''),title=title)
            for key,child in v.items():
                if key not in ('proxy','cache','preview','enhanced','cover') and isinstance(child,(list,dict)):
                    referenced(child)
    # Stable first use wins if two imported paths carry identical source bytes.
    order=dict.fromkeys(seg.get('material_id') for track in tracks if isinstance(track,dict)
                        for seg in track.get('segments',[]) if isinstance(seg,dict))
    order.update(dict.fromkeys(k for k in lookup if k in used))
    for obj in [tracks]+[lookup[k] for k in order if k in lookup and k in used]:
        referenced(obj)
    part.note='按原工程实际轨道引用提取'
    part.duration=int(d.get('duration',0))
    for m in ('videos','audios','images','photos'):
        for v in mats.get(m,[]):
            raw=v.get('path')
            if raw and '://' not in raw and not source_path(part.src,raw):
                part.problems.append('无法核对原轨道文件 '+Path(raw).name)
    if any(isinstance(v,dict) and v.get('type')=='draft' for v in mats.get("videos",[])):
        part.problems.append("包含未展开的子草稿，暂不自动创建")

def line_segments(base):
    data=plain_json(base/'common_attachment/attachment_id_mapping.json')
    return {v['uuid'] for v in data.get('id_mapping',{}).get('mapping',[]) if v.get('uuid')}

def media_inputs(src):
    local=local_media(src)
    if not local:return []
    return [p for p in sorted(local.iterdir()) if p.suffix.lower() in MEDIA and plain(p)]

def generated_sounds(part):
    """Generated takes live outside the media library. Keep their original relative names."""
    src=part.src/'ai_material'
    data=plain_json(part.folder/'common_attachment/aigc_aigc_generate.json')
    rows=data.get('aigc_aigc_generate',{}).get('aigc_generate_segment_list',[])
    if not rows:return
    files=[v for v in src.iterdir() if plain(v) and v.suffix.lower() in AUDIO] if entry(src) else []
    matched=set();uncertain=False
    for rec in rows:
        info=rec.get('aigc_last_generate_item') or {}
        params=str(info.get('model_params',''))
        if 'audio' not in str(info.get('model','')):continue
        ms=re.search(r'client_file_modified_ms\D{1,12}(\d{13})',params)
        us=re.search(r'client_duration_us\D{1,12}(\d+)',params)
        options=[]
        if ms and us:
            for f in files:
                ts=f.stat().st_mtime
                if not 0<=ts-int(ms[1])/1000<=900:continue
                try:
                    with av.open(str(f)) as stream:
                        if stream.duration and abs(stream.duration-int(us[1]))<=90000:options.append(f)
                except (ValueError,OSError):pass
        if options and max(f.stat().st_mtime for f in options)-min(f.stat().st_mtime for f in options)<20:
            matched.update(options)
        else:uncertain=True
    for f in sorted(matched):part.add(f,'生成音频 · 时长和时间匹配')
    if uncertain:
        part.note+=' · 生成音频需手动核对'
        for f in sorted(set(files)-matched):part.add(f,'生成音频 · 归属待确认',False)

def analyze(src,line,title,peers=None,archive=(),index=None,*,assigned=None,mode='inventory'):
    # Retain the legacy positional argument for clients, but never consult other drafts.
    sources=archive if isinstance(archive,Originals) else Originals(src)
    require(sources.src==src,'原片清单与选中的总工程不一致。')
    if sources is not archive:
        for ep,path in archive:
            if plain(path) and not safe_origin(src,path):sources.allow(path)
    name=line['name'];k=line['id'];ep=number(name) if assigned is None else assigned
    require(valid_name(k) and any(l==line for l in active_lines(src)),'时间线已变化')
    p=Part(src,line,title,ep,originals=sources,mode=mode);p.markers=evidence(src,k)
    raw=plain_json(p.folder/'draft_content.json')
    if isinstance(raw,dict) and isinstance(raw.get('tracks'),list):
        p.doc=raw;read_plain(p)
    elif p.native:
        path=p.folder/'draft_content.json'
        with path.open('rb') as stream:header=stream.read(80).lstrip(b'\xef\xbb\xbf \t\r\n')
        if not header or header.startswith((b'{',b'[')) or path.stat().st_size<64:
            p.problems.append('文件为空或时间线结构不完整，已停止拆分。')
        p.note=('由剪映核对原片、封面和时长，素材存入新草稿。' if mode=='copy' else
                '由剪映生成本集封面和时长，保留原有引用。')
        if plain_json(src/'timeline_layout.json').get('activeTimeline')==k:
            p.duration=next((int(v.get('tm_duration') or 0) for v in (index or {}).get('all_draft_store',[])
                             if Path(v.get('draft_fold_path',''))==src),0)
    else:
        source_materials(p,index)
        generated_sounds(p)
        if not p.ready() and not p.problems:
            p.note=('请勾选原工程中属于本集的素材。' if p.files else
                    '未找到可确认的原素材。请先从所选总工程整理原片，再重新核对。')
    p.seal()
    return p

def source_materials(part,index):
    src=part.src;ep=part.count;k=part.line['id'];sources=part.originals
    segments={sid.casefold() for sid in line_segments(part.folder)}
    projects=(index or {}).get('all_draft_store',[])
    if plain_json(src/'timeline_layout.json').get('activeTimeline')==k:
        part.duration=next((int(v.get('tm_duration') or 0) for v in projects if Path(v.get('draft_fold_path',''))==src),0)
    lookup=plain_json(src/'key_value.json')
    known={};linked=set();linked_ids=set()
    for sid,v in (lookup.items() if isinstance(lookup,dict) else []):
        if not isinstance(v,dict):continue
        n=media_name(v.get('materialName'))
        if not n:continue
        key=n.casefold();known[key]=n
        if str(sid).casefold() in segments or str(v.get('segmentId','')).casefold() in segments:
            linked.add(key)
            if v.get('materialId'):linked_ids.add(str(v['materialId']).casefold())
    rows=records(src)
    # An explicitly empty local material list is authoritative too.
    meta=plain_json(src/'draft_meta_info.json')
    direct=bool(rows) or (isinstance(meta,dict) and isinstance(meta.get('draft_materials'),list))
    if not direct:
        # Keep original resource IDs, including separate imported copies with identical bytes.
        packed_names=set(sources.packed)|set(sources.packed_aliases)
        linked={sources.packed_aliases.get(key,key) for key in linked}
        for key,(title,copies) in sources.packed.items():
            known[key]=title
            if key in sources.blocked:
                if key in linked or (ep and file_ep(title)==ep):
                    part.problems.append(title+' · '+sources.blocked[key])
                continue
            for i,path in enumerate(copies,1):
                reason='原工程副本 · 内容一致' if len(copies)==1 else f'原工程同内容副本 {i}/{len(copies)}'
                rows.append((path,title,{'_packed':reason}))
        # A readable local store or agency manifest is scoped to this project only.
        agency=plain_json(src/'draft_agency_config.json')
        for item in agency.get('marterials') or []:
            if not isinstance(item,dict):continue
            path=source_path(src,item.get('source_path'))
            if path and path.name.casefold() not in packed_names and (not known or path.name.casefold() in known):
                rows.append((path,path.name,{}))
        listed={p for p,_,_ in rows}
        for path in media_inputs(src):
            if path not in listed and path.name.casefold() in known:
                rows.append((path,path.name,{}))
        # A project listing a bare name may use a verified copy from its OWN original index.
        # Never supplement a readable draft_materials list with a file from another location.
        names={p.name.casefold() for p,_,_ in rows}
        for key,n in known.items():
            if key in names or key in packed_names or enhanced(n):continue
            if key in sources.blocked:
                if key in linked or (ep and file_ep(n)==ep):
                    part.problems.append(n+' · '+sources.blocked[key])
                continue
            for path in sorted(sources.archived.get(key,())):
                rows.append((path,n,{'_archived':True}))
    part.note='仅使用总工程登记的原素材，按片段或集数核对。'
    grouped=defaultdict(dict)
    for path,title,record in rows:
        ids={title.casefold(),path.name.casefold()}
        match=bool(ids&linked) or str(record.get('id','')).casefold() in linked_ids
        n=file_ep(title) or file_ep(path.name)
        if not match and ep and n and n!=ep:continue
        if not match and len(segments)==len(linked)==1 and path.suffix.lower() in VIDEO:continue
        if enhanced(path) or enhanced(title):
            if match:part.problems.append(title+' · 轨道指向增强版，请先恢复原片')
            continue
        grouped[title.casefold()][path]=(title,record,match,n)
    matched=set()
    # The master draft can keep both old and new takes. The episode number alone
    # does not tell us which take is on the timeline.
    def take_key(key):
        return re.sub(r'(?<=[^\d])[-_]\d+(?=\.[^.]+$)','',key)
    versions=Counter(take_key(key) for key in grouped if Path(key).suffix.lower() in VIDEO)
    for key,options in sorted(grouped.items()):
        for path,(title,record,match,n) in options.items():
            pick=match or bool(ep and ep==n)
            bad=sources.reject(path,title,record.get('width'),record.get('height'))
            if bad:
                if pick:part.problems.append(title+' · '+bad)
                continue
            if match:matched.update({key,path.name.casefold()})
            if record.get('_packed') and len(options)>1:reason=record['_packed']
            elif len(options)>1:reason='同名多份 · 需选择';pick=False
            elif match:reason='剪映片段编号匹配'
            elif versions[take_key(key)]>1:reason='原工程有多版 · 请勾选';pick=False
            elif not pick:reason='总工程内 · 归属待核对'
            elif record.get('_packed'):reason=record['_packed']
            elif record.get('_archived'):reason='同名集数 · 原片归档'
            else:reason='总工程原路径 · 同名集数'
            part.add(path,reason,pick,title=title,mid=record.get('id',''))
    for key in sorted(linked-matched):
        if not any(key in problem.casefold() for problem in part.problems):
            part.problems.append(known[key]+' · 缺少轨道原文件')
    if any(a.original for a in part.files.values()):
        part.note='已核对替换记录和原片。按集数匹配的素材请确认归属，复制时保留原文件标识。'
    if not any(a.path.suffix.lower() in VIDEO for a in part.files.values()) and any(
            ep and file_ep(t)==ep and Path(t).suffix.lower() in VIDEO for t in known.values()):
        part.problems.append('未能确认本集原视频，请检查原片和总工程。')

def media_record(asset,filename):
    ext=filename.suffix.lower()
    kind="music" if ext in AUDIO else "video" if ext in ('.mp4','.mov','.avi','.mkv','.m4v') else "photo"
    w=h=dur=0
    try:
        with av.open(str(asset.content)) as stream:
            dur=int(stream.duration or 0)
            if stream.streams.video:w,h=stream.streams.video[0].width,stream.streams.video[0].height
    except Exception:pass
    return dict(id=asset.material_id or media_id(filename),type=0,metetype=kind,file_Path=filename.as_posix(),extra_info=asset.title,
                width=w,height=h,duration=dur,create_time=int(time.time()),import_time=int(time.time()),
                import_time_ms=int(time.time()*1000),item_source=1,md5="",roughcut_time_range={'start':-1,'duration':-1},
                sub_time_range={'start':-1,'duration':-1},source_platform=0)

def metadata(part,dst,records,size):
    now=time.time_ns()//1000
    return dict(draft_id=uid(),draft_name=dst.name,draft_fold_path=dst.as_posix(),draft_root_path=dst.parent.as_posix(),
             draft_cover="draft_cover.jpg" if plain(part.folder/'draft_cover.jpg') else "",draft_materials=[dict(type=0,value=records)],
             draft_materials_copied_info=[],draft_segment_extra_info=[],draft_timeline_materials_size_=size,
             draft_is_invisible=False,draft_is_cloud_temp_draft=False,cloud_draft_sync=False,draft_new_version="",
             draft_removable_storage_device="",draft_type="",draft_need_rename_folder=False,tm_duration=part.duration,
             tm_draft_create=now,tm_draft_modified=now,tm_draft_removed=0)

def copy_new(p,out):
    require(plain(p) and p.resolve()==p and not out.exists(),'无法复制文件 '+p.name)
    out.parent.mkdir(parents=True,exist_ok=True)
    with p.open('rb') as reader,out.open('xb') as f:shutil.copyfileobj(reader,f,2**20)
    require(digest(p)==digest(out),'文件核对失败 '+p.name)

def build(part,work,dst):
    part.check()
    if part.native:
        from split_native import collect
        return collect(part,work,dst)
    return write_line(part,work,dst)

def write_line(part,work,dst,*,linked=(),cover=None):
    """Stage a readable line or the private bootstrap for the native worker."""
    part.check()
    work.mkdir()
    k=part.line['id'];timeline=work/'Timelines'/k;timeline.mkdir(parents=True)
    doc=plain_json(part.src/'Timelines/project.json')
    doc['timelines']=[deepcopy(part.line)];doc['main_timeline_id']=k
    if doc.get('id'):doc['id']=uid()
    new_json(work/'Timelines/project.json',doc)
    name=part.line['name']
    new_json(work/'timeline_layout.json',dict(activeTimeline=k,dockItems=[dict(dockIndex=0,ratio=1,timelineIds=[k],timelineNames=[name])],layoutOrientation=1))
    rec=[];swap={};local_ids={};size=0
    groups={row[0].path:row for row in part.groups()}
    for rel,asset in part.relpaths().items():
        target=work/rel
        members=groups[asset.path]
        for a in members:
            require(digest(a.path)==part.approved[a.path][5] and digest(a.content)==part.approved[a.path][2],
                    '工程内文件已变化，请重新核对 '+a.title)
        final=asset.content if part.mode=='keep' else dst/rel
        if part.mode!='keep':
            copy_new(asset.content,target)
            require(digest(target)==part.approved[asset.path][2],'原片内容已变化，停止创建 '+asset.title)
        size+=part.approved[asset.path][4][0]
        for a in members:
            for raw in a.raw:swap[raw]=final.as_posix()
        if rel.parts[0]=='Resources' and len(rel.parts)>1 and rel.parts[1]=='local':
            r=media_record(asset,final)
            rec.append(r)
            local_ids[final.as_posix()]=r['id']
    if linked:
        require(part.native and not rec and not part.files,'不能合并猜测清单和剪映的实际引用。')
        for source,origin,sha in linked:
            require(source.parent==local_media(part.src) and plain(source) and source.resolve()==source
                    and origin.suffix.lower()==source.suffix.lower() and digest(origin)==sha,
                    '草稿内素材来源发生变化。')
            rel=source.relative_to(part.src)
            copy_new(origin,work/rel)
            require(digest(work/rel)==sha,'已复制的原片内容不符。')
            size+=(work/rel).stat().st_size
            rec.append(media_record(Asset(origin,origin.name,'剪映实际读取',True),dst/rel))
    meta=metadata(part,dst,rec,size)
    if cover is not None:
        require(linked and plain(cover),'未核实封面来源。')
        meta['draft_cover']='draft_cover.jpg'
        for path in (timeline,work):copy_new(cover,path/'draft_cover.jpg')
    entries=[dict(child_id=v['id'],parent_id="") for v in rec]
    new_json(work/'draft_virtual_store.json',dict(draft_materials=[],draft_virtual_store=[
        dict(type=0,value=[dict(id="",display_name="",filter_type=0,sort_type=0)]),dict(type=1,value=entries),dict(type=2,value=[])]))
    new_json(work/'draft_agency_config.json',dict(marterials=[dict(source_path=v['file_Path'],use_converter=True,cancel_in_global_mode=False,is_manual_disable=False) for v in rec],is_auto_agency_enabled=False,use_converter=False,video_resolution=720))
    names={a.title.casefold() for a in part.choices()}|{a.path.name.casefold() for a in part.choices()}
    keys=plain_json(part.src/'key_value.json')
    subset={n:v for n,v in keys.items() if isinstance(v,dict) and str(v.get('materialName','')).casefold() in names} if isinstance(keys,dict) else {}
    new_json(work/'key_value.json',subset)
    for f in ('draft_settings','draft_biz_config.json','attachment_pc_common.json','crypto_key_store.dat'):
        src=part.src/f
        if plain(src):copy_new(src,work/f)
    for src in part.folder.rglob('*'):
        if not plain(src):continue
        rel=src.relative_to(part.folder)
        if cover is not None and rel==Path('draft_cover.jpg'):continue
        if src.name in ('draft_content.json','draft_content.json.bak','template-2.tmp','template.tmp') or src.name.startswith('.'):continue
        if rel.parts[0]!='common_attachment' and src.name not in ('draft.extra','attachment_editing.json','draft_cover.jpg'):continue
        if src.suffix.lower() in MEDIA and src.name!='draft_cover.jpg':continue
        for path in (timeline,work):copy_new(src,path/rel)
    if part.doc is None:copy_new(part.folder/'draft_content.json',timeline/'draft_content.json')
    else:
        saved=rebase(part.doc,swap)
        saved.setdefault('config',{})['material_save_mode']=int(part.mode!='keep')
        def link(obj):
            if isinstance(obj,list):
                for v in obj:link(v)
            if not isinstance(obj,dict):return
            file=obj.get('path') or obj.get('source_path') or obj.get('file_Path')
            if isinstance(file,str) and file in local_ids:obj['local_material_id']=local_ids[file]
            for v in obj.values():
                if isinstance(v,(list,dict)):link(v)
        link(saved)
        new_json(timeline/'draft_content.json',saved)
    for path in [timeline,work]:
        for name in ['draft_content.json','draft_content.json.bak','template-2.tmp']:
            if path==timeline and name=='draft_content.json':continue
            copy_new(timeline/'draft_content.json',path/name)
    part.check()
    require([r['id'] for r in active_lines(work)]==[k],"拆分后的时间线数量不对")
    require(digest(work/'draft_content.json')==digest(timeline/'draft_content.json'),"导出轨道校验失败")
    require(len(rec)==len({x['id'] for x in rec}),'素材标识重复，请检查同名文件')
    require({p.relative_to(work) for p in media_inputs(work)}==
            ({p.relative_to(part.src) for p,_,_ in linked} if linked else
             {r for r in part.relpaths() if part.mode!='keep' and r.parent==Path('Resources/local')}),'分集目录与核对清单不一致')
    require(len(rec)==len({v['file_Path'].casefold() for v in rec}),'本集素材路径重复')
    if part.native and not linked:require(not (rec or subset or entries or size),'剪映原样轨道不能预填导入记录。')
    if part.doc is not None and part.mode in ('keep','copy') and any(a.path.suffix.lower() in VIDEO for a in part.choices()):
        from split_cover import readable_cover
        readable_cover(part,work)
        meta['draft_cover']='draft_cover.jpg'
        require(meta['tm_duration']>0,'未能读取时间线时长，未创建分集。')
    new_json(work/'draft_meta_info.json',meta)
    return meta

def publish_directory(old,new):
    # Windows may briefly keep the newly checked files open for indexing.
    # Never force-close handles, remove a destination or replace a project.
    for delay in (0,.08,.16,.32,.55,.85,1.2):
        if delay:time.sleep(delay)
        require(not os.path.lexists(new),'出现同名项目，已停止。不会覆盖已有工程。')
        try:
            os.rename(old,new)
            return
        except PermissionError as ex:
            if getattr(ex,'winerror',None) not in (5,32,33):raise
            if delay==1.2:
                raise ValueError('无法创建「'+new.name+'」。文件仍被占用或目录不可写，请检查输出位置。') from ex

def split(parts,output,progress=print):
    require(parts and entry(output) and output.resolve()==output,'请选择已有的本地输出目录。')
    names=set()
    for part in parts:
        part.check()
        require(not output.is_relative_to(part.src) and not output.is_relative_to(part.src.parent/part.title),'输出位置不能放在原工程中')
        require(not (output/part.title).exists() and part.title.casefold() not in names,'同名工程已存在，请修改名称。不会覆盖已有工程。')
        names.add(part.title.casefold())
    needed=sum(p.approved[g[0].path][4][0] for p in parts if p.mode!='keep' for g in p.groups())
    require(shutil.disk_usage(output).free>needed+32*1024*1024,'目标磁盘空间不足。')
    with tempfile.TemporaryDirectory(dir=output,prefix='.conform_split_') as temp:
        base=Path(temp).resolve();records=[]
        for i,part in enumerate(parts,1):
            progress(f'正在核对 {i}/{len(parts)}    {part.title}')
            part.report=lambda s:progress(f'{i}/{len(parts)}  {part.title}  ·  {s}')
            records.append(build(part,base/part.title,output/part.title))
        for part in parts:part.check()
        done=[]
        try:
            for part in parts:
                old=base/part.title;new=output/part.title
                require(not new.exists(),'出现同名项目，已停止')
                publish_directory(old,new);done.append((new,old))
        except Exception:
            for new,old in reversed(done):
                if not old.exists() and new.is_dir():publish_directory(new,old)
            raise
    return records

@dataclass
class BatchResult:
    ready:dict=field(default_factory=dict)
    resumed:list=field(default_factory=list)
    failed:dict=field(default_factory=dict)

def split_batch(parts,output,progress=print):
    """One atomic publication per native timeline. No cross-episode rollback."""
    require(parts and entry(output) and output.resolve()==output,'请选择已有的本地输出目录。')
    report=BatchResult()
    if not any(p.native for p in parts):
        report.ready={p.title:row for p,row in zip(parts,split(parts,output,progress))}
        return report
    from split_native import resume
    require(len(set(p.title.casefold() for p in parts))==len(parts),'分集名称重复。')
    for p in parts:
        require(valid_name(p.title) and p.src==parts[0].src and not output.is_relative_to(p.src)
                and not output.is_relative_to(p.src.parent/p.title),'工程名称或输出位置无效。')
    for i,part in enumerate(parts,1):
        prefix=f'{i}/{len(parts)}  {part.title}'
        target=output/part.title
        try:
            if os.path.lexists(target):
                progress(prefix+'  ·  核对上次完成的分集')
                record=resume(part,target)
                report.resumed.append(part.title)
            else:
                def tick(text):
                    progress(prefix+'  ·  '+(text.split('  ·  ',1)[1] if '  ·  ' in text else '核对时间线'))
                record,=split([part],output,tick)
            report.ready[part.title]=record
            progress(prefix+'  ·  已核验并保存')
        except Exception as exc:
            report.failed[part.title]=str(exc) or type(exc).__name__
            progress(prefix+'  ·  '+report.failed[part.title])
            # Never run a second editor while another session or a recovery copy is open.
            import draft_render
            if (part.src/'.locked').exists() or draft_render.jy_running():
                for rest in parts[i:]:report.failed[rest.title]='剪映正在使用，等待续拆。'
                break
    return report

def register(paths,registry=ROOT_META,idle=None,*,backup_dir=None):
    """Opt-in only, after the editor exits. Register newly staged folders, never replace records."""
    import draft_render
    idle=idle or (lambda:not draft_render.jy_running())
    require(idle(),'剪映还在运行。请先保存并退出，再将分集加入首页。')
    require(plain(registry) and registry.resolve()==registry,'无法读取剪映草稿列表')
    snapshot=digest(registry)
    original=plain_json(registry);items=original.get("all_draft_store",[])
    require(isinstance(items,list) and items and isinstance(original.get('draft_ids'),int),'草稿列表格式未识别。')
    new=[]
    for p in paths:
        require(entry(p) and p.resolve()==p,'工程路径改变')
        from split_native import read_meta
        meta=read_meta(p)
        require(isinstance(meta,dict) and meta.get('draft_id') and Path(meta['draft_fold_path'])==p and meta.get('draft_name')==p.name and len(active_lines(p))==1,'只允许登记新建的单时间线工程。')
        require(any(Path(v.get('draft_fold_path','')).parent==p.parent for v in items),'请选择剪映原草稿目录下的新工程。')
        if any(Path(v.get('draft_fold_path',''))==p for v in items):continue
        require(not any(v.get('draft_id')==meta['draft_id'] for v in items+new),'草稿编号已存在。')
        row=dict(draft_id=meta['draft_id'],draft_name=p.name,draft_fold_path=p.as_posix(),
                 draft_root_path=p.parent.as_posix(),draft_cover=(p/'draft_cover.jpg').as_posix(),
                 draft_json_file=(p/'draft_content.json').as_posix(),draft_timeline_materials_size=meta.get("draft_timeline_materials_size_",0),
                 tm_duration=meta.get("tm_duration",0),tm_draft_create=meta['tm_draft_create'],tm_draft_modified=meta['tm_draft_modified'],
                 tm_draft_removed=0,draft_is_cloud_temp_draft=False,draft_is_invisible=False,cloud_draft_sync=False,
                 draft_is_ai_shorts=False,draft_is_infinite_canvas_draft=False,draft_is_pippit_draft=False,
                 draft_is_web_article_video=False,streaming_edit_draft_ready=True,draft_type="",draft_new_version="")
        new.append(row)
    if not new:return 0
    org=len(items);original["all_draft_store"]=new+items;original["draft_ids"]+=len(new)
    backup=(backup_dir or registry.parent)/('root_meta_info.before_split_'+uid()+'.bak')
    copy_new(registry,backup)
    tmp=registry.with_name('jy_split_'+uid()+'.part')
    new_json(tmp,original)
    require(idle() and digest(registry)==snapshot and digest(backup)==snapshot,'剪映或列表状态变化，请稍后重试。')
    require(plain_json(tmp)['all_draft_store'][len(new):]==items,"未通过原列表完整性核对")
    os.replace(tmp,registry)
    require(len(plain_json(registry)['all_draft_store'])==org+len(new),'写完后列表发生变化，已保留备份')
    return len(new)
