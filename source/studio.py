"""分集素材向导。CLI 与双击启动共用检查和执行逻辑。"""
from __future__ import annotations
from pathlib import Path
from collections import Counter,defaultdict
from dataclasses import replace
from datetime import datetime
import sys, argparse, os, tempfile, json
from project_index import (collect, TEMPLATE, BASIC, HERE, group, plain_json, epset, drafts,
                           live_targets, local_media, write_report, entry)
from verify_media import (HOME, BACKUPS, READY, STOP, MISSING, COLLIDE, DONE, EXTRA, digest,
                          plain, require, scan, EXT, key)
from swap import approved, history, restore, apply, backup_file, emit, path_input, show, safe_file
import swap
import media_access
import pair_recovery

def load_project(folder):
    data=plain_json(folder/HERE)
    require(data.get("version")==1 and (data.get("rows") or data.get('timeline_catalog')),"请选择工具整理出的分集总目录，里面应有分集清单.csv")
    from project_index import episode_view
    from draft_paths import reconnect,remember
    return episode_view(remember(reconnect(data)))

def archive_dir(folder,ep,rows,hd=False):
    rows=list(rows)
    if rows and '_store_ep' in rows[0]:ep=rows[0]['_store_ep']
    actual=group(folder,ep,hd)
    if any(r.get('_archive_ep')==0 for r in rows) and (not hd or not actual.exists()):
        return group(folder,0,hd)
    return actual

def local_lookup(work,sections,folder,suffix):
    # 剪映打包后的副本通常是随机文件名。只对大小匹配的候选计算完整摘要。
    require(local_media(work.parent.parent)==work,"草稿位置已变动，请重新选择当前的剪映草稿。")
    sizes=set()
    for ep,rows in sections.items():
        names={key(Path(name)) for name in rows}
        for hd in (False,True):
            root=archive_dir(folder,ep,rows.values(),hd)
            if not entry(root):continue
            for p in root.iterdir():
                if key(p,hd,suffix) in names and plain(p):sizes.add(p.stat().st_size)
    result=defaultdict(list)
    for p in work.iterdir():
        if p.suffix.lower() in EXT and plain(p) and p.stat().st_size in sizes:
            result[digest(p)].append(p)
    return result

def checked_work(work):
    d=Path(work)
    require(entry(d) and d.resolve()==d,"工作目录已移动、不可用或有重定向，请重新选择。")
    if d.name.lower()=="local" and d.parent.name.lower()=="resources":
        require(local_media(d.parent.parent)==d,"无法确认这个草稿的本地素材目录，请重新选择。")
        return d,True
    inside=local_media(d)
    if inside:return inside,True
    return d,False

