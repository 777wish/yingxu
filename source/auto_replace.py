"""Approved per-clip write scope for 视频超分 → 原素材. Never infer a path from a search result."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import film, media_access, studio
import actual_refs
import project_index as pi
from draft_links import timelines
from pair_recovery import stable_digest
from verify_media import HOME, READY, Pair, plain, digest, require


@dataclass(frozen=True)
class Binding:
    kind:str
    paths:tuple
    identity:tuple
    draft_id:tuple=()

    @property
    def label(self):
        return self.kind+(f" × {len(self.paths)}" if len(self.paths)>1 else "")


def safe_target(p,project):
    require(p.is_absolute() and not str(p).startswith("\\\\") and p.suffix.lower()==".mp4" and ":" not in p.name
            and plain(p) and p.resolve(strict=True)==p,"目标必须是未重定向的本地 MP4 文件")
    require(not any(p.is_relative_to(root) for root in (HOME,pi.BASIC,project) if root)
            and not any((parent/pi.HERE).is_file() for parent in p.parents),
            "保留工具归档和备份。请从分集项目中选择原片，或取消自动替换。")

def check_output(x):
    folder=x.output_dir
    clip=x.clip or x.paired_clip
    require(clip and folder.is_absolute() and clip.dest.parent==folder
            and pi.entry(folder) and folder.resolve(strict=True)==folder,
            "自定结果目录已变化，请重新选择")
    require(folder!=clip.src.parent and not folder.is_relative_to(HOME)
            and not any((d/f).is_file() for d in (folder,*folder.parents) for f in pi.KNOWN),
            "请选择独立于原素材、备份和剪映工程的结果目录")
    require(not any(p.parent==folder for p in (x.manual_paths or ((x.target,) if x.target else ()))),
            "结果与替换文件不能放在同一个目录")
    require(not any(d.name.endswith("集原素材") or d.name=="未识别集数原素材" for d in (folder,*folder.parents)),
            "不能将超分结果存到原素材目录")


def check_clip(x):
    clip=x.clip or x.paired_clip
    require(clip and clip.kind=="原素材" and not x.approval and x.sha,"只允许自动替换已选择的原素材")
    src,dest=clip.src,clip.dest
    if not x.clip:
        require(x.project and (x.folder or x.manual_paths) and dest==x.hd and digest(src)==x.sha,"已配对文件发生改变")
    require(src.suffix.lower()==dest.suffix.lower()==".mp4","增强结果为 MP4，其他格式请取消自动替换后另存")
    require(plain(src) and src.is_absolute() and src.resolve()==src and dest.is_absolute()
            and dest.parent.resolve()==dest.parent and src.parent!=dest.parent,
            "素材或结果路径无效，请重新选择")
    return clip


def resolve(x):
    import timeline_catalog as tc
    clip=check_clip(x)
    if x.output_dir:check_output(x)
    src=clip.src
    draft_id=()
    if x.manual_paths:
        paths=x.manual_paths
        require(len(paths)==len(set(paths)) and len({p.parent for p in paths})==1,
                "同一条素材请选择同一目录内不重复的文件")
        parent=paths[0].parent
        require(parent!=clip.dest.parent,"请将超分结果与待替换文件分开保存")
        require(all(p.stat().st_size==clip.size for p in paths),"所选文件与原片大小不同，未更改")
        kind="手动指定"
        draft_id=(parent.stat().st_dev,parent.stat().st_ino)
    elif x.project is None:
        require(x.folder is None,"未能确定原片位置")
        paths=(src,)
        kind="本地原片"
    else:
        f=x.folder
        require(f and f.is_absolute() and pi.entry(f) and f.resolve()==f
                and any(plain(f/n) for n in pi.KNOWN),"没有唯一可用的剪映工程。请核对工程或取消自动替换。")
        data=studio.load_project(x.project)
        if tc.bound(x.ep):data=tc.project(data)
        rows=[r for r in data['rows'] if r['ep']==x.ep and r['name']==x.name]
        require(len(rows)==1,"分集清单已变化，请重新搜索素材")
        row=rows[0]
        require(not row.get('blocked') and row.get('archive')==x.sha
                and src==studio.archive_dir(x.project,x.ep,rows)/x.name
                and clip.dest.parent==(x.output_dir or pi.group(x.project,row.get('_store_ep',x.ep),True)),"分集原片或保存目录已变化")
        ids=(tc.find(f,x.ep),) if tc.bound(x.ep) else tuple(sorted(k for k,ep,_ in timelines(f) if ep==x.ep))
        if x.from_master:require(len(ids)==1,"总工程内无法唯一确认本集时间线")
        sources={Path(p) for p in row.get('source_projects',data['projects'])}
        require(f in sources or ids,"不能确认当前分集工程与该素材的关系")
        draft_id=(f.stat().st_ino,ids)
        local=pi.local_media(f)
        recorded={r['file'] for r in row.get("local_copies",[]) if Path(r['project'])==f}
        hits=[]
        proof=actual_refs.needed(f,row)
        if proof:
            match=actual_refs.lookup(f,row)
            require(match,"尚未核实实际引用。请在分集首页点「核验引用并替换」，保留原片。")
            kind,path,ver=match
            if tc.bound(x.ep):
                tc.check_shared(data,row,x,path)
            paths=(path,)
            draft_id+=(ver,)
        elif local:
            for p in local.iterdir():
                if p.suffix.lower()==".mp4" and plain(p) and p.stat().st_size==clip.size:
                    if stable_digest(p)[0]==x.sha:hits.append(p)
        if not proof and recorded:
            require({p.name for p in hits}==recorded,"草稿内的原片副本已变化，请重新搜索素材")
        if not proof and hits:
            require(len(hits)==1 or recorded,"草稿含多个未核实的相同副本，请先重新搜索素材")
            kind="草稿副本"
            paths=tuple(sorted(hits))
        elif not proof:
            # Only allow a path recorded both when organizing and in the selected live draft.
            links={p for name,p in pi.metadata(f) if p and name==x.name}
            require(len(links)==1 and row.get('target') and links=={Path(row['target'])},
                    "找不到内容一致的草稿副本或唯一外链。可取消自动替换，先保存超分结果。")
            p=next(iter(links))
            require(not (p.parent.name.lower()=="local" and p.parent.parent.name.lower()=="resources"),
                    "工程引用了其他草稿的内部文件，请单独预检")
            kind="工程外链"
            paths=(p,)
    identities=[]
    for p in paths:
        safe_target(p,x.project)
        require(p!=clip.dest and (p==src or not p.samefile(src)),"目标指向归档原片，已停止")
        if kind!="草稿副本":require(stable_digest(p)[0]==x.sha,"文件内容与所选原片不一致，请检查版本。"+p.name)
        s=p.stat()
        identities.append((s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns))
    return Binding(kind,paths,tuple(identities),draft_id)


def bind(items,project,indexed,direct,report):
    """Called only for an explicit opt-in. Reject a failed match before billing."""
    for x in items:
        report("核对自动替换位置  ·  "+x.name)
        try:
            if x.clip.src in indexed:
                x.ep,x.name,x.folder=indexed[x.clip.src]
                require(project and x.folder,"剪映工程未确定。请核对分集来源或取消自动替换。")
                x.project=project
            else:
                require(x.clip.src in direct,"选中素材的来源已改变，请返回重新选择")
            b=resolve(x)
            x.replacement=b
            x.target=b.paths[0]
            x.evidence=b.label
        except (ValueError,OSError,KeyError,TypeError) as exc:
            x.status="需核对"
            x.detail=str(exc) if isinstance(exc,ValueError) else "无法核对素材位置，请重新搜索或取消自动替换"
    counts=Counter(p for x in items if x.replacement for p in x.replacement.paths)
    for x in items:
        if x.replacement and any(counts[p]>1 for p in x.replacement.paths):
            x.status="需核对";x.detail="多个选项指向同一文件，未提交"


def check_targets(x):
    clip=check_clip(x)
    b=x.replacement
    if x.folder and b.kind in ('导出外链','导出副本','轨道外链','轨道副本','剪映外链','剪映副本'):
        require(resolve(x)==b,'剪映引用或文件已变化，请重新核验。')
    require(b.paths[0]==x.target and len(b.identity)==len(b.paths) and
            (not x.manual_paths or b.paths==x.manual_paths),"替换范围已变化")
    for p,identity in zip(b.paths,b.identity):
        safe_target(p,x.project)
        s=p.stat()
        require(identity==(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns) and (p==clip.src or digest(p)==x.sha),
                "将要替换的原片已变化，请重新核对")


def apply(x):
    clip=x.clip or x.paired_clip
    require(x.auto and x.replacement and x.hd and clip and x.hd==clip.dest and x.hdsha,"未批准自动替换")
    paths=x.replacement.paths
    blocked=media_access.inspect_files(paths,identify=False)
    if blocked.files:
        if set(blocked.files.values())=={"文件被占用"}:
            x.detail=media_access.inspect_files(paths).text()
            return "等待释放"
        raise ValueError(blocked.text())
    x.confirm_source()
    require(plain(x.hd) and x.hdsha!=x.sha and digest(x.hd)==x.hdsha,"超分结果已变动或与原片相同")
    info=film.compare(clip.src,x.hd)
    require(resolve(x)==x.replacement,"剪映工程或文件对应关系已变，保留原片")
    rows=[Pair(READY,p.name,info,x.hd,x.sha,x.hdsha) for p in paths]
    require(all(p.parent==paths[0].parent for p in paths),"同一素材的替换范围不一致")
    studio.commit({paths[0].parent:rows},True)
    require(all(stable_digest(p)[0]==x.hdsha for p in paths),'写入后文件校验失败，请核对备份。')
    if x.folder and x.replacement.kind in ('导出外链','导出副本','轨道外链','轨道副本','剪映外链','剪映副本'):
        import timeline_catalog as tc
        data=studio.load_project(x.project)
        if tc.bound(x.ep):data=tc.project(data)
        row=next(r for r in data['rows'] if (r['ep'],r['name'])==(x.ep,x.name))
        actual_refs.refresh_after(x.folder,row,paths[0],x.replacement.draft_id[-1])
    x.detail=f"已备份并替换 {len(rows)} 份，可从「备份记录」还原"
    return "已回套"
