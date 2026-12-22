"""User-requested native exports. No physical input, desktop switching or clipboard."""
import ctypes as ct, ctypes.wintypes as wt, os, sys, subprocess, time, json, uuid, re, shutil, hashlib, threading
from pathlib import Path
from project_index import local_media,entry,plain_json,drafts
from draft_names import draft_name
from verify_media import plain,stamp,require,digest

CACHE=Path(os.getenv('LOCALAPPDATA',''))/'ShuoConform'/'成片预览'

def preview_directory():
    # Never accept the last interactive export location. Select a dedicated
    # directory inside the local cache, and verify it before clicking export.
    from PySide6.QtCore import QStandardPaths
    path=CACHE/'剪映导出'
    desktop=Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation))
    require(path.is_absolute() and len(path.drive)==2 and path.resolve()==path
            and not path.is_relative_to(desktop.resolve()) and not path.is_relative_to(Path.home()/'Desktop'),
            '预览目录不能位于桌面、网络盘或重定向目录。')
    path.mkdir(parents=True,exist_ok=True)
    require(entry(path) and path.resolve()==path,'无法使用本机预览目录。')
    return path

def revision(folder):
    require(entry(folder) and folder.resolve()==folder,"剪映工程路径已变化")
    files=[folder/n for n in ("draft_content.json","draft_info.json","Timelines/project.json")]
    files.append(folder/'timeline_layout.json')
    files+=list((folder/'Timelines').glob('*/draft_content.json'))
    files+=list((folder/'Timelines').glob('*/draft_info.json'))
    files=[p for p in files if plain(p)]
    require(files,"找不到本地剪映工程")
    h=hashlib.sha256(os.fsencode(str(folder)))
    from actual_refs import preview_inputs
    h.update(preview_inputs(folder))
    for p in sorted(files):
        h.update(os.fsencode(str(p)));h.update(digest(p).encode())
    for media in (folder/'Resources',folder/'ai_material'):
        if not entry(media):continue
        for p in sorted(media.rglob('*')):
            if p.suffix.lower() in ('.mp4','.m4v','.mov','.avi','.mp3','.flac','.aac','.m4a','.wav','.png','.jpg') and plain(p):
                h.update(os.fsencode(str(p)));h.update(str(stamp(p)).encode())
    return h.hexdigest()

def cached(folder,root=CACHE):
    ver=revision(folder)
    return cached_version(root,ver),ver

def cached_version(root,ver):
    if not re.fullmatch('[a-f0-9]{64}',ver):return None
    meta=plain_json(root/ver/'preview.json')
    if isinstance(meta,dict) and meta.get("version")==ver:
        path=root/ver/meta.get("file","")
        if path.parent==root/ver and plain(path) and path.resolve()==path and digest(path)==meta.get("digest"):return path
    return None

def release_stage(path,before):
    if path.parent!=CACHE/'剪映导出' or not re.fullmatch(r'(?:[2-9]{10}|Preview_[0-9a-f]{12})\.mp4',path.name):return
    try:
        if plain(path) and path.resolve()==path and path.parent==preview_directory() and before==stamp(path):path.unlink()
    except (OSError,ValueError):pass

def save_preview(folder,ver,source,root=CACHE,*,tag=""):
    require(revision(folder)==ver,"剪映工程在渲染时发生变化，请重新预览。")
    require(plain(source) and source.suffix.lower() in ('.mp4','.mov'),"剪映没有返回可播放的成片。")
    import av
    with av.open(str(source)) as f:
        require(len(f.streams.video)==1 and f.duration and f.duration>0 and next(f.decode(video=0),None) is not None,"成片暂时无法播放")
    dst=root/ver
    dst.mkdir(exist_ok=True,parents=True)
    path=dst/((tag+'_' if tag else '')+folder.name+'_'+uuid.uuid4().hex[:8]+source.suffix)
    before=stamp(source)
    with source.open('rb') as reader,path.open('xb') as writer:shutil.copyfileobj(reader,writer,1024*1024)
    sha=digest(path)
    require(stamp(source)==before and sha==digest(source) and revision(folder)==ver,"渲染文件或草稿发生变化，请重新预览。")
    meta=dst/(uuid.uuid4().hex+'.tmp')
    meta.write_text(json.dumps(dict(version=ver,file=path.name,digest=sha)),encoding="utf-8")
    os.replace(meta,dst/'preview.json')
    release_stage(source,before)
    return path,ver

