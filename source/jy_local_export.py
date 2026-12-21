"""Local fallback for Jianying 12.0.5 when QML does not expose child elements.
Uses only verified client windows. No global clicks, keystrokes, clipboard or switching desktops.
"""
import ctypes as ct,ctypes.wintypes as wt, time,hashlib,re,secrets
from pathlib import Path
from PySide6.QtGui import QImage
from PySide6.QtCore import QStandardPaths
import draft_render as dr
from verify_media import require,plain,stamp
from project_index import plain_json

# Only non-personal control pixels, 100% scaling. Refuse different layouts.
SHAPES={"search":[916,514,22,22,"2df45aa5dd20eeb4afc3"],"home":[241,514,76,25,"8c9fafbc247e8b4e8470"],"open":[1768,16,52,19,"bbcde81792fe62e6043d"],"fields":[355,52,86,100,"060e927508fb4886c8de"],"folder":[600,128,19,19,"94786a747360781ee567"],"video":[379,183,52,20,"f9ce746849d0f7bf8a11"],"format":[454,331,40,16,"12b01c6730851f71c9a5"],"cloud":[359,500,15,14,"3f7e2acbf70a68c116d4"],"enhance":[589,221,33,14,"ba594b65951d2766d885"],"confirm":[475,686,64,15,"9302705570c95e41ba70"],"audio":[378,552,55,21,"834cabd13638cbcfa8ca"]}
def sig(im,x,y,w,h):
    r=im.copy(x,y,w,h).convertToFormat(QImage.Format_RGB32)
    return hashlib.sha256(bytes(r.constBits())).hexdigest()[:20]
def fits(im,key):
    x,y,w,h,value=SHAPES[key]
    if key=="open":x+=im.width()-1936
    return sig(im,x,y,w,h)==value

def draft_bar(im,searching=False):
    """The optional recommendations above Local drafts change its vertical offset."""
    if im.width()!=1168 or im.height()!=780:return None
    x,_,w,h,label=SHAPES['home']
    sx,_,sw,sh,icon=SHAPES['search']
    matches=[]
    for top in range(35,im.height()-166):
        if sig(im,x,top,w,h)!=label:continue
        if (sig(im,sx,top,sw,sh)==icon)==searching:continue
        if searching and im.pixelColor(699,top+6).red()>20:continue
        matches.append(top+1 if searching else top)
    return matches[0] if len(matches)==1 else None

def picture(handle):
    u=ct.WinDLL('user32');g=ct.WinDLL('gdi32')
    for f in (u.GetWindowDC,g.CreateCompatibleDC,g.CreateCompatibleBitmap,g.SelectObject):f.restype=wt.HANDLE
    win=wt.HWND(handle);rc=wt.RECT()
    require(u.GetWindowRect(win,ct.byref(rc)),"无法读取剪映窗口尺寸。")
    w,h=rc.right-rc.left,rc.bottom-rc.top
    require(0<w*h<=20000000,"剪映窗口不可用。")
    dc=wt.HDC(u.GetWindowDC(win));canvas=wt.HDC(g.CreateCompatibleDC(dc))
    bitmap=wt.HANDLE(g.CreateCompatibleBitmap(dc,w,h))
    initial=wt.HANDLE(g.SelectObject(canvas,bitmap))
    try:
        require(u.PrintWindow(win,canvas,2),'无法检查剪映导出选项。')
        bits=ct.create_string_buffer(w*h*4)
        require(g.GetBitmapBits(bitmap,len(bits),bits)==len(bits),'剪映画面不完整。')
        return QImage(bits.raw,w,h,w*4,QImage.Format_RGB32).copy()
    finally:
        g.SelectObject(canvas,initial);g.DeleteObject(bitmap);g.DeleteDC(canvas);u.ReleaseDC(win,dc)

