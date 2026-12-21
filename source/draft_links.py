"""Read-only project labels. Nothing in this module selects a write target."""
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

from project_index import drafts, entry, episode, plain_json, timeline_number, combined
from draft_names import draft_name

@dataclass(frozen=True)
class Reference:
    folder:Path
    meaning:str
    note:str=""
    offline:bool=False

@dataclass(frozen=True)
class Context:
    caption:str
    refs:tuple
    uncertain:bool=False
    named_folder:Path|None=None

    @property
    def label(self):
        return self.caption.replace('{title}',draft_name(self.named_folder)) if self.named_folder else self.caption

    @property
    def tip(self):
        return "\n\n".join(f"{r.meaning}  ·  {r.folder.name if r.offline else draft_name(r.folder)}"+(f"  ·  {r.note}" if r.note else "")+
                           "\n"+str(r.folder) for r in self.refs) or "没有已确认的剪映工程"

def timelines(folder):
    """Only live timeline IDs, independent of the name chosen for the draft folder."""
    try:
        base=folder/"Timelines"
        if not entry(folder) or not entry(base):return ()
        data=plain_json(base/"project.json")
        if not isinstance(data,dict) or not isinstance(data.get("timelines"),list):return ()
        result=[]
        for row in data["timelines"]:
            if not isinstance(row,dict) or row.get("is_marked_delete"):continue
            name=str(row.get("name") or "").strip()
            key=str(row.get("id") or "").strip().casefold()
            if not key:continue
            number=timeline_number(name)
            result.append((key,number,name))
        return tuple(result)
    except OSError:return ()

def contexts(meta,references,available=None):
    """Separate indexed sources from split drafts. Never link by folder name alone."""
    files=defaultdict(set)
    saved=defaultdict(set)
    for row in meta["rows"]:
        ep=row["ep"]
        files[ep].add(row["name"].casefold())
        saved[ep].update(Path(v) for v in row.get("source_projects",[]) if isinstance(v,str))
    original=list(dict.fromkeys(Path(v) for v in meta["projects"]))
    online=[p for p in original if p in references]
    offline=[p for p in original if p not in references]
    sources={p:timelines(p) for p in online}
    anchors=defaultdict(set)
    for p,stream in sources.items():
        for key,ep,name in stream:
            if ep and ep in files:anchors[key].add(ep)
    # Duplicate timeline IDs with conflicting labels cannot identify a single episode.
    by_id={key:next(iter(eps)) for key,eps in anchors.items() if len(eps)==1}
    singles=defaultdict(dict)
    if by_id:
        if available is None:
            try:available=drafts()
            except OSError:available=[]
        for p in sorted(set(available)|set(online)):
            if (p.name.startswith('拆分测试-') or (p/'.jy_preview_owner.json').is_file()) and p not in online:continue
            stream=sources[p] if p in sources else timelines(p)
            if not stream:continue
            if any(combined(n) for _,_,n in stream):continue
            labelled={e for _,e,_ in stream if e}
            linked={by_id[k] for k,_,_ in stream if k in by_id}
            if len(linked)!=1:continue
            ep=next(iter(linked))
            if labelled and labelled!={ep}:continue
            if not labelled and len(stream)>1:continue
            singles[ep][p]=next((n for k,_,n in stream if by_id.get(k)==ep),"")
    def old(p,reason="原路径不可用"):
        return Reference(p,"整理来源",reason,True)
    allrefs=[Reference(p,"整理来源") for p in online]+[old(p) for p in offline]
    if len(online)==1:overall="来源 {title}"
    elif online:overall=f"{len(online)} 个来源工程"
    else:overall="无可用来源"
    if offline:overall+=f" · {len(offline)} 离线"
    result={None:Context(overall,tuple(allrefs),not online,online[0] if len(online)==1 else None)}
    for ep,names in files.items():
        refs=[]
        primary=singles[ep]
        for p,title in primary.items():
            meaning="分集工程 · 整理来源" if p in online else "分集工程"
            refs.append(Reference(p,meaning,"时间线 "+(title or "编号相符")))
        matches=[]
        for p,stream in sources.items():
            if p in primary:continue
            title="、".join(n for _,number,n in stream if ep and (number==ep or ep in combined(n)))
            numbered=any(e for _,e,_ in stream)
            overlap=names & references[p]
            if title or (not numbered and (overlap or p in saved[ep])):
                detail=("时间线 "+title if title else
                        f"素材名匹配 {len(overlap)} 条" if overlap else "整理时记录")
                matches.append(Reference(p,"整理来源",detail))
        refs.extend(matches)
        for p in offline:
            if p in saved[ep]:refs.append(old(p))
        if not refs and len(original)==1:
            p=original[0]
            refs.append(old(p) if p in offline else Reference(p,"整理来源","本集时间线未确认"))
        candidates=list(primary) or [r.folder for r in matches]
        if len(candidates)==1:
            label="{title}"
        elif candidates:
            label=f"{len(candidates)} 个"+("分集工程" if primary else "来源工程")
        elif len(refs)==1 and refs[0].offline:
            label="离线 · "+refs[0].folder.name
        else:label="工程待核对"
        result[ep]=Context(label,tuple(refs),len(candidates)!=1,candidates[0] if len(candidates)==1 else None)
    return result
