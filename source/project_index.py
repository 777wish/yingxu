"""从剪映可读的本地工程索引查找原片，按集收集并回套高清素材。"""
from __future__ import annotations
from collections import defaultdict, Counter
from pathlib import Path
import os, sys, re, json, csv, argparse, tempfile, shutil, uuid
from datetime import datetime

from verify_media import HOME, EXT, READY, DONE, MISSING, STOP, COLLIDE, EXTRA, BACKUPS, scan, norm, key, digest, plain, require
from swap import backup_file, apply, restore, history, emit, approved, path_input, show

def _user_dir(special,fallback):
    from PySide6.QtCore import QStandardPaths
    loc=QStandardPaths.writableLocation(getattr(QStandardPaths,special))
    return Path(loc) if loc and Path(loc).is_absolute() else Path.home()/fallback

ROOT=_user_dir("MoviesLocation","Videos")/"映序"
BASIC=ROOT/"剪映分集素材"
TEMPLATE=None
HERE=".jy_分集索引.json"
SKIPNAMES={".git",".svn","node_modules","__pycache__","appdata","windows","$recycle.bin","system volume information",
           ".codex","program files","program files (x86)","programdata", "剪映超分替换助手","剪映分集素材","备份"}
KNOWN=["draft_content.json","draft_meta_info.json","draft_agency_config.json","key_value.json"]
def entry(p):
    return p.is_dir() and not p.is_symlink() and not getattr(p.stat(),"st_file_attributes",0)&0x400

def unquoted(v):
    return v.strip().strip('"').strip("'")

def plain_json(p):
    try:
        with p.open("rb") as f:
            if not f.read(96).removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"{",b"[")):
                return {}
        return json.loads(p.read_text("utf-8-sig"))
    except (OSError,ValueError):return {}

def drafts():
    roots=[Path("D:/JianyingPro Drafts"),Path("C:/JianyingPro Drafts"),
           Path(os.getenv("LOCALAPPDATA",""))/"JianyingPro/User Data/Projects/com.lveditor.draft"]
    found=set()
    def add(p):
        try:
            if p.is_absolute() and len(p.drive)==2 and entry(p) and any(plain(p/z) for z in KNOWN):found.add(p)
        except OSError:pass
    for root in roots:
        try:
            if root.is_dir():
                for p in root.iterdir():add(p)
        except OSError:pass
    index=plain_json(roots[-1]/'root_meta_info.json')
    for item in (index.get('all_draft_store') or []) if isinstance(index,dict) else ():
        if isinstance(item,dict) and isinstance(item.get('draft_fold_path'),str):add(Path(item['draft_fold_path']))
    return sorted(found,key=lambda p:p.stat().st_mtime,reverse=True)

def split_projects(projects):
    """旧索引可指向已改名或离线的草稿。绝不猜测哪个同名副本是它。"""
    live,missing=[],[]
    for value in projects:
        p=Path(value)
        try:
            ok=p.is_absolute() and entry(p) and any((p/x).is_file() for x in KNOWN)
        except OSError:
            ok=False
        (live if ok else missing).append(p)
    return live,missing

def local_media(folder):
    """只识别剪映草稿直属的本地媒体目录，不跟随目录链接。"""
    local=folder/"Resources"/"local"
    try:
        if (entry(folder) and entry(local.parent) and entry(local)
                and local.resolve(strict=True)==local and any((folder/n).is_file() for n in KNOWN)):
            return local
    except OSError:
        pass
    return None

def live_targets(data, references=None):
    targets=defaultdict(set)
    for project in split_projects(data["projects"])[0]:
        if references is not None:references[project]=set()
        for name,p in metadata(project):
            if references is not None:references[project].add(name.casefold())
            if p:targets[name].add(p)
    return targets

def episode(s):
    for regex in [r"(?<!\d)第?\s*(\d{1,4})\s*集",r"(?i)(?:^|[-_.\s])(?:ep|e)(\d{1,4})(?=[-_.\s]|$)",
                  r"(?:^|[-_ ])(\d{1,3})[-－]\d+[A-Za-z补]"]:
        m=re.search(regex,s)
        if m:return int(m[1])
    return 0

def parts(name):
    name=str(name or '').strip()
    m=re.fullmatch(r'(?:第\s*)?(\d{1,4})\s*集?\s*[-－]\s*(\d{1,2})',name)
    return (int(m[1]),int(m[2])) if m and min(int(m[1]),int(m[2]))>0 else ()