# At 100% scale in the checked 12.0.5 export window each digit has a 5x8
# central raster with a 6 px advance. Read the whole field including unused
# space; never join partial reads or guess a filename. Only 2..9 are issued.
# Each pair packs the columns, top pixel first, at two brightness thresholds.
TITLE_SHAPES={
    (0x438589f971,0x038589d161):'2', (0x439191ef4e,0x429191eb04):'3',
    (0x1c34e4ff04,0x0c1444ff04):'4', (0xf3f1919f8e,0x3291919b04):'5',
    (0x7edb919b8e,0x3e4191910e):'6', (0x80879ef0c0,0x80839ce080):'7',
    (0x6ff191fb6e,0x6e9191916e):'8', (0x798989ff7c,0x718989ca38):'9',
}
TITLE_LENGTH=10
def read_numeric_field(field):
    if field.width()!=175 or field.height()!=22:return None
    # Exclude rounded borders. A caret, placeholder, truncated word or suffix
    # makes the field unreadable. No OCR engine or external process is needed.
    rows=[]
    for y in range(3,19):
        row=[(field.pixel(x,y)>>16)&255 for x in range(175)]
        if not 7<=y<15:
            if max(row[4:171])>85:return None
        else:rows.append(row)
    if any(max(r[4:8])>85 for r in rows):return None
    out=[]
    for x in range(9,165,6):
        if all(max(r[x:x+5])<=85 for r in rows):
            if any(max(r[x:171])>85 for r in rows):return None
            return ''.join(out)
        low=high=0
        for col in range(x,x+5):
            for row in rows:
                low=(low<<1)|(row[col]>90)
                high=(high<<1)|(row[col]>130)
        value=TITLE_SHAPES.get((low,high))
        if value is None:return None
        out.append(value)
    return None

def digits(im):
    if im.width()!=640 or im.height()!=720 or not fits(im,'fields'):return None
    return read_numeric_field(im.copy(448,90,175,22))

def confirm_target(img,target):
    stem=target.stem
    require(target.suffix=='.mp4' and len(stem)==TITLE_LENGTH and all(ch in '23456789' for ch in stem)
            and digits(img)==stem,'剪映导出标题已变动，未开始导出。请重试预览。')
    require(not target.exists() and not any(target.parent.glob(stem+'.*')),'同名文件已存在，已停止导出，未覆盖文件。')

def checkmovie(path,expected=0):
    import av
    with av.open(str(path)) as f:
        require(f.streams.video and f.duration and f.duration>0,"剪映未导出视频。")
        if expected:require(abs(f.duration-expected)<250000,"成片时长与剪映登记的时长不符，请检查是否选了局部导出。")
        require(next(f.decode(video=0),None) is not None,"无法读取成片。")
        if f.duration>2000000:
            f.seek(f.duration-1000000)
            require(next(f.decode(video=0),None) is not None,"读取不到成片结尾。")
        return f.duration

def choose_output(session,dialog,path):
    """Use only the verified native picker. No global keyboard or clipboard."""
    import uiautomation as ui
    require(path==dr.preview_directory(),'预览目录已变化。')
    session.verify(dialog)
    win=ui.ControlFromHandle(dialog)
    def controls():
        fields=[];confirm=[]
        for node,_ in ui.WalkControl(win,includeTop=False,maxDepth=9):
            if node.ControlTypeName=='EditControl' and (node.AutomationId=='1152' or node.Name.rstrip(':：') in ('文件夹','Folder')):
                fields.append(node)
            if node.AutomationId=='1' and node.ControlTypeName=='ButtonControl':confirm.append(node)
        if len(fields)==len(confirm)==1:return fields[0],confirm[0]
    field,button=session.wait(controls,5,'无法核对剪映文件夹输入框，已取消预览。')
    session.verify(dialog)
    pattern=field.GetValuePattern()
    pattern.SetValue(str(path))
    time.sleep(.25)
    require(Path(pattern.Value)==path and button.IsEnabled,'预览目录设置未生效，已取消导出。')
    session.verify(dialog)
    button.GetInvokePattern().Invoke()
    session.wait(lambda:not ct.windll.user32.IsWindow(wt.HWND(dialog)),6,'剪映未确认预览文件夹。')
    time.sleep(.55)