def find_exe():
    import winreg
    found=[]
    for k in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(k,r"Software\Microsoft\Windows\CurrentVersion\App Paths\JianyingPro.exe") as key:
                found.append(Path(winreg.QueryValue(key,None).strip('"')))
        except OSError:pass
    found += [Path(root)/'JianyingPro'/'JianyingPro.exe' for root in (os.environ['LOCALAPPDATA'],'D:/','C:/Program Files','C:/')]
    return next((v for v in found if v.is_absolute() and v.name.casefold()=='jianyingpro.exe' and plain(v)),None)

def jy_running():
    names=subprocess.check_output(['tasklist.exe','/FI','IMAGENAME eq JianyingPro.exe','/FO','CSV','/NH'],creationflags=0x08000000,timeout=12)
    return b'jianyingpro.exe' in names.lower()

class Start(ct.Structure):
    _fields_=[('size',wt.DWORD),('reserved',wt.LPWSTR),('desk',wt.LPWSTR),('title',wt.LPWSTR),('arr',wt.DWORD*8),('show',wt.WORD),('n',wt.WORD),('data',wt.LPVOID),('handles',wt.HANDLE*3)]
class Proc(ct.Structure):
    _fields_=[('proc',wt.HANDLE),('thread',wt.HANDLE),('pid',wt.DWORD),('tid',wt.DWORD)]

def isolated(args,name,cancel,stopfile,notify,timeout=2100):
    user=ct.WinDLL('user32',use_last_error=True);kernel=ct.WinDLL('kernel32',use_last_error=True)
    user.CreateDesktopW.restype=wt.HANDLE
    user.CreateDesktopW.argtypes=[wt.LPCWSTR,wt.LPCWSTR,wt.LPVOID,wt.DWORD,wt.DWORD,wt.LPVOID]
    handle=user.CreateDesktopW(name,None,None,0,0x01ff,None)
    require(handle,"当前 Windows 会话无法创建独立渲染桌面。")
    si=Start();si.size=ct.sizeof(si);si.desk=name
    pi=Proc()
    try:
        cmd=ct.create_unicode_buffer(subprocess.list2cmdline(list(map(str,args))))
        if not kernel.CreateProcessW(None,cmd,None,None,False,0x08000000,None,None,ct.byref(si),ct.byref(pi)):raise ct.WinError(ct.get_last_error())
        start=time.monotonic();last=''
        while kernel.WaitForSingleObject(wt.HANDLE(pi.proc),350)==258:
            if cancel.is_set() or time.monotonic()-start>timeout:
                if not stopfile.exists():stopfile.touch()
                if time.time()-stopfile.stat().st_mtime>15:raise ValueError("渲染已停止等待，未提交超分。")
            value=plain_json(stopfile.with_name('status.json')).get('step','')
            if value and value!=last:notify(value);last=value
        code=wt.DWORD()
        kernel.GetExitCodeProcess(wt.HANDLE(pi.proc),ct.byref(code))
        return code.value
    finally:
        for raw in [pi.thread,pi.proc]:
            if raw:kernel.CloseHandle(wt.HANDLE(raw))
        user.CloseDesktop(wt.HANDLE(handle))

def current_line(folder):
    data=plain_json(folder/'Timelines/project.json')
    layout=plain_json(folder/'timeline_layout.json')
    if not isinstance(data,dict) or not isinstance(layout,dict):return {}
    key=str(layout.get("activeTimeline") or data.get("main_timeline_id") or "").casefold()
    hits=[t for t in data.get("timelines",[]) if not t.get("is_marked_delete") and str(t.get("id","")).casefold()==key]
    return hits[0] if key and len(hits)==1 else {}

def unique_title(folder,locked_only=False):
    title=draft_name(folder).casefold()
    relevant=(p for p in drafts() if not locked_only or (p/'.locked').is_file())
    return [p for p in relevant if draft_name(p).casefold()==title]==[folder]

def opened(folder):
    return (folder/'.locked').is_file() and unique_title(folder,locked_only=True)