def combined(name):
    s=str(name or '').strip()
    if not re.fullmatch(r'\d{1,4}(?:\s*[+＋]\s*\d{1,4})+',s):return ()
    return tuple(dict.fromkeys(int(t) for t in re.split('[+＋]',s) if int(t)))

def timeline_number(name):
    name=str(name or '').strip()
    if parts(name):return parts(name)[0]
    if re.search(r"\d\s*[-~至—]\s*\d+\s*集",name):return 0
    if re.fullmatch(r'[0-9]{1,4}',name):return int(name)
    return episode(name)

def numeric_video(name):
    p=Path(name)
    return int(p.stem) if p.suffix.lower() in EXT and re.fullmatch(r'[0-9]{1,4}',p.stem) else 0

def numbered_lines(folder):
    data=plain_json(folder/'Timelines/project.json')
    if not isinstance(data,dict):return set()
    labels=[t.get('name') for t in data.get('timelines',[]) if isinstance(t,dict) and not t.get('is_marked_delete')]
    counts=Counter(timeline_number(t) for t in labels)
    return ({n for n,v in counts.items() if n and v==1} | {parts(t)[0] for t in labels if parts(t)}
            | {n for t in labels for n in combined(t)})

def episode_view(data):
    """Present legacy numeric clips under their timeline without rewriting the index or any media."""
    lookup={};rows=[]
    for row in data['rows']:
        n=numeric_video(row['name']) if not row.get('ep') else 0
        sources=row.get('source_projects') or data.get('projects',[])
        if n and len(sources)==1 and Path(sources[0]) in [Path(p) for p in data.get('projects',[])]:
            folder=Path(sources[0])
            if folder not in lookup:lookup[folder]=numbered_lines(folder)
            if n in lookup[folder]:row=dict(row,ep=n,_archive_ep=0)
        rows.append(row)
    return dict(data,rows=rows)

def epset(s):
    nums=set()
    for r in re.split(r"[,，\s]+",s.strip()):
        if not r:continue
        require(re.fullmatch(r"\d{1,4}(?:-\d{1,4})?",r),"集数格式示例 39-46 或 39,41,43")
        a,b=int(r.split("-")[0]),int(r.split("-")[-1])
        require(a<=b and b-a<=500,"请检查集数范围")
        nums.update(range(a,b+1))
    return nums

def metadata(folder,searcher=None):
    # 只解析公开可读的 JSON 字段。跳过二进制及不可读的草稿内容。
    def walk(obj):
        if isinstance(obj, dict):
            title=searcher.record(folder,obj) if searcher else None
            if title:yield title,None
            for k,v in obj.items():
                if isinstance(v,(dict,list)):yield from walk(v)
                elif isinstance(v,str) and k.casefold() in ("materialname","file_path","path","source_path","extra_info","material_name","local_path","file_name"):
                    if len(v)>480 or "://" in v or '\n' in v or '\x00' in v or v.startswith("\\\\"):continue
                    p=Path(v)
                    if p.suffix.lower() not in EXT or ":" in p.name or p.name!=p.name.strip():continue
                    if title and title.casefold()!=p.name.casefold() and p.parent==folder/'Resources'/'local':continue
                    if searcher and ('..' in p.parts or p.root and not p.drive):continue
                    if p.is_absolute() and k.casefold() not in ("materialname","material_name","file_name","extra_info"):
                        yield (p.name,p)
                    elif p.name==v:yield (p.name,None)
        elif isinstance(obj,list):
            for v in obj:yield from walk(v)
    for base in [folder,*list((folder/"Timelines").glob("*"))]:
        if searcher and (not entry(base) or base.resolve()!=base):continue
        for n in (KNOWN+['draft_info.json','draft_virtual_store.json'] if searcher else KNOWN):
            if searcher and not plain(base/n):continue
            yield from walk(plain_json(base/n))

def default_roots():
    return list(dict.fromkeys([ROOT,_user_dir("DesktopLocation","Desktop"),_user_dir("DownloadLocation","Downloads"),
                               _user_dir("MoviesLocation","Videos"),Path.home()/"Desktop",Path.home()/"Downloads",Path.home()/"Videos"]))