def print_plan(folder,data=None,episodes="",fallback=False,work=None,export=False,full=False,selection=None,save_report=True):
    folder=folder.resolve()
    if not data:data=load_project(folder)
    selected=epset(episodes)
    sections=defaultdict(dict)
    for row in data["rows"]:
        if (not selected or row["ep"] in selected) and (selection is None or (row["ep"],row["name"]) in selection):
            sections[row["ep"]][row["name"]]=row
    require(sections,"没有这些集数的素材")
    # 只有重新读到的原工程路径才作为默认写入位置。
    targets=live_targets(data) if work is None and not export else defaultdict(set)
    hashed=None
    if work is not None and not export:
        work,is_local=checked_work(work)
        if is_local:hashed=local_lookup(work,sections,folder,data.get("suffix",""))
    plans=defaultdict(list)
    report=[]
    missing_folders=set()
    import result_index
    ledger=result_index.records()
    copies=[]
    for e in sorted(sections):
        indexed=sections[e]
        o=archive_dir(folder,e,indexed.values()); h=archive_dir(folder,e,indexed.values(),True)
        require(entry(o) and entry(h),f"缺少原片或超分目录，或目录指向其他位置：{o} / {h}")
        scoped=selection is not None or any('_archive_ep' in item or item.get('download_aliases') for item in indexed.values())
        recorded={}
        for name,obj in indexed.items():
            _,hd=result_index.find(ledger,o/name,obj)
            if hd:recorded[o/name]=hd
        rows=scan(o,h,data.get("suffix",""),notify=lambda s:emit("校验 "+s),include={key(Path(n)) for n in indexed} if scoped else None,recorded=recorded)
        summary=Counter()
        seen=set()
        for r in rows:
            obj=indexed.get(r.name)
            recovered=None
            if obj and r.status==DONE and r.src and not export:
                # Verify the real work file again. Never rely on the preview's result.
                resolved=pair_recovery.resolve(obj,o/r.name,r.src,location=work,
                    local=hashed is not None,suffix=data.get("suffix",""),
                    other=pair_recovery.other_hashes(data["rows"],e,r.name))
                r=resolved.pair
                if r.status==READY:
                    recovered=resolved
                    if hashed is not None and resolved.draft_file and resolved.draft_file not in hashed[r.old]:
                        hashed[r.old].append(resolved.draft_file)
            status=r.status
            detail=r.info
            target=None
            if obj:
                seen.add(r.name)
                p=o/r.name
                if r.status not in (EXTRA,COLLIDE) and plain(p):
                    if obj["archive"] and digest(p)==obj["archive"]:
                        if (not obj["blocked"] or recovered) and r.status==READY:
                            copies.append((e,r.name,r.src,r.new))
                        else:
                            copies.append((e,r.name,p,obj["archive"]))
                    else:
                        status=STOP
                        detail="归档副本有变动，未用它写入"
            if status==READY:
                if obj is None or (obj["blocked"] and not recovered):
                    status=STOP;detail="未登记或来源存在冲突，须核对"
                elif not export:
                    possible=targets[r.name]
                    if hashed is not None:
                        options=hashed.get(r.old,[])+hashed.get(r.new,[])
                        if len(options)==1 and options[0].suffix.lower()==Path(r.name).suffix.lower():
                            target=options[0]
                            detail+="，草稿副本与已核对的原片内容一致" if recovered else "，草稿内副本与归档的 SHA-256 一致"
                        else:
                            status=STOP
                            detail="草稿内有多个相同副本，未选择" if len(options)>1 else "草稿内没有与原片或超分版完全一致的同格式视频"
                    elif work is not None:
                        target=work/r.name
                        detail+="，指定工作目录"
                    elif len(possible)>1:
                        status=STOP;detail="草稿内同名多路径，请明确指定工作目录"
                    elif len(possible)==1 and plain(next(iter(possible))):
                        target=next(iter(possible))
                    elif obj["found"] and Path(obj["found"]).name.casefold()==r.name.casefold():
                        candidate=Path(obj["found"])
                        missing_folders.add(str(candidate.parent))
                        if fallback and plain(candidate) and (not possible or possible=={Path(obj["target"])}):
                            target=candidate
                            detail+="，已指定使用搜索到的目录"
                        else:
                            status="待确认路径"
                            detail="请确认工作目录或选择分集草稿。搜到 "+str(candidate)
                    else:
                        status=STOP;detail="没有可靠的工作路径"
                    if target:
                        if not target.is_absolute() or not plain(target) or (hashed is None and target.name!=r.name):
                            status=STOP;detail="目标缺失或名称不同"
                        elif (target.resolve().is_relative_to(folder) or target.resolve().is_relative_to(HOME)
                              or target.resolve().is_relative_to(BASIC) or (target.parent.parent/HERE).is_file()):
                            status=STOP;detail="不写入归档或备份目录"
                        elif target.resolve().parent!=target.parent or target.is_symlink():
                            status=STOP;detail="目标存在目录重定向，请核对"
                        else:
                            current=digest(target)
                            if current==r.new:
                                status=DONE;detail="工作文件已是此超分版"
                            elif current!=r.old:
                                status=STOP;detail="当前工作文件与归档原片不一致，保留当前文件"
                    if status==READY:
                        require(target is not None,"找不到替换目标")
                        plans[target.parent].append(replace(r,name=target.name))
            if status!=MISSING or full:
                emit(f"  [{status}] {r.name}  {detail}")
            summary[status]+=1
            report.append([e,r.name,status,str(target or ""),str(r.src or ""),detail])
        for name in set(indexed)-seen:
            summary["未入库"]+=1
            report.append([e,name,"未入库","","",indexed[name]["note"]])
        emit(f"{e or '未识别'} 集  "+"   ".join(f"{k} {v}" for k,v in summary.items()))
    # 两条素材即使内容完全一样，也绝不能写入同一个工作文件两次。
    counts=Counter(d/r.name for d,batch in plans.items() for r in batch)
    clashes={p for p,n in counts.items() if n>1}
    if clashes:
        for d in list(plans):
            plans[d]=[r for r in plans[d] if d/r.name not in clashes]
            if not plans[d]:del plans[d]
        for row in report:
            if row[2]==READY and Path(row[3]) in clashes:
                row[2]=STOP;row[5]="多条原片指向同一个目标，全部保留"
    report_path=folder/("成套检查.csv" if export else "替换预检.csv")
    if save_report:
        write_report(report_path,["集数","原名","状态","替换目标","超分文件","核对说明"],report)
        emit("核对清单",report_path)
    if missing_folders:
        emit("注意：搜索结果无法证明剪映正在引用它。只在工作路径确实吻合时选用。")
    return plans,copies,report


def make_set(dest,copies):
    require(copies,"无可用文件")
    dest=dest.resolve()
    require(not dest.exists(),"输出目录已存在。请选择新目录，避免覆盖。")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".jy_staging_") as tmp:
        for ep,name,source,sha in copies:
            target=Path(tmp)/(str(ep)+"集" if ep else "未识别集数")/name
            target.parent.mkdir(exist_ok=True)
            backup_file(source,target,sha)
        require(not dest.exists(),"输出目录已存在")
        os.rename(tmp,dest)
    emit("同名工作副本已生成",dest,"共",len(copies),"条，不修改剪映引用和已有文件。")


def commit(plans,yes=False,base=BACKUPS):
    count=sum(map(len,plans.values()))
    if not count:
        emit("当前没有可直接替换的文件。")
        return
    emit("\n即将原位替换",count,"条。以下是实际写入位置。")
    for d,todo in plans.items():
        emit("  ",d)
        for r in todo:emit("      ",r.name)
    emit("无超分、同内容和冲突项保留。按工作目录分别备份到",base)
    if not approved(yes):return
    media_access.ensure_available(media_access.targets(plans))
    jobs=[]
    try:
        for path,todo in plans.items():
            job=apply(path,todo,base)
            if job:jobs.append(job)
    except BaseException:
        for j in reversed(jobs):
            try:restore(j,plain_json(j/"manifest.json"))
            except Exception as exc:emit("需检查备份",j,exc)
        raise
    emit("替换完成，已逐文件比对。还原编号",", ".join(j.name for j in jobs))


