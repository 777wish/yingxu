"""剪映超分替换助手。只处理用户选中的素材目录，不编辑剪映草稿。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata

import sys
BASE = Path(sys.executable).parent if getattr(sys,"frozen",False) else Path(__file__).resolve().parents[2]
HOME = Path(os.environ["LOCALAPPDATA"])/"ShuoConform"/"映序" 
BACKUPS = HOME / "备份"
EXT = {".mp4", ".mov", ".m4v"}
STOP = "跳过"
READY = "可替换"
DONE = "已相同"
MISSING = "缺超分"
EXTRA = "缺原片"
COLLIDE = "重名"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def norm(s):
    # 保留版本数字、横线和标题。仅统一全半角、空格、下划线及大小写。
    return re.sub(r"[\s_]+","",unicodedata.normalize("NFKC",s).casefold())

def key(p, enhanced=False, suffix=""):
    s = p.stem
    if enhanced:
        if suffix and s.casefold().endswith(suffix.casefold()):
            s=s[:-len(suffix)]
        else:
            s=re.sub(r"[\s_]*视频增强[A-Za-z]?(?:_[12]K)?$","",s,flags=re.I)
    return norm(s),p.suffix.lower()

def plain(p):
    return p.is_file() and not p.is_symlink() and not (getattr(p.stat(), "st_file_attributes",0)&0x400)

def stamp(p):
    a=p.stat()
    return a.st_size,a.st_mtime_ns,a.st_ino

from film import compare

@dataclass
class Pair:
    status:str
    name:str
    info:str
    src:Path|None=None
    old:str=""
    new:str=""

def scan(work,high,suffix="",match="",notify=None,include=None,recorded=None):
    work,high=work.resolve(strict=True),high.resolve(strict=True)
    require(work.is_dir() and high.is_dir() and not work.samefile(high),"请选择两个不同的文件夹")
    def table(root,is_high):
        items=defaultdict(list)
        for p in root.iterdir():
            if p.suffix.lower() in EXT and norm(match) in norm(p.stem):
                items[key(p,is_high,suffix)].append(p)
        return items
    left,right=table(work,False),table(high,True)
    for original,result in (recorded or {}).items():
        k=key(original)
        if not right.get(k) and left.get(k)==[original] and key(result,True)==k:
            right[k].append(result)
    rows=[]
    for k in sorted(left.keys()|right.keys()):
        if include is not None and k not in include: continue
        orig,hds=left.get(k,[]),right.get(k,[])
        if len(orig)>1 or len(hds)>1:
            rows.append(Pair(COLLIDE,"、".join(x.name for x in orig+hds),"同一标识有多个文件，未选择"))
            continue
        if not orig:
            rows.append(Pair(EXTRA,hds[0].name,"未找到同名工作文件"))
            continue
        a=orig[0]
        if not hds:
            rows.append(Pair(MISSING,a.name,"维持原样"))
            continue
        b=hds[0]
        if notify:notify(a.name)
        try:
            require(plain(a) and plain(b),"链接或非普通文件")
            before=stamp(a),stamp(b)
            old,new=digest(a),digest(b)
            if old==new:
                require(before==(stamp(a),stamp(b)),"检查时文件有变动")
                rows.append(Pair(DONE,a.name,"内容完全相同",b,old,new))
                continue
            info=compare(a,b)
            require(before==(stamp(a),stamp(b)),"检查时文件有变动")
            rows.append(Pair(READY,a.name,info,b,old,new))
        except Exception as exc:
            rows.append(Pair(STOP,a.name,str(exc)))
    return rows