def videos(roots,ignore,*,strict=False):
    visited=set()
    for root in roots:
        if not root.is_dir() or (strict and (not entry(root) or root.resolve()!=root)):continue
        for base,dirs,fs in os.walk(root,followlinks=False):
            p=Path(base)
            if (p in visited or p in ignore or HERE in fs or p.name.casefold() in SKIPNAMES or
                (p/"manifest.json").is_file() or (strict and ('draft_content.json' in fs or 'draft_meta_info.json' in fs))):
                dirs.clear();continue
            visited.add(p)
            dirs[:]=[n for n in dirs if n.casefold() not in SKIPNAMES and
                     (not strict or n.casefold() not in ('proxy','proxies','cache','缓存','预览缓存')) and
                     not any(x in n for x in ["同名成套","链接测试_仅","_同名成套_",".media_app_build","同名工作版"]) and entry(p/n)]
            for f in fs:
                if f.startswith(".") or Path(f).suffix.lower() not in EXT:continue
                pth=p/f
                if plain(pth):yield pth

def unique(paths):
    paths=sorted(set(paths), key=lambda x:(len(str(x)),str(x)))
    if not paths:return None
    if len(paths)>1:
        if len({q.stat().st_size for q in paths})!=1 or len({digest(q) for q in paths})!=1:return None
    return paths[0]

def group(out,ep,hd=False):
    return out/((str(ep)+"集" if ep else "未识别集数")+("超分素材" if hd else "原素材"))

def save_meta(p,m):
    tmp=p.with_name(uuid.uuid4().hex+".tmp")
    tmp.write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding="utf8")
    os.replace(tmp,p)

def write_report(f,headers,records):
    def clean(x):
        v=str(x)
        return "'"+v if v[:1] in {"=","+","-","@"} else v
    with f.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(headers)
        for row in records:writer.writerow([clean(x) for x in row])

