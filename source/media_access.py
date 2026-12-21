"""只读检查 Windows 的共享冲突。不会关闭进程、删除文件或更改权限。"""
from __future__ import annotations
import os
import stat
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path


if os.name=="nt":
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
    k.CreateFileW.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.CloseHandle.restype=w.BOOL


def problem(path):
    try:
        info=path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return "文件已移动"
    except OSError:
        return "无法读取"
    attrs=getattr(info,"st_file_attributes",0)
    if not stat.S_ISREG(info.st_mode) or attrs & 0x400:
        return "文件类型异常"
    if attrs & 1:
        return "文件为只读"
    if os.name!="nt":
        return ""
    # 申请重命名所需的 DELETE 访问权，只打开已存在的文件，立即释放。
    # 不使用 FILE_FLAG_DELETE_ON_CLOSE，也不写入数据。
    h=k.CreateFileW(str(path),0x10000,0,None,3,0x00200000,None)
    if h==c.c_void_p(-1).value:
        code=c.get_last_error()
        if code in (32,33,1224):return "文件被占用"
        if code in (2,3):return "文件已移动"
        if code==5:return "拒绝写入"
        return f"无法打开（系统错误 {code}）"
    k.CloseHandle(h)
    return ""


class Process(c.Structure):
    _fields_=[("pid",w.DWORD),("start",w.FILETIME)]


class App(c.Structure):
    _fields_=[("process",Process),("name",w.WCHAR*256),("service",w.WCHAR*64),
              ("kind",w.DWORD),("status",w.ULONG),("session",w.DWORD),("restartable",w.BOOL)]


def owners(paths):
    """Restart Manager 只查询占用方，查询失败仍按文件本身的状态阻止写入。"""
    if not paths or os.name!="nt":return ()
    try:
        rm=c.WinDLL("rstrtmgr")
        session=w.DWORD()
        if rm.RmStartSession(c.byref(session),0,c.create_unicode_buffer(33)):return ()
        try:
            names=(w.LPCWSTR*len(paths))(*map(str,paths))
            if rm.RmRegisterResources(session,len(paths),names,0,None,0,None):return ()
            capacity,need,reason=w.UINT(128),w.UINT(),w.DWORD()
            items=(App*capacity.value)()
            if rm.RmGetList(session,c.byref(need),c.byref(capacity),items,c.byref(reason)):return ()
            names=set()
            for item in items[:capacity.value]:
                title=item.name or f"进程 {item.process.pid}"
                if "jianyingpro" in title.lower() or "剪映" in title:title="剪映"
                names.add(title)
            return tuple(sorted(names))
        finally:
            rm.RmEndSession(session)
    except (OSError,AttributeError):
        return ()


@dataclass(frozen=True)
class Blocked:
    files: dict
    apps: tuple=()

    def text(self):
        if not self.files:return ""
        if "文件被占用" in self.files.values():
            n=sum(v=="文件被占用" for v in self.files.values())
            who="、".join(self.apps[:3]) or "其他程序"
            tip="请保存工程并完全退出剪映。" if "剪映" in self.apps else "请先关闭正在使用这些视频的程序。"
            return f"{who}正在占用 {n} 条视频。"+tip
        reason=next(iter(self.files.values()))
        if reason in ("文件为只读","拒绝写入"):
            return reason+"。请核对目录权限和文件属性，确认视频未被其他程序占用。"
        return reason+"。请重新选择工作位置并预检。"

    def details(self):
        return "\n".join(f"{v}  {p}" for p,v in self.files.items())


def inspect_files(paths,identify=True,previous=None):
    files={}
    for path in dict.fromkeys(map(Path,paths)):
        msg=problem(path)
        if msg:files[path]=msg
    busy=[p for p,msg in files.items() if msg=="文件被占用"]
    apps=()
    if busy and identify:apps=owners(busy)
    elif busy and previous and files==previous.files:apps=previous.apps
    return Blocked(files,apps)


def targets(plans):
    return [d/r.name for d,rows in plans.items() for r in rows if r.status=="可替换"]


def ensure_available(paths):
    blocked=inspect_files(paths)
    if blocked.files:
        first=next(iter(blocked.files))
        raise ValueError(f"{blocked.text()}\n\n{first}\n\n处理后再重新检查。")
