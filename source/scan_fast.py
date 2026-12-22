"""Short-lived, read-only snapshots. Never carry a draft snapshot into a write."""
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

_scope=ContextVar('yingxu_read_pass',default=None)

@contextmanager
def snapshot():
    if _scope.get() is not None:
        yield
        return
    token=_scope.set({})
    try:yield
    finally:_scope.reset(token)

def reading(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        with snapshot():return fn(*args,**kwargs)
    return run

def once(fn):
    @wraps(fn)
    def run(*args):
        cache=_scope.get()
        if cache is None:return fn(*args)
        k=(fn,args)
        if k not in cache:cache[k]=fn(*args)
        return cache[k]
    return run

def ordered_map(fn,values,workers=4):
    values=list(values)
    if len(values)<2:return list(map(fn,values))
    with ThreadPoolExecutor(max_workers=min(workers,len(values)),thread_name_prefix='yx-read') as pool:
        return list(pool.map(fn,values))

# A warm fingerprint is a preview optimization, never an approval or a write guard.
_hashes=OrderedDict()
_lock=Lock()
def fingerprint(path,read):
    if _scope.get() is None:return read(path)
    def state():
        s=path.stat()
        return path,s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns
    before=state()
    if not before[2]:return read(path)
    with _lock:
        cached=_hashes.get(before)
        if cached is not None:
            _hashes.move_to_end(before)
            return cached
    value=read(path)
    if state()!=before:raise ValueError('读取期间文件已发生变化，请重新检查。')
    with _lock:
        _hashes[before]=value
        if len(_hashes)>1024:_hashes.popitem(last=False)
    return value