def editor_start():
    """Ignore lock files left by old sessions when displaying the current project."""
    if os.name!='nt' or not jy_running():return None
    exe=find_exe()
    if not exe:return None
    kernel=ct.windll.kernel32;kernel.OpenProcess.restype=wt.HANDLE
    starts=[]
    for pid in set(dict(windows_here(exe)).values()):
        h=kernel.OpenProcess(0x1000,False,pid)
        if not h:continue
        try:
            times=(ct.c_ulonglong*4)()
            if kernel.GetProcessTimes(wt.HANDLE(h),*(ct.byref(times,i*8) for i in range(4))):
                starts.append(times[0]/1e7-11644473600)
        finally:kernel.CloseHandle(wt.HANDLE(h))
    return min(starts) if starts else None

def editing(folder,start):
    if start is None:return False
    try:return (folder/'.locked').stat().st_mtime>=start-2 and opened(folder)
    except OSError:return False

def confirm_line(folder,lineid):
    now=current_line(folder)
    require(now and str(now.get('id')).casefold()==lineid.casefold(),"剪映当前时间线与选中集数不符，已停止。")
    return now.get("name","")

def render_inputs(folder):
    # The editor can rewrite its internal serialization even if the cuts are unchanged.
    # Keep the cache keyed to exact saved bytes. Never accept an edit or a new timeline.
    from timeline_split import active_lines
    result=[current_line(folder),active_lines(folder)]
    if len(result[1])==1 and plain(folder/'.jy_preview_owner.json'):
        # A temporary one-line copy gets new editor bookkeeping on first open.
        # Validate the actual line identity and media, not those timestamps.
        def identity(row):
            return {key:row.get(key) for key in ('id','name')}
        result=[identity(result[0]),[identity(result[1][0])]]
    for doc in result[1]:
        base=folder/'Timelines'/doc['id']
        for name in ('common_attachment/attachment_id_mapping.json','common_attachment/aigc_aigc_generate.json'):
            p=base/name
            if plain(p):result.append((str(p),digest(p)))
    for base in (folder/'Resources/local',folder/'ai_material'):
        if entry(base):result.extend((str(p),stamp(p)) for p in sorted(base.rglob('*')) if plain(p))
    return result

def render(folder,notify,stop,root=CACHE,*,lineid="",live=False,copy_line=False):
    notify('正在核对工程和本机缓存')
    if lineid and (copy_line or str(current_line(folder).get('id','')).casefold()!=lineid.casefold()):
        require(not live,'剪映正在编辑其他时间线，请重新选集。')
        from preview_copy import render as render_copy
        return render_copy(folder,lineid,notify,stop,root)
    p,ver=cached(folder,root)
    if lineid:confirm_line(folder,lineid)
    if p:return p,ver
    exe=find_exe()
    require(exe,'未找到本机剪映安装目录。')
    require(unique_title(folder),"剪映中有重名工程或该草稿不可用，请先核对草稿。")
    if lineid:confirm_line(folder,lineid)
    if jy_running():
        require(live and lineid and opened(folder),"剪映正在运行。请在预览中选择已经打开的工程与活动时间线，或直接播放本地成片。")
        notify("正在核对剪映当前打开的工程和时间线")
        result=live_render(exe,folder,lineid,notify,stop,ver)
        return save_preview(folder,ver,result,root)
    require(not live,'剪映已退出，请重新预览。')
    require(not stop.is_set(),"已取消预览。")
    # Never render a snapshot taken before the operator saved and left the editor.
    p,ver=cached(folder,root)
    if lineid:confirm_line(folder,lineid)
    if p:return p,ver
    path,after=export_saved(folder,notify,stop,root,ver,lineid)
    return save_preview(folder,after,path,root)

def export_saved(folder,notify,stop,root,ver,lineid,*,observe=None):
    exe=find_exe()
    require(exe and unique_title(folder),'无法唯一定位要预览的剪映工程。')
    require(not jy_running() and not stop.is_set(),'剪映正在使用或预览已取消。')
    if lineid:confirm_line(folder,lineid)
    require(revision(folder)==ver,'剪映草稿已变化，请重新预览。')
    code=uuid.uuid4().hex;desk='Conform_'+code
    task=root/'jobs'/code;task.mkdir(parents=True)
    args=[sys.executable]+([] if getattr(sys,'frozen',False) else [Path(__file__).with_name('desktop.py')])
    args+=['--render-worker',desk,exe,folder,task]
    inputs=render_inputs(folder)
    notify("正在独立桌面准备剪映成片")
    from contextlib import nullcontext
    with observe.track(task,exe) if observe else nullcontext():
        result=isolated(args,desk,stop,task/'stop',notify)
    data=plain_json(task/'status.json')
    require(not stop.is_set(),"已取消预览")
    require(result==0 and data.get('output'),data.get("error") or '本机剪映未返回成片，请检查剪映版本或导出限制。')
    notify("正在校验渲染版本和播放文件")
    require(inputs==render_inputs(folder),'工程的时间线、素材或剪辑记录变动，预览已停止。')
    after=revision(folder)
    if after!=ver:
        require(data.get('stable') and not (folder/'.locked').exists() and not jy_running(),
                '剪映更新了工程，未自动确认本次预览。')
    if lineid:confirm_line(folder,lineid)
    return Path(data['output']),after

