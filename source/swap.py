"""Windows 命令行界面和可恢复的素材交换。"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid
import time
import media_access

from verify_media import (BACKUPS, EXT, HOME, READY, STOP, COLLIDE, DONE, MISSING, digest,
                          plain, require, scan)


def emit(*args):
    if sys.stdout is not None: print(*args, flush=True)


def safe_file(folder, name):
    require(Path(name).name == name and Path(name).suffix.lower() in EXT and ":" not in name,
            "不是素材文件名")
    result=folder/name
    require(plain(result), f"文件缺失或是链接，已停止：{result}")
    return result


def assert_sha(p, expected):
    require(plain(p) and digest(p)==expected, f"文件已变化或校验不符，停止操作：{p}")


def put_manifest(folder, meta, state):
    meta["state"]=state
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=folder,delete=False) as stream:
        json.dump(meta,stream,indent=2,ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name,folder/"manifest.json")


def backup_file(src,dst,expected):
    with src.open("rb") as reader,dst.open("xb") as out:
        shutil.copyfileobj(reader,out,1024*1024)
        out.flush()
        os.fsync(out.fileno())
    assert_sha(dst,expected)


def swap_file(src,dest,expected_before,expected_after):
    # 临时文件与目标同盘，不就地改写。剪映占用或文件被移动时，原件仍在。
    tmp=dest.parent/(".jy-"+uuid.uuid4().hex+".part")
    try:
        backup_file(src,tmp,expected_after)
        for delay in (0.12,0.32,0):
            assert_sha(dest,expected_before)
            try:
                os.replace(tmp,dest)
                break
            except PermissionError as exc:
                if delay:
                    time.sleep(delay)
                    continue
                media_access.ensure_available([dest])
                raise ValueError(f"系统不允许替换此视频，请检查文件夹写入权限或稍后重试。\n\n{dest}") from exc
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def exclusive(folder):
    # Windows 句柄关闭时自动清理锁，包括中途退出。
    path=folder/".jy_media_replace.lock"
    flags=os.O_CREAT|os.O_EXCL|os.O_RDWR|getattr(os,"O_TEMPORARY",0)
    try:
        fd=os.open(path,flags,0o600)
    except FileExistsError as e:
        raise ValueError("该目录正在执行其他替换任务。") from e
    try:
        yield
    finally:
        os.close(fd)
        if os.name!="nt":
            path.unlink(missing_ok=True)


def show(rows):
    for r in rows:
        emit(f"[{r.status}] {r.name}   {r.info}")
    emit("合计",len(rows),"  ","   ".join(f"{k} {v}" for k,v in Counter(r.status for r in rows).items()))


def apply(work,rows,base=BACKUPS):
    todo=[r for r in rows if r.status==READY]
    if not todo:
        emit("没有可替换项，未写入任何素材。")
        return None
    work=work.resolve(strict=True)
    with exclusive(work):
        media_access.ensure_available(safe_file(work,r.name) for r in todo)
        need=sum((work/r.name).stat().st_size for r in todo)
        temporary=sum(r.src.stat().st_size for r in todo)
        base.mkdir(exist_ok=True,parents=True)
        same_volume=base.stat().st_dev==work.stat().st_dev
        require(shutil.disk_usage(base).free>need+(temporary if same_volume else 0)
                and shutil.disk_usage(work).free>temporary,"暂存及备份空间不足")
        job=base/(datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:6])
        job.mkdir()
        originals=job/"原片"
        originals.mkdir()
        meta={"version":1,"folder":str(work),"files":[]}
        for r in todo:
            p=safe_file(work,r.name)
            assert_sha(r.src,r.new)
            backup_file(p,originals/r.name,r.old)
            meta["files"].append({"name":r.name,"old":r.old,"new":r.new,"source":str(r.src),
                                  "check":r.info,"old_mtime":p.stat().st_mtime_ns})
        put_manifest(job,meta,"已备份")
        emit("备份已核对",job)
        try:
            media_access.ensure_available(work/r.name for r in todo)
            for r in todo:
                dest=work/r.name
                swap_file(r.src,dest,r.old,r.new)
                assert_sha(dest,r.new)
                emit("已替换",r.name)
            put_manifest(job,meta,"已替换")
        except BaseException:
            emit("写入中断，正在回退本批仍能安全还原的项目。")
            try:
                undo_locked(work,job,meta)
            except Exception as exc:
                emit("请保留备份并检查未还原项",job,exc)
            raise
        return job


def undo_locked(work,job,meta):
    pending=[]
    for a in meta["files"]:
        name=a["name"]
        try:
            p=safe_file(work,name)
            b=safe_file(job/"原片",name)
            now=digest(p)
            if now==a["old"]:
                continue
            require(now==a["new"],"替换后又被修改，保留当前文件")
            assert_sha(b,a["old"])
            swap_file(b,p,a["new"],a["old"])
            assert_sha(p,a["old"])
            os.utime(p,ns=(p.stat().st_atime_ns,a["old_mtime"]))
            emit("已还原",name)
        except (OSError,ValueError) as exc:
            pending.append(name)
            emit("跳过",name,exc)
    put_manifest(job,meta,"部分待核对" if pending else "已还原")
    return pending


def history(base=BACKUPS):
    result=[]
    for f in sorted(base.glob("*/manifest.json"),reverse=True):
        try:
            meta=json.loads(f.read_text(encoding="utf8"))
            if meta["version"]==1 and Path(meta["folder"]).is_absolute() and meta["files"]:
                result.append((f.parent,meta))
        except (ValueError,OSError,TypeError,KeyError) as exc:
            emit("无法读备份记录",f,exc)
    return result


def restore(job,meta):
    work=Path(meta["folder"]).resolve(strict=True)
    with exclusive(work):
        media_access.ensure_available(safe_file(work,f["name"]) for f in meta["files"])
        changed=undo_locked(work,job,meta)
        require(not changed, f"有 {len(changed)} 个文件需核对，备份已保留。")
        emit("这一批已还原，备份仍保留。")

def export_set(work,rows,target):
    work=work.resolve(strict=True)
    target=target.resolve()
    require(not target.exists(),"另存目录已存在，请指定一个新目录")
    require(all(r.status!=COLLIDE for r in rows),"有重名，先消除歧义再另存")
    choices={r.name:r for r in rows if r.status in (READY,STOP,MISSING,DONE)}
    require(choices,"工作目录没有可整理的素材")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".jy_export_",dir=target.parent) as tmp:
        for n,r in choices.items():
            cur=safe_file(work,n)
            source=r.src if r.status==READY else cur
            if r.status==READY:
                assert_sha(cur,r.old)
            backup_file(source,Path(tmp)/n,r.new or digest(cur))
            emit("使用超分" if r.status==READY else "沿用工作文件",n)
        require(not target.exists(),"另存目录已出现，停止")
        os.rename(tmp,target)
    emit("另存完成",target)


def path_input(prompt):
    x=input(prompt).strip().strip('"').strip("'")
    require(x,"未指定目录")
    return Path(x).expanduser().resolve()


def parser():
    a=argparse.ArgumentParser(description="剪映工作素材批量替换。无参数启动中文菜单。")
    s=a.add_subparsers(dest="cmd",required=True)
    for cmd in ("check","apply","export"):
        p=s.add_parser(cmd,help={"check":"仅检查","apply":"备份后原位替换","export":"生成独立同名文件夹"}[cmd])
        p.add_argument("work",type=Path,help="草稿引用的工作目录")
        p.add_argument("high",type=Path,help="超分目录")
        p.add_argument("--suffix",default="",help="自定义新增文件名后缀，不含扩展名")
        p.add_argument("--match",default="",help="只处理名称包含该内容的文件")
        if cmd=="apply":p.add_argument("--yes",action="store_true",help="已确认替换")
        if cmd=="export":p.add_argument("target",type=Path,help="新的输出目录")
    s.add_parser("list",help="列出备份批次")
    p=s.add_parser("restore",help="按批次还原")
    p.add_argument("job")
    p.add_argument("--yes",action="store_true")
    return a



def approved(yes):
    return yes is True
