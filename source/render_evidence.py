"""Detect actual inputs of the Jianying service writing this specific isolated MP4."""
import time,threading,re
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
import draft_render as dr
from verify_media import plain, require
from project_index import plain_json
import ctypes as ct,ctypes.wintypes as wt
from pathlib import Path
import os
import media_access as ma


def pids(p):
    h=ma.k.CreateFileW(str(p),0x80,7,None,3,0x80,None)
    if h==ct.c_void_p(-1).value:return ()
    try:
        buf=(ct.c_size_t*130)();io=(ct.c_size_t*2)()
        result=ct.windll.ntdll.NtQueryInformationFile(wt.HANDLE(h),ct.byref(io),ct.byref(buf),ct.sizeof(buf),47)
        if result or buf[0]>129:return ()
        return tuple(buf[1:1+buf[0]])
    finally:ma.k.CloseHandle(h)


def export_role(pid,exe):
    # Only query already observed Jianying processes. No process arguments are retained.
    if pid in (0,4,os.getpid()):return False
    app=dr.image_path(pid)
    if app.name.casefold()!=exe.name.casefold() or not app.is_relative_to(exe.parent):return False
    class Text(ct.Structure):
        _fields_=[('size',wt.USHORT),('capacity',wt.USHORT),('data',ct.c_void_p)]
    k=ct.WinDLL('kernel32')
    k.OpenProcess.restype=wt.HANDLE
    h=k.OpenProcess(0x1000,False,pid)
    if not h:return False
    try:
        b=ct.create_string_buffer(65536+64)
        if ct.windll.ntdll.NtQueryInformationProcess(wt.HANDLE(h),60,b,ct.sizeof(b),None):return False
        v=Text.from_buffer(b)
        if not v.data or not ct.addressof(b)<=v.data<=ct.addressof(b)+len(b)-v.size:return False
        cmd=ct.wstring_at(v.data,v.size//2).casefold()
        return bool(re.search(r'(?:^|[\s"])--service-name="?export_service(?:\.|["\s]|$)',cmd))
    finally:ma.k.CloseHandle(h)

class Observation:
    def __init__(self,candidates):
        # observed file -> corresponding original path (the snapshot is disposable)
        self.candidates=candidates
        self.hits=defaultdict(list)
        self.error=False
        self.output=None

    def sample(self,job,stop,exe):
        allowed={}
        while not stop.wait(.05):
            data=plain_json(job/'capture.json')
            if data:break
        else:return
        self.output=Path(data['target'])
        editor=int(data['editor'])
        require(editor>0 and self.output.parent==dr.preview_directory() and
                self.output.suffix.lower()=='.mp4' and self.output not in self.candidates,'预览输出异常')
        def check(path):
            for pid in set(pids(path))-{editor,os.getpid(),0,4}:
                if pid not in allowed:
                    allowed[pid]=export_role(pid,exe)
                if allowed[pid]:
                    if len(self.hits[path,pid])<3:self.hits[path,pid].append(time.monotonic())
        # Only poll the explicit set of files during this isolated render.
        with ThreadPoolExecutor(max_workers=12) as pool:
            while not stop.is_set():
                list(pool.map(check,[self.output,*self.candidates]))
                if stop.wait(.05):break

    @contextmanager
    def track(self,job,exe):
        end=threading.Event()
        def watch():
            try:self.sample(job,end,exe)
            except Exception:self.error=True
        thread=threading.Thread(target=watch,daemon=True)
        thread.start()
        try:yield
        finally:
            end.set();thread.join(8)
            require(not thread.is_alive() and not self.error,'无法核对本次导出进程，未执行替换。')

    def proven(self,result):
        require(self.output==result and plain(result) and result.stat().st_size>0,'未核对成片输出位置。')
        # Some releases publish the output only after closing a staging file.
        # In that case use the unique isolated export_service, never the editor.
        owners={pid for (p,pid),v in self.hits.items() if v}
        require(len(owners)==1,'未能唯一识别写入成片的剪映导出进程，保留原片。')
        pid=next(iter(owners))
        return {real for path,real in self.candidates.items()
                if len(self.hits.get((path,pid),()))>=3}