class Session:
    def __init__(self,exe,folder,guard,put,live=False):
        self.exe=Path(exe);self.folder=folder;self.guard=guard;self.put=put;self.live=live
        self.line=dr.current_line(folder)
        self.project_title=dr.draft_name(folder)
        self.desk=dr.desktop_name()
        self.pid=None
    def windows(self):
        import uiautomation as ui
        self.guard()
        for h,pid in dr.windows_here(self.exe):
            if self.pid and self.pid!=pid:continue
            try:
                o=ui.ControlFromHandle(h)
                if o and o.ProcessId==pid:yield h,o
            except Exception:pass
    def find(self,kind,title=None):
        hits=[]
        for h,o in self.windows():
            try:
                match=o.ClassName.startswith(kind) and (not title or o.Name==title)
            except Exception:
                # QML replaces transient controls during startup. Invalidate this
                # sample rather than treating it as proof of a unique target.
                return None
            if match:hits.append(h)
        if len(hits)==1:return hits[0]
    def wait(self,fn,n,msg):
        end=time.monotonic()+n
        while time.monotonic()<end:
            self.guard();v=fn()
            if v:return v
            time.sleep(.45)
        raise ValueError(msg)
    def verify(self,h):
        self.guard()
        require(dr.desktop_name()==self.desk and dict(dr.windows_here(self.exe)).get(h)==self.pid,'剪映窗口已变化。')
        if self.live:
            require(dr.opened(self.folder) and dr.current_line(self.folder)==self.line,'活动工程已变化。')
    def click(self,h,x,y):
        self.verify(h)
        u=ct.windll.user32;hw=wt.HWND(h);rc=wt.RECT();pt=wt.POINT()
        require(u.IsWindowEnabled(hw) and u.GetWindowRect(hw,ct.byref(rc)) and u.ClientToScreen(hw,ct.byref(pt)),'剪映被弹窗阻挡。')
        a=x+rc.left-pt.x;b=y+rc.top-pt.y
        require(0<a<rc.right-rc.left and 0<b<rc.bottom-rc.top,'控件超出可用范围。')
        for m,v in ((512,0),(513,1),(514,0)):
            require(u.PostMessageW(hw,m,v,(b<<16)|a),'剪映未接受操作。')
            time.sleep(.065)
    def text(self,h,s):
        self.verify(h)
        for ch in s:
            require(ord(ch)<65536 and ct.windll.user32.PostMessageW(wt.HWND(h),258,ord(ch),1),'标题格式不可用。')
            time.sleep(.035)
    def step(self,msg):self.put(step=msg)
    def open(self,home):
        require(not self.live and self.desk.startswith("Conform_"),'未进入独立渲染桌面。')
        self.pid=dict(dr.windows_here(self.exe))[home]
        folder=self.folder
        require(not (folder/'.locked').exists() and self.line,'请先保存工程，关闭剪映后再重新预览。')
        require(0<len(self.project_title)<68,'剪映工程名称不支持后台查找。')
        def ready():return draft_bar(picture(home))
        # The recommendations above the draft list can shift after startup.
        # Require a stable search button, not a fixed delay on every launch.
        stable=[None,0]
        def settled():
            bar=ready()
            if not bar or bar!=stable[0]:
                stable[:]=[bar,time.monotonic()]
                return
            if time.monotonic()-stable[1]>=.8:return bar
        bar=self.wait(settled,18,"无法确认剪映首页的搜索框。可在剪映中打开此工程后再预览。")
        require(ready()==bar,"剪映首页布局变化，请重试。")
        self.click(home,928,bar+10)
        self.wait(lambda:draft_bar(picture(home),True),4,'剪映未进入工程搜索。')
        time.sleep(.65)
        require(dr.draft_name(folder)==self.project_title and dr.unique_title(folder),'草稿名称变动或重复，请重新选择。')
        self.text(home,self.project_title);time.sleep(1.7)
        def one():
            im=picture(home)
            top=draft_bar(im,True)
            if not top:return None
            def item(x,y):
                return sum(im.pixelColor(i,j).red()>115 for i in range(x,x+75,2) for j in range(y,y+15,2))>3
            if item(246,top+149) and not any(item(246+i*112,top+149) for i in range(1,8)):return top
        bar=self.wait(one,7,'搜索结果为空或有多个相似工程。请在剪映打开目标后再预览。')
        time.sleep(.25)
        require(one()==bar,'剪映搜索结果已变化。')
        self.click(home,290,bar+82)
        self.step("正在核对剪映打开的工程")
        def loaded():
            require(folder.is_dir(),"剪映刚刚移动了草稿，已停止。请重新选择成片来源。")
            if (folder/'.locked').is_file():return self.find('MainWindow_')
        main=self.wait(loaded,36,'剪映未能打开选中工程。')
        # The relink dialog can appear as soon as the project lock is acquired,
        # before Jianying finishes writing its active timeline. Do not interact
        # with that dialog or continue past an unconfirmed timeline.
        def verified_line():
            self.verify(main)
            require((folder/'.locked').is_file(),'临时工程已关闭。')
            if getattr(self,'job',None) and plain(self.job/'split.json') and self.find('RelinkMediaView_','链接媒体'):
                from split_native import LocalLinksMissing,RELINK
                raise LocalLinksMissing(RELINK)
            return dr.current_line(folder).get('id')==self.line['id']
        self.wait(verified_line,8,'剪映未能确认所选时间线，未继续操作。')
        self.step("正在检查剪映窗口是否就绪")
        def ready_for_export():
            self.verify(main)
            return ct.windll.user32.IsWindowEnabled(wt.HWND(main)) and fits(picture(main),'open')
        for _ in range(6):
            time.sleep(.35)
            if ready_for_export():
                time.sleep(.35)
                if ready_for_export():return main
        u=ct.windll.user32;hw=wt.HWND(main)
        u.ShowWindowAsync(hw,9);time.sleep(.75);u.PostMessageW(hw,6,1,0);time.sleep(.45);u.ShowWindowAsync(hw,3)
        return main
    def location(self,h,select=True):
        import uiautomation as ui
        require(fits(picture(h),'folder'),'无法读取导出位置。')
        self.click(h,609,138)
        dialog=self.wait(lambda:self.find('#32770','请选择导出路径'),8,'剪映未提供导出目录。')
        try:
            def where():
                w=ui.ControlFromHandle(dialog)
                for node,_ in ui.WalkControl(w,includeTop=True,maxDepth=10):
                    if node.AutomationId=='1001' and node.Name.startswith(('地址: ','地址：','Address: ')):
                        value=re.sub(r'^(地址|Address)[:：]\s*','',node.Name)
                        return value
            loc=self.wait(where,6,"无法确认预览文件的本地位置。")
            special={'桌面':QStandardPaths.DesktopLocation,'视频':QStandardPaths.MoviesLocation,'下载':QStandardPaths.DownloadLocation,'文档':QStandardPaths.DocumentsLocation}
            dst=Path(QStandardPaths.writableLocation(special[loc]) if loc in special else loc)
            require(dst.is_absolute() and len(dst.drive)==2 and dst.is_dir() and dst.resolve()==dst and not dst.is_relative_to(self.folder),'导出位置不是已知的本机目录。')
            expected=dr.preview_directory()
            if dst==expected:return dst
            require(select,'重新打开导出位置仍不是映序预览目录，未导出。')
            choose_output(self,dialog,expected)
        finally:
            if dict(dr.windows_here(self.exe)).get(dialog)==self.pid:ct.windll.user32.PostMessageW(wt.HWND(dialog),16,0,0)
            time.sleep(.65)
        return self.location(h,False)
    def title(self,h,directory):
        self.step("正在确认剪映的临时文件名")
        # Do not change the title until the directory chooser has really closed.
        u=ct.windll.user32;hw=wt.HWND(h)
        self.wait(lambda:u.IsWindowEnabled(hw),6,'剪映仍在选择导出目录，请关闭目录选择窗口后重试。')
        seen=False
        for attempt in range(3):
            self.verify(h)
            require(self.find('ExportWindow_','导出-'+self.project_title)==h,'导出窗口已变化，未写入标题。')
            name=''.join(secrets.choice("23456789") for i in range(TITLE_LENGTH))
            if any(directory.glob(name+'*')):continue
            if not self.live:u.PostMessageW(hw,6,1,0)
            self.click(h,515,101);time.sleep(.2+.12*attempt)
            def keypress(key):
                require(u.PostMessageW(hw,0x100,key,1) and u.PostMessageW(hw,0x101,key,0xc0000001),
                        '剪映未接受标题输入，请关闭遮挡窗口后再预览。')
            keypress(0x23)
            for _ in range(max(20,len(self.line['name'])+2)):
                keypress(0x08)
                time.sleep(.022)
            time.sleep(.22)
            self.verify(h)
            for ch in name:
                keypress(ord(ch));time.sleep(.056+.022*attempt)
            time.sleep(.2)
            self.click(h,405,101)
            for _ in range(4):
                self.verify(h)
                time.sleep(.21)
                result=digits(picture(h))
                if result==name:return directory/(name+'.mp4')
                if result is not None:seen=True
        if seen:raise ValueError('剪映输入框里的文件名与预期不一致，本次未导出。请退出剪映后再点「预览成片」。')
        raise ValueError('未能读取剪映导出标题，已停止。请检查导出弹窗和显示缩放，或用「播放本地成片」。')
    def export(self,main):
        if not self.pid:self.pid=dict(dr.windows_here(self.exe))[main]
        folder=self.folder
        self.step("正在核对剪映导出设置")
        require(self.line and dr.opened(folder) and not self.find("ExportWindow_"),'请关闭其他导出窗口，并确认剪映打开的是选中工程。')
        require(dr.current_line(folder).get('id')==self.line['id'],'当前时间线不符。')
        img=self.wait(lambda:(im if fits(im:=picture(main),"open") else None),10,"剪映导出按钮不可用。请最大化剪映，或播放本地成片。")
        self.click(main,img.width()-142,26)
        def dialog():return self.find('ExportWindow_', '导出-'+self.project_title)
        h=self.wait(dialog,16,'未识别到当前工程的导出页，未提交。')
        def settings():
            im=picture(h)
            if im.width()==640 and im.height()==720 and all(fits(im,k) for k in ('fields','folder','video','confirm')):return im
        im=self.wait(settings,5,'此剪映导出页与已核对的版式不符，请用本地成片。')
        if im.pixelColor(366,193).green()<140:
            self.click(h,366,193);time.sleep(1)
        im=picture(h)
        if fits(im,'audio') and im.pixelColor(366,563).green()>145:
            self.click(h,366,563);time.sleep(.6)
        directory=self.location(h)
        target=self.title(h,directory)
        self.step("正在核对视频、路径和本地保存选项")
        img=picture(h)
        require(all(fits(img,k) for k in ("fields","video","confirm","format","cloud","enhance")) and
                img.pixelColor(366,193).green()>145 and img.pixelColor(366,563).green()<140,
                '请使用普通 MP4，关闭云备份和一键超清。已停止，无上传。')
        require(not target.exists() and not any(directory.glob(target.stem+'.*')) and h==dialog() and dr.current_line(folder).get('id')==self.line['id'] and dr.opened(folder),"当前工程或导出位置已变化。")
        confirm_target(img,target)
        version=dr.revision(folder)
        self.step("剪映正在导出完整时间线")
        require(dialog()==h,'导出窗口已变化。')
        confirm_target(picture(h),target)
        require(target.parent==dr.preview_directory() and self.location(h,False)==target.parent,'无法核对预览目录，未开始导出。')
        require(dialog()==h and not target.exists(),'当前工程或导出位置已变动。')
        confirm_target(picture(h),target)
        if not self.live:dr.capture(self.job,target,self.pid)
        self.click(h,509,693)
        start=time.monotonic()
        from timeline_split import ROOT_META,active_lines
        expected=0
        if len(active_lines(folder))==1:
            expected=next((r.get('tm_duration',0) for r in plain_json(ROOT_META).get('all_draft_store',[]) if Path(r.get('draft_fold_path',''))==folder),0)
        last=None;stable=0
        while time.monotonic()-start<1800:
            self.guard()
            if plain(target) and target.stat().st_size:
                cur=stamp(target)
                if cur==last:
                    stable+=1
                    if stable>=2:
                        try:checkmovie(target,expected)
                        except (ValueError,OSError):
                            if stable>8:raise
                        else:
                            if cur==stamp(target):
                                require(dr.revision(folder)==version,'导出时工程发生变化，已停止预览。')
                                self.put(output=str(target),stable=True);return 0
                else:last=cur;stable=0
            elif time.monotonic()-start>145:raise ValueError('未发现剪映输出，请检查导出格式和会员弹窗。')
            time.sleep(1.5)
        raise ValueError('导出超时，未提交超分。')
