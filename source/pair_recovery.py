"""Read-only repair of a duplicated HD reference in the original media archive.

An archive copy is never a write target. Only a successful independent comparison
may supply the old-file hash for normal preflight and transactional replacement.
"""
from dataclasses import dataclass
from collections import defaultdict
from pathlib import Path
import re
import av
import film
from verify_media import plain, stamp, digest, key, require, Pair, READY, DONE, STOP
from project_index import local_media, metadata

CHECKING="查找原片"
RECOVERED="已找回原片"
REVIEW="需选草稿"
OTHER="草稿另版"

@dataclass(frozen=True)
class Result:
    pair:Pair
    original:Path|None=None
    draft_file:Path|None=None

def linked_folders(view):
    if not view:return []
    return list(dict.fromkeys(r.folder for r in view.refs
                if not r.offline and r.meaning.startswith("分集工程") and local_media(r.folder)))

def profile(p):
    with av.open(str(p)) as f:
        require(len(f.streams.video)==1,"无法确认唯一视频轨")
        return film.info(f.streams.video[0])

def candidate_profile(p,hi):
    w,h,_,t,n=profile(p)
    W,H,_,T,N=hi
    return (0<w<W and 0<h<H and abs(t-T)<.1 and (not n or not N or n==N))

def stable_digest(p):
    from scan_fast import fingerprint
    mark=stamp(p)
    value=fingerprint(p,digest)
    require(mark==stamp(p),"检查期间素材发生变化")
    return value,mark

def usable(p):
    try:
        return (p.is_absolute() and not str(p).startswith("\\\\") and plain(p)
                and p.resolve(strict=True)==p)
    except (OSError,ValueError):return False

def version_map(pairs,root):
    """Return unambiguous version hints only, never a replacement instruction."""
    groups=defaultdict(list)
    for name,a,b in pairs:
        stem,ext=key(Path(name))
        m=re.fullmatch(r"(.+)-(\d{1,2})",stem)
        if m:groups[m[1],ext].append((name,m[2],a,b))
    groups=[g for g in groups.values() if len(g)>1]
    if not groups or not root:return {}
    try:
        if local_media(root.parent.parent)!=root:return {}
        wanted=set()
        for g in groups:
            for name,v,a,b in g:
                for p in (a,b):
                    if p and usable(p):wanted.add(p.stat().st_size)
        local=defaultdict(set)
        for p in root.iterdir():
            if p.suffix.lower() not in (".mp4",".mov",".m4v") or not usable(p):continue
            size=p.stat().st_size
            if size in wanted:local[size].add(stable_digest(p)[0])
        result={}
        for g in groups:
            matches=[]
            for name,v,a,b in g:
                for p in (a,b):
                    if p and usable(p):
                        digests=local.get(p.stat().st_size)
                        if digests and stable_digest(p)[0] in digests:
                            matches.append((name,v))
                            break
            if len(matches)==1:
                for name,v,a,b in g:result[name]=matches[0]
        return result
    except (OSError,ValueError):return {}

def named_inputs(obj,folders):
    name=obj["name"]
    paths=[obj.get("target"),obj.get("found"),*obj.get("paths",[]),*obj.get("source_candidates",[])]
    for folder in folders:
        paths.extend(p for n,p in metadata(folder) if p and key(Path(n))==key(Path(name)))
    for value in paths:
        if not value:continue
        p=Path(value)
        if key(p)==key(Path(name)) and usable(p):yield p

def other_hashes(rows,ep,name):
    """Never infer a renamed draft file from a copy registered to another clip."""
    return {r["archive"] for r in rows if r.get("archive") and r["ep"]==ep and r["name"]!=name}