def collect(projects,out,roots=(),eps="",prefix="",suffix="",*,refresh=False,searcher=None):
    from draft_paths import reconnect,remember
    out=out.resolve()
    old=plain_json(out/HERE)
    if refresh and old.get('projects') and old.get('rows'):old=reconnect(old)
    projects=sorted({p.absolute() for p in projects})
    live,missing=split_projects(projects)
    same=bool(old) and set(projects)=={Path(p) for p in old.get("projects",[])}
    if refresh:
        require(same and old.get("version")==1 and (old.get("rows") or old.get('timeline_catalog')),"分集索引已更换，请重新打开分集目录。")
    else:
        require(live and not missing,"请选择仍在本机的剪映草稿目录，原草稿可能已改名或移走。")
    require(not any(out==p or p in out.parents for p in projects),"分集目录不能放进草稿内部")
    if out.exists():
        require(entry(out) and (not any(out.iterdir()) or same),"输出目录已有其他内容，请换一个目录")
    selected=epset(eps)
    raw=defaultdict(set)
    origins=defaultdict(set)
    prior={r["name"]:r for r in old["rows"]} if refresh else {}
    numbers={}
    def assigned(name):return numbers.get(name,episode(name))
    for p in missing:emit("跳过暂不可用的草稿",p.name)
    for n,r in prior.items():
        require(Path(n).name==n and Path(n).suffix.lower() in EXT and ":" not in n and type(r["ep"]) is int,
                "分集清单中存在无效文件名或集数，请重新整理。")
        raw[n]  # 缺少草稿也要保留原有条目，但不把旧路径当作当前引用。
        for origin in r.get("source_projects",[]):
            if Path(origin) in missing:origins[n].add(str(origin))
    tabs=[]
    if searcher and searcher.timelines and not missing:
        import timeline_catalog as tc
        emit("按剪映标签顺序读取时间线与片段引用")
        tabs=tc.discover(live,selected,prior,raw,origins,numbers,searcher)
    for folder in live:
        if tabs and not any(t['state']=='unavailable' and t['project']==str(folder) for t in tabs):continue
        labels=numbered_lines(folder)
        for n,p in metadata(folder,searcher):
            if n in getattr(searcher,'asset_paths',{}):continue
            numeric=numeric_video(n)
            if numeric and numeric in labels:numbers[n]=numeric
            if selected and assigned(n) not in selected:continue
            origins[n].add(str(folder))
            if p is not None:raw[n].add(p)
            else:raw[n]
    from local_inventory import PackedInventory
    if searcher:
        searcher.prepare(raw,origins,prior,live,selected,numbers)
        for n in searcher.redundant(raw,prior):raw.pop(n,None)
    emit("核对所选剪映工程的本地视频副本")
    packed=PackedInventory(live,selected)
    originals=defaultdict(list)
    ups=defaultdict(list)
    known={key(Path(n)) for n in raw}
    aliases=set()
    ignore={out,HOME,BASIC,*projects}
    if searcher:
        search=[*roots,*(p.parent for ps in searcher.proof.values() for p in ps),*default_roots()]
        search.extend(Path(r['found']).parent for r in prior.values() if r.get('found') and
                      Path(r['found']).is_absolute() and not r['found'].startswith('\\\\') and
                      not any(q in ignore for q in Path(r['found']).parents))
        search=list(dict.fromkeys(p for p in search if not any(q in ignore for q in p.parents)))
        emit('核对同目录素材、已有归档和常用位置')
    else:search=[*default_roots(),*roots,*(p.parent for ps in raw.values() for p in ps if p.exists())]
    for p in videos(search,ignore,strict=bool(searcher)):
        k=key(p);e=key(p,True,suffix)
        is_hd=(k!=e or re.search(r"超分|视频增强",p.parent.name))
        if is_hd:
            ups[e].append(p)
        else:
            packed.consider(p)
            if k in known:
                originals[p.name.casefold()].append(p)
            elif prefix and p.name.startswith(prefix) and episode(p.name) and (not selected or episode(p.name) in selected):
                aliases.add(p.name)
                originals[p.name.casefold()].append(p)
    for name in aliases:raw[name]
    if searcher:searcher.expand(raw,origins,prior,originals,packed,ignore|set(search),out,assigned)
    packed.integrate(raw,origins,numbers,originals,prior,ups)
    if tabs:
        from split_lineage import exclude_swapped_inputs
        exclude_swapped_inputs(out,live,searcher,raw,prior)
        tc.supplement(searcher,packed,tabs,raw,origins,prior,numbers)
    if searcher and not raw and searcher.unknown and not tabs:
        raise ValueError(f"工程内找到 {len(searcher.unknown)} 个编号视频，但无法确认素材名和集数。已保留全部文件，本次未提交超分。")
    require(raw or tabs,"未找到可确认的分集原片。请检查当前工程是否有本机可用的视频。")
    out.mkdir(exist_ok=True,parents=True)
    rows=[]
    for ep in (selected or {assigned(n) for n in raw}) | {r["ep"] for r in prior.values()} | set(numbers[n] for n in raw if n in numbers):
        for hd in (False,True):
            d=group(out,ep,hd)
            d.mkdir(exist_ok=True)
            require(entry(d),"分集目录含有链接，请检查 "+str(d))
    def store_copy(src,dst):
        if dst.exists():
            require(plain(dst) and digest(dst)==digest(src),"已有同名文件内容不同，未覆盖")
            return
        tmp=dst.parent/(".copy-"+uuid.uuid4().hex+".tmp")
        try:
            backup_file(src,tmp,digest(src))
            require(not dst.exists(),"目标文件已出现")
            os.rename(tmp,dst)
        finally:tmp.unlink(missing_ok=True)
    for name,recorded in sorted(raw.items(),key=lambda it:(assigned(it[0]),it[0])):
        emit("整理 "+name)
        prev=prior.get(name,{})
        ep=prev.get("ep") or assigned(name)
        paths=sorted(recorded)
        current=[p for p in paths if plain(p)]
        hits=list(originals.get(name.casefold(),[]))
        if prev.get("found"):
            previous=Path(prev["found"])
            if (previous.is_absolute() and previous.name==name and plain(previous)
                    and not previous.is_relative_to(out) and previous not in hits):
                hits.append(previous)
        high=ups.get(key(Path(name)),[])
        proof=packed.verified.get(name)
        if searcher:
            src=searcher.choose(name,origins[name],prev,hits,proof)
        else:
            src=unique(current) if current else unique(hits)
            if proof and not current:src=Path(proof['found'])
        hd=unique(high)
        dest=group(out,ep)/name
        alt=group(out,ep,True)
        target=str(paths[0]) if len(paths)==1 else ""
        note=[]
        if proof:note.append(f"工程内 {len(proof['copies'])} 份副本与原片内容一致")
        if name in aliases:note.append("同系列补充，仅归档")
        if len(paths)>1:note.append("工程内同名多路径，需核对")
        elif not paths and not proof and not (searcher and (searcher.local[name] or searcher.proof[name])):note.append("清单只有文件名")
        elif paths and not current:note.append("原路径缺失")
        if searcher:note.append(searcher.notes[name])
        elif not src:note.append("同名多版本" if current or hits else "未找到原片")
        if not hd and high:note.append("超分重名冲突")
        blocked=False
        expected=prev.get("archive","")
        if ep and prev.get('ep')==0 and expected:
            oldfile=group(out,0)/name
            if not src and plain(oldfile) and digest(oldfile)==expected:src=oldfile
            old_hd=group(out,0,True)
            if entry(old_hd) and not high:
                high=[f for f in old_hd.iterdir() if plain(f) and key(f,True,suffix)==key(Path(name))]
                hd=unique(high)
        changed=bool(expected and dest.exists() and (not plain(dest) or digest(dest)!=expected))
        try:
            require(not changed,"归档副本有变动，保留原校验值")
            if src:
                if proof:require(plain(src) and digest(src)==proof['sha'],"原片已变化，请重新搜索")
                if expected and not dest.exists():require(digest(src)==expected,"搜到的文件与原片不符，未重建归档")
                archived=plain(dest) and digest(dest)!=digest(src)
                # Re-indexing after a swap must keep the archived original.
                if archived and any(plain(q) and key(q,True,suffix)==key(Path(name)) and digest(q)==digest(src) for q in alt.iterdir()):
                    note.append("工作文件已经是超分版，保留归档原片")
                else:store_copy(src,dest)
            if hd:
                # 首次归档保留超分的原始命名。重复归档时，避免复制同一文件的不同别名。
                same=[f for f in alt.iterdir() if plain(f) and key(f,True,suffix)==key(Path(name))]
                if not same:store_copy(hd,alt/hd.name)
                elif not any(digest(q)==digest(hd) for q in same):raise ValueError("本地已有不同超分版，请人工保留一版")
                if src and digest(dest)==digest(hd):note.append("现有源文件已是高清")
        except (ValueError,OSError) as e:
            note.append(str(e));blocked=True
        if not hd and high:blocked=True
        if not hd and not high:
            local_hd=[f for f in alt.iterdir() if plain(f) and key(f,True,suffix)==key(Path(name))]
            if len(local_hd)==1:hd=local_hd[0]
        # 搜索不到外部原片时仍可用已核实的归档去匹配分集草稿副本。
        offline_ok=bool(expected and plain(dest) and not changed and not current and not hits and not prev.get("blocked"))
        rows.append(dict(name=name,ep=ep,source_projects=sorted(origins[name]),target=target,paths=list(map(str,paths)),found=str(src or ""),hd=str(hd or ""),
                         archive=expected or (digest(dest) if plain(dest) else ""),note="；".join(note) or "工程路径存在",
                         blocked=blocked or (not src and not offline_ok),source_candidates=list(map(str,set(hits))),enhanced_candidates=list(map(str,set(high)))))
        if proof and not rows[-1]['blocked'] and rows[-1]['archive']==proof['sha']:
            rows[-1]['local_copies']=proof['copies']
            rows[-1]['download_aliases']=proof['aliases']
        if searcher:
            row=rows[-1]
            row['discovery']=searcher.notes[name]
            if src and not row['blocked'] and searcher.local[name]:
                copies=row.setdefault('local_copies',[])
                for p in sorted(searcher.local[name]):
                    if digest(p)!=row['archive']:continue
                    rec=dict(project=str(p.parents[2]),file=p.name)
                    if rec not in copies:copies.append(rec)
    meta=dict(projects=list(map(str,projects)),rows=rows,eps=eps,roots=list(map(str,roots)),prefix=prefix,suffix=suffix,version=1)
    if packed.locals:meta['local_inventory']=packed.summary()
    if tabs:tc.attach(meta,tabs,searcher,out)
    if searcher:
        meta['catalog_checked']=searcher.timelines
        meta['search_version']=2
        meta['expanded_scan']=searcher.scanned
        meta['scan_skipped']=searcher.stop.is_set()
    if refresh and old.get('draft_keys'):meta['draft_keys']=old['draft_keys']
    meta=remember(meta)
    if refresh:
        from split_lineage import preserve
        preserve(old,meta)
    save_meta(out/HERE,meta)
    write_report(out/"分集清单.csv",["集数","素材原名","项目记录路径","搜到源文件","找到的超分","备注"],
                 [(r["ep"],r["name"]," | ".join(r["paths"]),r["found"],r["hd"],r["note"])for r in rows])
    for ep in sorted(set(r["ep"] for r in rows)):
        rr=[r for r in rows if r["ep"]==ep]
        emit(f"{ep or '未识别'} 集    收集 {sum(bool(r['archive']) for r in rr)} / {len(rr)}    发现超分 {sum(bool(r['hd']) for r in rr)}")
    emit("已整理到",out)
    return meta

def refresh_index(out,data,*,searcher=None):
    from draft_paths import reconnect
    data=reconnect(data)
    return collect([Path(p) for p in data["projects"]],out,[Path(p) for p in data.get("roots",[])],
                   data.get("eps",""),data.get("prefix",""),data.get("suffix",""),refresh=True,searcher=searcher)