def desktop_name():
    user=ct.windll.user32;user.GetThreadDesktop.restype=wt.HANDLE
    h=user.GetThreadDesktop(ct.windll.kernel32.GetCurrentThreadId())
    buf=ct.create_unicode_buffer(256)
    user.GetUserObjectInformationW(wt.HANDLE(h),2,buf,ct.sizeof(buf),ct.byref(wt.DWORD()))
    return buf.value

def image_path(pid):
    k=ct.windll.kernel32;k.OpenProcess.restype=wt.HANDLE
    handle=k.OpenProcess(0x1000,False,pid)
    if not handle:return Path()
    try:
        buf=ct.create_unicode_buffer(32768)
        if k.QueryFullProcessImageNameW(wt.HANDLE(handle),0,buf,ct.byref(wt.DWORD(len(buf)))):return Path(buf.value)
        return Path()
    finally:k.CloseHandle(wt.HANDLE(handle))

def windows_here(exe):
    user=ct.windll.user32
    user.GetThreadDesktop.restype=wt.HANDLE
    desk=wt.HANDLE(user.GetThreadDesktop(ct.windll.kernel32.GetCurrentThreadId()))
    handles=[]
    @ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    def collect(hwnd,_):
        if user.IsWindowVisible(wt.HWND(hwnd)):
            pid=wt.DWORD()
            user.GetWindowThreadProcessId(wt.HWND(hwnd),ct.byref(pid))
            p=image_path(pid.value)
            if p.name.lower()==exe.name.lower() and p.is_relative_to(exe.parent):handles.append((hwnd,pid.value))
        return True
    user.EnumDesktopWindows(desk,collect,0)
    return handles

def worker(name,exe,project,job):
    # No interactive desktop fallback. Resolve all controls inside this instance only.
    if not re.fullmatch(r'Conform_[0-9a-f]{32}',name) or desktop_name()!=name:return 9
    job=Path(job);folder=Path(project)
    if job!=CACHE/'jobs'/name[8:] or Path(exe)!=find_exe() or folder not in drafts():return 10
    def put(**data):(job/'status.json').write_text(json.dumps(data),encoding='utf-8')
    def guard():
        require(not (job/'stop').exists(),'预览已取消')
        require(desktop_name()==name,"渲染环境已变化。")
    if plain(job/'split.json'):
        from split_native import configure,validate_request
        validate_request(folder,job)
        return export_window(exe,folder,job,guard,put,split_action=configure)
    return export_window(exe,folder,job,guard,put)

def live_render(exe,folder,lineid,notify,stop,before):
    import comtypes
    comtypes.CoInitialize()
    try:
        report={}
        def guard():
            require(not stop.is_set(),'已取消预览')
        def put(**data):
            report.update(data)
            if data.get("step"):notify(data["step"])
        code=export_window(exe,folder,None,guard,put,lineid,before)
        require(code==0 and report.get('output'),report.get('error') or '无法从当前窗口生成预览。')
        return Path(report['output'])
    finally:comtypes.CoUninitialize()

