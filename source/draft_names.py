"""Jianying home titles are display data. The directory remains the draft identity."""
from functools import lru_cache
from pathlib import Path
import os
import re
from project_index import plain_json

REGISTRY=Path(os.getenv("LOCALAPPDATA",""))/"JianyingPro/User Data/Projects/com.lveditor.draft/root_meta_info.json"

def version(path=None):
    path=path or REGISTRY
    try:
        info=path.stat()
        return path,info.st_mtime_ns,info.st_size,info.st_ino
    except OSError:
        return path,None

def _clean(value):
    if not isinstance(value,str) or re.search(r'[\x00-\x1f]',value):return ''
    return value.strip()

@lru_cache(maxsize=4)
def _index(mark):
    data=plain_json(mark[0])
    rows=data.get('all_draft_store') if isinstance(data,dict) else None
    if not isinstance(rows,list):return {}
    latest={}
    for row in rows:
        if not isinstance(row,dict) or row.get("draft_is_invisible") or row.get("tm_draft_removed") not in (None,0,'0',''):continue
        raw=_clean(row.get('draft_fold_path'))
        title=_clean(row.get('draft_name'))
        if not raw or not title:continue
        path=Path(raw)
        if not path.is_absolute() or '..' in path.parts:continue
        try:when=int(row.get('tm_draft_modified') or 0)
        except (TypeError,ValueError):when=0
        if path not in latest or when>latest[path][0]:latest[path]=(when,title)
    return {p:record[1] for p,record in latest.items()}

@lru_cache(maxsize=256)
def _local(mark):
    if mark[1] is None:return ''
    data=plain_json(mark[0])
    return _clean(data.get('draft_name')) if isinstance(data,dict) else ''

def draft_name(folder):
    folder=Path(folder)
    return _index(version()).get(folder) or _local(version(folder/'draft_meta_info.json')) or folder.name

def suggested_name(folder):
    """Propose one valid path component only, never a path supplied by a title."""
    title=draft_name(folder)
    if (not title or len(title)>110 or re.search(r'[\\/:*?"<>|]',title) or
            title.endswith('.') or title in ('.','..') or Path(title).is_reserved()):
        return folder.name
    return title

def watch_names(widget,refresh):
    """Refresh labels in place when Jianying saves its home index."""
    from PySide6.QtCore import QTimer
    previous=version()
    def check():
        nonlocal previous
        if not widget.isVisible():return
        current=version()
        if current==previous:return
        # Jianying may briefly truncate or replace the file during a save.
        if current[1] is None or not _index(current):return
        previous=current
        refresh()
    timer=QTimer(widget)
    timer.timeout.connect(check)
    if hasattr(widget,'finished'):widget.finished.connect(timer.stop)
    timer.start(1200)
    return timer