def resolve(obj,archive,high,folders=(),*,location=None,local=False,suffix="",other=()):
    """A selected work directory takes precedence over all search results."""
    name=obj["name"]
    def conflict(msg):return Result(Pair(STOP,name,msg))
    try:
        require(usable(archive) and usable(high),"归档或超分文件已移动，请刷新。")
        require(archive.name==name and key(archive)==key(high,True,suffix),"文件名或版次不一致。")
        ah,am=stable_digest(archive)
        hh,hm=stable_digest(high)
        require(ah==obj.get("archive") and ah==hh,"归档校验值已变化，已保留现场。")
        if obj.get("blocked"):
            alternatives=[Path(v) for v in obj.get("enhanced_candidates",[]) if v]
            if any(usable(p) and stable_digest(p)[0]!=hh for p in alternatives):
                return conflict("存在不同的高清版本，请先核对超分目录。")
            if "超分重名冲突" in obj.get("note",""):
                return conflict("超分版重名，需先确认唯一高清版本。")
        if location is not None and local:
            require(local_media(location.parent.parent)==location,"草稿本地目录已变化。")
            folders=[location.parent.parent]
        source_paths=set(named_inputs(obj,folders))
        local_files=set()
        if location is not None and not local:
            target=location/name
            if not usable(target):return conflict("指定目录没有对应原片，请确认工作位置。")
            local_files.add(target)
        else:
            for folder in folders:
                root=local_media(folder)
                if root:
                    for f in root.iterdir():
                        if f.suffix.lower()==archive.suffix.lower() and usable(f):local_files.add(f)
        hi=profile(high)
        groups=defaultdict(list)
        complete=[]
        failures=[]
        # An explicitly selected draft may contain only random local filenames.
        # Use metadata to prune work, never to establish a match.
        candidates=local_files if location is not None else local_files|source_paths
        for p in sorted(candidates):
            try:
                if p.stat().st_size==hm[0] and stable_digest(p)[0]==hh:
                    if p in local_files:complete.append(p)
                    continue
                if not candidate_profile(p,hi):continue
                sig,mark=stable_digest(p)
                if sig in other:
                    if p in source_paths:failures.append("原片内容属于另一条已登记素材")
                    continue
                groups[sig].append((p,mark))
            except (ValueError,OSError,av.error.FFmpegError):
                if p in source_paths or p in local_files:failures.append("候选文件无法读取")
        valid=[]
        for sig,items in groups.items():
            p,mark=next(((p,s) for p,s in items if p in local_files),items[0])
            try:
                detail=film.compare(p,high,all_frames=True)
                require(mark==stamp(p) and hm==stamp(high),"核对期间文件发生了变化。")
                local_hits=[f for f,s in items if f in local_files and stamp(f)==s]
                valid.append((sig,p,local_hits,detail,mark))
            except (OSError,ValueError,av.error.FFmpegError) as exc:
                failures.append(str(exc) if isinstance(exc,ValueError) else "视频核对失败")
        require((am,hm)==(stamp(archive),stamp(high)),"归档或高清文件已变化，请重新预检。")
        in_project=[row for row in valid if row[2]]
        if complete:
            if in_project or len(complete)>1:
                return conflict("草稿内有多份匹配文件，无法唯一确定替换位置。")
            return Result(Pair(DONE,name,"所选工程内已是同一超分版，无需重复替换。"),draft_file=complete[0])
        if in_project:valid=in_project
        if not valid:
            if failures:return conflict("候选原片未通过核对。"+failures[0])
            if location is not None:return conflict("指定位置没有匹配的低清原片，请确认草稿或工作目录。")
            return conflict("原片归档与高清版相同，未匹配到低清原片。可选择草稿预检。")
        if len(valid)!=1:return conflict("多个不同版本均通过画面核对，请指定唯一的剪映工作位置。")
        sig,source,hits,detail,mark=valid[0]
        if len(hits)>1:return conflict("草稿内存在多份相同原片，无法确认唯一目标。")
        require(mark==stamp(source),"原片已变化，请刷新。")
        info="已找回原片，"+detail
        return Result(Pair(READY,name,info,high,sig,hh),source,hits[0] if hits else None)
    except (OSError,ValueError,av.error.FFmpegError) as e:
        return conflict(str(e) if isinstance(e,ValueError) else "文件不可读，请检查目录或文件占用。")