def export_window(exe,folder,job,guard,put,lineid="",before="",*,split_action=None):
    own={};live=bool(lineid)
    name=desktop_name()
    title=draft_name(folder)
    try:
        import uiautomation as ui
        def verify_active():
            guard()
            if live:
                require(opened(folder) and revision(folder)==before,'工程或正在打开的文件发生变化，请重新预览。')
                return confirm_line(folder,lineid)
        verify_active()
        if not live:
            require(not jy_running(),"剪映刚被打开，已取消这次渲染。")
            put(step='剪映正在载入工程')
            env={k:v for k,v in os.environ.items() if not k.startswith(('QT_','QML_','PYTHON'))}
            env['QT_ACCESSIBILITY']='1'
            if getattr(sys,'frozen',False):ct.windll.kernel32.SetDllDirectoryW(None)
            try:subprocess.Popen([exe],cwd=str(Path(exe).parent),env=env)
            finally:
                if getattr(sys,'frozen',False):ct.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
        def windows():
            guard()
            result=[]
            for hwnd,pid in windows_here(Path(exe)):
                try:
                    w=ui.ControlFromHandle(hwnd)
                    if w and w.ProcessId==pid:
                        own[hwnd]=pid;result.append(w)
                except Exception:pass
            return result
        def props(c):
            return [str(v).strip() for v in [c.GetPropertyValue(30159),c.Name,c.AutomationId] if v]
        def candidates(depth=5):
            for w in windows():
                for obj,_ in ui.WalkControl(w,includeTop=True,maxDepth=depth):
                    guard()
                    try:v=props(obj)
                    except Exception:continue
                    if v:yield w,obj,v
        def wait_for(pred,msg,limit=75):
            end=time.monotonic()+(min(limit,10) if live else limit)
            while time.monotonic()<end:
                guard()
                matches=[(w,c) for w,c,v in candidates() if pred(v)]
                if len(matches)==1:return matches[0]
                if len(matches)>1:raise ValueError("剪映返回多个相同控件，已停止。")
                time.sleep(.8)
            raise ValueError(msg)
        def trigger(w,c):
            verify_active()
            require(w.NativeWindowHandle in own and c.ProcessId==w.ProcessId and c.IsEnabled,"剪映暂时不可用。")
            try:
                act=c.GetInvokePattern()
                if act and act.Invoke() is not False:return
            except Exception:pass
            require(not live,"此剪映控件未提供后台调用接口，已停止。可以选择本地成片播放。")
            # Local coordinates are derived from the identified accessible control.
            # No focus switching, global keystrokes, physical pointer or clipboard.
            r=c.BoundingRectangle;pt=wt.POINT((r.left+r.right)//2,(r.top+r.bottom)//2)
            hwnd=wt.HWND(w.NativeWindowHandle)
            require(r.width()>1 and r.height()>1 and ct.windll.user32.ScreenToClient(hwnd,ct.byref(pt)),"导出控件不可用。")
            xy=(pt.y<<16)|(pt.x&65535)
            for msg,val in ((0x0200,0),(0x0201,1),(0x0202,0)):
                ct.windll.user32.PostMessageW(hwnd,msg,val,xy)
        # Newer builds expose only the top-level QML windows. Restrict the
        # alternate path to a verified window and a user-requested render.
        from jy_local_export import Session
        session=Session(exe,folder,guard,put,live)
        if not live:session.job=job
        first=session.wait(lambda:session.find('MainWindow_' if live else 'HomePage_'),10 if live else 40,'剪映未就绪，请检查是否有其他对话框。')
        if split_action:
            require(not live and job,'只在独立桌面处理分集副本。')
            from probe_inputs import early_reads
            with early_reads(session):
                return split_action(session,session.open(first))
        if len(ui.ControlFromHandle(first).GetChildren())<=5:
            if live:verify_active()
            main=first if live else session.open(first)
            return session.export(main)
        if live:
            require(not any('ExportOkBtn' in v for a,b,v in candidates(5)),"剪映已有导出窗口，请完成或取消该任务后再试。")
        else:
            require(draft_name(folder)==title and unique_title(folder),'草稿名称已变动或重复，请重新选择。')
            trigger(*wait_for(lambda v:'HomePageDraftTitle:'+title in v or title in v,"剪映无法唯一定位所选草稿。"))
        put(step='正在检查剪映导出选项')
        w,c=wait_for(lambda v:'MainWindowTitleBarExportBtn' in v,"当前版本未开放主窗口导出控件。")
        require(draft_name(folder)==title and opened(folder) and any(title in v or any(x.endswith(':'+title) for x in v) for a,b,v in candidates(6) if a.NativeWindowHandle==w.NativeWindowHandle),"无法确认剪映当前打开的是所选工程。")
        if live:
            line=verify_active()
            require(line and any(line in v or any(s.endswith(':'+line) for s in v) for a,b,v in candidates(8) if a.NativeWindowHandle==w.NativeWindowHandle),'无法核对播放器的时间线名称，未导出。')
        trigger(w,c)
        w,c=wait_for(lambda v:'ExportOkBtn' in v,"未找到剪映导出确认页。",45)
        def export_path():
            choices=[]
            for a,b,v in candidates(8):
                if a.NativeWindowHandle!=w.NativeWindowHandle:continue
                for x in v:
                    match=re.search(r'([a-zA-Z]:[\\/].+\.(?:mp4|mov))$',x,re.I)
                    if match:choices.append(Path(match[1]))
            choices=set(choices)
            return next(iter(choices)) if len(choices)==1 else None
        time.sleep(1)
        unique='Preview_'+(uuid.uuid4().hex[:12] if live else job.name[:12])
        for a,b,v in candidates(8):
            if a.NativeWindowHandle!=w.NativeWindowHandle:continue
            if not live and b.ControlTypeName=='EditControl' and (title in v or any('ExportName' in x for x in v)):
                try:b.GetValuePattern().SetValue(unique)
                except Exception:pass
                break
        time.sleep(1)
        dest=export_path()
        if not dest or dest.parent!=preview_directory():
            from jy_local_export import choose_output
            options=[(a,b) for a,b,v in candidates(8) if a.NativeWindowHandle==w.NativeWindowHandle
                     and any(x in ('ExportPathBtn','ExportFolderBtn','ExportDirectoryBtn','选择导出路径') for x in v)]
            require(len(options)==1,'无法确认剪映导出位置，已停止预览。')
            session.pid=w.ProcessId
            trigger(*options[0])
            dialog=session.wait(lambda:session.find('#32770','请选择导出路径'),8,'剪映未提供导出目录。')
            choose_output(session,dialog,preview_directory())
            dest=session.wait(lambda:(p if (p:=export_path()) and p.parent==preview_directory() else None),5,'无法核对预览目录。')
        require(dest and dest.parent==preview_directory() and dest.stem in (unique,title,confirm_line(folder,lineid) if live else title) and dest.parent.is_dir() and not dest.exists() and not dest.is_relative_to(folder),"剪映导出路径不唯一、同名成片已存在或保存位置不可用。未覆盖文件。")
        put(step="剪映正在渲染完整时间线")
        require(export_path()==dest,'导出路径发生变化，未开始预览。')
        if not live:capture(job,dest,w.ProcessId)
        trigger(w,c)
        end=time.monotonic()+1800
        initial=time.monotonic()
        while time.monotonic()<end:
            guard()
            require(dest.exists() or time.monotonic()-initial<120,"剪映未开始写入预期成片，请检查导出格式或权限。")
            if dest.is_file() and dest.stat().st_size:
                if any("ExportSucceedCloseBtn" in v or "导出成功" in v or "已导出" in v for _,_,v in candidates(7)):
                    before=stamp(dest);time.sleep(1.2)
                    if stamp(dest)==before:
                        put(output=str(dest));return 0
            time.sleep(2)
        raise ValueError("剪映未报告导出成功，未提交超分。")
    except Exception as e:
        if split_action and not isinstance(e,ValueError):
            step=plain_json(job/'status.json').get('step') or '读取剪映窗口'
            put(error=f'{step}时发生错误（{type(e).__name__}）。',window_error=True)
        else:
            put(error=str(e) if isinstance(e,ValueError) else '剪映未提供可用的导出控件，未提交超分。')
        return 1
    finally:
        if not live and desktop_name()==name and name.startswith("Conform_"):
            for _ in range(5):
                here=windows_here(Path(exe))
                if not here and not jy_running():break
                for handle,pid in here:
                    current=wt.DWORD();hw=wt.HWND(handle)
                    ct.windll.user32.GetWindowThreadProcessId(hw,ct.byref(current))
                    if current.value==pid and ct.windll.user32.IsWindowEnabled(hw):
                        ct.windll.user32.PostMessageW(hw,0x10,0,0)
                time.sleep(1.65)

def capture(job,dest,pid):
    require(dest.parent==preview_directory() and not dest.exists(),'无法核实当前预览位置。')
    (job/'capture.json').write_text(json.dumps(dict(target=str(dest),editor=pid)),encoding='utf8')
