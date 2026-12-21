"""剧梦 AI 实验室视频增强。只访问已列明的生产服务，写任务请求不重试。"""
from pathlib import Path
import ctypes as ct
from ctypes import wintypes as wt
import hashlib, http.client, json, math, os, re, socket, ssl, subprocess, sys, time, uuid
import queue, threading, urllib.parse
from dataclasses import dataclass,field,replace
import av
from verify_media import plain

TYPE="video-enhancement-c"
TYPE_A="video-enhancement-aliyun"
HOST="jzzm.duanju.com"
CDN="jzinnovation.jxbaobian.cn"
TASKS="/nestjs/tasks"
WEEK=7*24*60*60
ROOT=Path(os.environ["LOCALAPPDATA"])/"ShuoConform"
class Issue(Exception): pass
class Verify(Issue): pass
class WebNeeded(Issue): pass
class Network(Issue): pass
class QueueFull(Issue): pass

def queue_room(reply,priority):
    """Use remaining slots or server limits when advertised. The count-only endpoint
    reports counts by channel, including separate priority and leisure lanes."""
    spec=mode(priority)
    key=TYPE_A if spec.task_type==TYPE_A else TYPE+("-priority" if priority=="high" else "-leisure")
    check(isinstance(reply,dict),"剧梦队列状态未知")
    stats=reply.get('counts',reply)
    check(isinstance(stats,dict),"剧梦队列计数异常")
    def number(v):
        check(isinstance(v,(int,str)) and str(v).isascii() and str(v).isdigit(),"剧梦队列计数异常")
        return int(v)
    def lane(v):
        return v.get(key) if isinstance(v,dict) else v
    left=lane(reply.get('remaining'))
    if left is not None:return number(left)
    limit=lane(reply.get('limits'))
    if limit is None:limit=lane(reply.get('limit'))
    if limit is None:
        # Compatibility with the existing AI Lab count-only response.
        limit={'low':4500,'high':1500}.get(priority,200)
    used=stats.get(key,stats.get('running',0))
    return max(0,number(limit)-number(used))

def check(value,reason):
    if not value: raise Issue(reason)

@dataclass(frozen=True)
class Mode:
    code:str
    task_type:str
    title:str
    rate:int
    seconds:int
    mb:int
    @property
    def channel(self):return "A" if self.task_type==TYPE_A else "C"
    @property
    def label(self):return f"视频增强 {self.channel} · {self.title}"
    @property
    def limits(self):
        return f"单条 ≤ {self.seconds//60} 分钟 · {self.mb} MB"+(" · 30 fps" if self.task_type==TYPE else "")
    @property
    def suffix(self):
        return "视频增强C" if self.task_type==TYPE else "视频增强A_"+self.title
    def params(self):
        if self.task_type==TYPE:return dict(priority=self.code)
        # Default resolution on the official AI Lab form is sent with no override.
        return {"videoEnhancementParams":{"resolution":"2k"}} if self.code=="a2k" else {}
    def validate(self,size,duration,fps):
        check(0<size<=self.mb*1024**2,f"文件须在 {self.mb} MB 以内")
        check(0<duration<=self.seconds,f"时长须在 {self.seconds//60} 分钟以内")
        check(math.isfinite(fps) and fps>0,"无法识别帧率")
        if self.task_type==TYPE:check(math.floor(fps)<=30,"增强 C 最高 30 fps")
    def check_receipt(self,v):
        check(not v.get("type") or v["type"]==self.task_type,"任务套餐不符，已暂停")
        if self.task_type==TYPE:
            check(not v.get("priority") or v["priority"]==self.code,"任务生成模式不符，已暂停")
        else:
            check(not v.get("resolution") or str(v["resolution"]).lower()==self.title.lower(),"任务分辨率不符，已暂停")

# Keep 3.1.x SQLite priority values for C. A has a resolution, never a priority.
MODES={m.code:m for m in (
    Mode("low",TYPE,"闲时生成",1,300,600),Mode("high",TYPE,"优先生成",2,300,600),
    Mode("a1k",TYPE_A,"1K",1,120,200),Mode("a2k",TYPE_A,"2K",1,120,200))}

def mode(code):
    check(code in MODES,"无法识别视频增强套餐或模式，请重新选择")
    return MODES[code]

def mode_label(code):
    return MODES[code].label if code in MODES else "模式待核对"

class Blob(ct.Structure):
    _fields_=[("size",wt.DWORD),("data",ct.c_void_p)]

def protect(data, unlock=False):
    # CurrentUser + UI_FORBIDDEN. No plaintext secrets in settings or argv.
    buf=ct.create_string_buffer(data)
    src=Blob(len(data),ct.cast(buf,ct.c_void_p))
    dst=Blob()
    fn=ct.windll.crypt32.CryptUnprotectData if unlock else ct.windll.crypt32.CryptProtectData
    if not fn(ct.byref(src),None,None,None,None,1,ct.byref(dst)):
        raise Verify("Windows 账户验证失败，请重新输入剧梦令牌。")
    try:return ct.string_at(dst.data,dst.size)
    finally:ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))

@dataclass
class Ticket:
    token:str=field(repr=False)
    issued:float
    ids:dict
    @property
    def until(self):return self.issued+WEEK
    def guard(self):
        if not self.issued<=time.time()<self.until:
            raise Verify("验证已过期，请重新输入剧梦令牌。")
    def save(self,root=ROOT):
        root.mkdir(parents=True,exist_ok=True)
        data=protect(json.dumps(vars(self)).encode())
        tmp=root/(uuid.uuid4().hex+".tmp")
        with tmp.open("xb") as f:f.write(data)
        os.replace(tmp,root/"access.dpapi")
    @classmethod
    def load(cls,root=ROOT):
        try:
            obj=cls(**json.loads(protect((root/"access.dpapi").read_bytes(),True)))
            obj.guard()
            return obj
        except Exception:return None

def identities(me):
    return {key:me[key] for key in ("userId","teamId","orgId") if me.get(key)!=None}

def match(me,ids):
    if not ids.get("userId") or not all(str(me.get(k))==str(v) for k,v in ids.items()):
        raise Verify("剧梦账号或团队不一致，请用同一团队的令牌和账号重新连接。")

def cli():
    path=Path(os.environ["LOCALAPPDATA"])/"Programs"/"Dreama"/"Dreama.exe"
    if not path.is_file():return {}
    try:
        out=subprocess.run([str(path),"auth","whoami","--timeout","8s"],capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW,timeout=11,stdin=subprocess.DEVNULL)
        data=json.loads(out.stdout)
        if data.get("ok") and data["result"].get("environment","prod")=="prod":
            m=data["result"]
            return {k:m[k] for k in ("userId","orgId","teamId","userName","teamName","balance") if k in m}
    except Exception:pass
    return {}

def unpack(obj):
    if not isinstance(obj,dict):return obj
    if any(k in obj for k in ("status","id","taskId","userId","token","items","tasks")):return obj
    for k in ("result","data","item"):
        if k in obj:
            v=obj[k]
            if isinstance(v,dict) and "item" in v and isinstance(v["item"],dict):
                return {**v["item"],**{a:b for a,b in v.items() if a!="item"}}
            return unpack(v)
    return obj

def secure_connection(host,timeout):
    try:
        return http.client.HTTPSConnection(host,timeout=timeout)
    except FileNotFoundError:
        raise Network("程序缺少安全连接所需的证书文件，尚未连接到剧梦。请更新或重新安装映序。") from None
    except (OSError,ssl.SSLError):
        raise Network("本机无法初始化安全连接，请检查证书配置。") from None

def request(token,path,data=None):
    if not (path in ("/gw/user/api/getUserInfo","/gw/user/resource/getOssToken",TASKS)
            or path.startswith((TASKS+"/",TASKS+"?"))): raise Issue("接口不在允许列表中")
    conn=secure_connection(HOST,10 if data is None else 32)
    headers={"Authorization":token,"Accept":"application/json","Content-Type":"application/json",
             "Origin":"https://"+HOST,"Referer":"https://"+HOST+"/"}
    try:
        conn.request("GET" if data is None else "POST",path,
                     None if data is None else json.dumps(data,ensure_ascii=False).encode(),headers)
        r=conn.getresponse()
        if r.status==401:raise Verify("剧梦未接受此令牌（401）。请重新复制完整的 CLI 令牌。")
        if r.status==403:raise Verify("此账号没有访问权限（403）。请核对账号和团队。")
        if r.status==429:raise Network("剧梦请求过于频繁，请稍后重试。")
        if r.status>=500:raise Network("剧梦服务暂时不可用（HTTP "+str(r.status)+"），请稍后重试。")
        check(200<=r.status<300,"剧梦接口响应异常，HTTP "+str(r.status))
        obj=json.loads(r.read(4000000))
        code=str(obj.get("code",0)) if isinstance(obj,dict) else "0"
        if code in ("401","10101"):raise Verify("令牌无效或已过期（"+code+"）。请从剧梦重新复制 CLI 令牌。")
        if code=="403":raise Verify("权限不足（403）。请确认剧梦账号及团队权限。")
        if code not in ("0","200"):
            raise Issue("剧梦接口未受理，请在官网核对权限和余额。"+(" 错误码 "+code if code.isdigit() else ""))
        return unpack(obj)
    except Issue:raise
    except TimeoutError:raise Network("连接剧梦超时，请检查网络后重试。") from None
    except ssl.SSLError:raise Network("安全连接失败，请检查系统时间、网络代理与证书。") from None
    except socket.gaierror:raise Network("找不到剧梦服务器，请检查网络或 DNS 后重试。") from None
    except (OSError,http.client.HTTPException):raise Network("连接剧梦中断，请检查网络后重试。") from None
    except Exception:raise Network("无法识别剧梦返回的数据，请稍后重试。") from None
    finally:conn.close()

def verify(token,cached=None,progress=None):
    token=token.strip()
    if not re.fullmatch(r"[!-~]{12,4096}",token):raise Verify("令牌格式不正确。请粘贴完整的剧梦 CLI 令牌，不要带空格或说明文字。")
    if cached:cached.guard()
    info=request(token,"/gw/user/api/getUserInfo")
    if not isinstance(info,dict) or not info.get("userId"):raise Verify("剧梦未返回账号信息，请检查令牌。")
    if (info.get("userRole") or {}).get("teamId") is not None:info["teamId"]=info["userRole"]["teamId"]
    if progress:progress("剧梦已识别令牌，正在核对本机 CLI 账号和团队…")
    account=cli()
    if account:match(info,identities(account))
    if cached:match(info,cached.ids)
    ticket=cached or Ticket(token,time.time(),identities(info))
    ticket.guard()
    if not cached:
        try:ticket.save()
        except (OSError,Verify):raise Issue("令牌有效，但本机未能加密保存。请检查 Windows 账户和文件夹权限。") from None
    return ticket,{k:info.get(k,account.get(k)) for k in ("userName","teamName","balance","userId")}

class Web:
    """Official page session fallback. Login cookies never enter Python."""
    def __init__(self):
        exe=Path(getattr(sys,"_MEIPASS",Path(__file__).parent))/"wv2"/"DreamaLogin.exe"
        self.p=subprocess.Popen([str(exe)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                 creationflags=subprocess.CREATE_NO_WINDOW,text=True,encoding="utf8",cwd=exe.parent)
        self.q=queue.Queue()
        def receive():
            try:
                for row in self.p.stdout:self.q.put(row)
            finally:self.q.put("")
        threading.Thread(target=receive,daemon=True).start()
    def call(self,op,**kwargs):
        try:
            if self.p.poll() is not None:raise ValueError()
            self.p.stdin.write(("login" if op=="login" else json.dumps(dict(op=op,**kwargs)))+"\n")
            self.p.stdin.flush()
            r=json.loads(self.q.get(timeout=600 if op=="login" else 45))
        except Exception:
            self.close()
            raise Issue("剧梦网页连接中断，请关闭超分窗口后重新连接。") from None
        if r.get("error"):
            raise Issue({"login":"请重新登录剧梦网页。","cancel":"已取消网页登录。","module":"剧梦网页接口已变更，已暂停。",
                         "identity":"剧梦账号已变更，请重新验证。","denied":"当前账号没有此权限。","webview":"请检查 WebView2 运行环境。"}.get(
                       r["error"],"剧梦网页未返回有效回执，请核对平台任务记录。"))
        return r
    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=4)
        except Exception:
            if self.p.poll() is None:self.p.terminate()

def task_info(v):
    if not isinstance(v,dict):return {}
    p=v.get("payload") or v.get("inputPayload") or {}
    if not isinstance(p,dict):p={}
    params=v.get("videoEnhancementParams") or p.get("videoEnhancementParams") or {}
    r=v.get("result") or {}
    if not isinstance(r,dict):r={}
    return dict(id=v.get("id") or v.get("taskId") or r.get("id") or r.get("taskId"),
        userId=v.get("userId"),type=v.get("type") or v.get("taskType") or p.get("type"),status=v.get("status"),
        priority=v.get("priority") or p.get("priority"),resolution=params.get("resolution") if isinstance(params,dict) else None,
        request=v.get("clientRequestId") or p.get("clientRequestId"),name=v.get("taskName") or v.get("name") or p.get("name"),
        url=v.get("resultUrl") or r.get("MediaUrl") or r.get("aliyunTranscodeUrl") or v.get("outputUrl")
        or r.get("outputUrl") or r.get("mediaUrl"))

class Service:
    def __init__(self,ticket):
        self.ticket=ticket
        self.ids=ticket.ids
        self.web=None
    def call(self,op,**args):
        self.ticket.guard()
        if op in ("count","find","submit","poll"):
            spec=mode(args.get("preset",None if op=="submit" else "low"))
            args["preset"]=spec.code
            if op=="submit":
                raw=args["payload"]
                check(0<raw.get("duration",0)<=spec.seconds,"超出所选套餐时长")
                args["payload"]={k:raw[k] for k in ("videoUrl","name","fileName","duration","clientRequestId")}
                args["payload"].update(spec.params())
        if self.web:return self.web.call(op,me=self.ids,**args)
        def get(path,data=None):return request(self.ticket.token,path,data)
        if op=="count":return get(TASKS+"/running-count?type="+spec.task_type)
        if op=="oss":return get("/gw/user/resource/getOssToken",{"category":"videoAssets"})
        if op=="submit":
            data=dict(args["payload"],**self.ids)
            if "orgId" in self.ids:data["groupId"]=self.ids["orgId"]
            data.update(userId=str(self.ids["userId"]),type=spec.task_type,enablePointDeduction=True)
            return task_info(get(TASKS,data))
        if op=="poll":
            check(re.fullmatch(r"[\w-]{1,128}",args["task"]),"任务编号异常")
            return task_info(get(TASKS+"/"+args["task"]))
        if op=="find":
            v=get(TASKS+"?"+urllib.parse.urlencode(dict(userId=self.ids["userId"],page=1,size=20,type=spec.task_type,name=args["name"])))
            rows=v if isinstance(v,list) else (v.get("tasks") or v.get("items") or v.get("list") or v.get("data") or [])
            return {"items":[task_info(it) for it in rows]}
        raise Issue("操作未开放")
    def connect(self):
        # Probe only read endpoints. A team may have access to a single channel.
        for code in ("low","a1k"):
            try:
                count=self.call("count",preset=code)
                check(isinstance(count,dict),"队列信息异常")
                self.call("find",preset=code,name="CF"+uuid.uuid4().hex[:10])
                return
            except Network:raise
            except Issue:self.ticket.guard()
        raise WebNeeded("令牌已验证，剧梦增强服务还需要网页登录。") from None
    def login(self):
        self.ticket.guard()
        self.close()
        self.web=Web()
        try:
            match(self.web.call("login"),self.ids)
            self.connect()
        except Exception:
            self.close()
            raise
    def close(self):
        if self.web:self.web.close()
        self.web=None
    def capacity(self,priority,n):
        check(n>=1,"请先选择视频。")
        counts=self.call("count",preset=priority)
        room=queue_room(counts,priority)
        if room<n:raise QueueFull("剧梦当前队列名额不足，稍后自动检查。")
        return room

@dataclass(frozen=True)
class Clip:
    src:Path
    dest:Path
    kind:str
    size:int
    modified:int
    width:int
    height:int
    rate:float
    duration:float
    def cost(self,priority):return max(1,math.floor(self.duration+.5))*mode(priority).rate
    def for_mode(self,code):
        spec=mode(code)
        spec.validate(self.size,self.duration,self.rate)
        return replace(self,dest=self.dest.with_name(self.src.stem+"_"+spec.suffix+".mp4"))
    def unchanged(self):
        s=self.src.stat()
        check((s.st_size,s.st_mtime_ns)==(self.size,self.modified),"原片已经变化，请重新选片。")

def inspect(src,out,kind,preset="low"):
    src=Path(src)
    check(kind in ("原素材","粗剪成片") and plain(src),"找不到本地视频")
    check(src.suffix.lower() in (".mp4",".mov",".avi"),"只支持 MP4、MOV、AVI")
    check(not re.search(r"视频增强[A-Za-z]?(?:_[12]K)?$",src.stem,re.I),"已经是增强版")
    s=src.stat()
    check(0<s.st_size<=600*1024**2,"文件为空或超过 600 MB")
    dest=Path(out)/(src.stem+"_视频增强C.mp4")
    try:
        with av.open(str(src)) as c:
            check(len(c.streams.video)==1,"视频轨数量异常")
            v=c.streams.video[0]
            fps=float(v.average_rate or v.base_rate or 0)
            w,h=v.width,v.height
            duration=float(v.duration*v.time_base if v.duration else (c.duration or 0)/av.time_base)
            check(math.isfinite(fps) and fps>0,"无法识别帧率")
            check(0<duration<=300,"时长须在 5 分钟内")
            check(w>0 and h>0 and next(c.decode(v),None) is not None,"视频无法解码")
    except Issue:raise
    except Exception:raise Issue("无法辨认视频") from None
    clip=Clip(src,dest,kind,s.st_size,s.st_mtime_ns,w,h,fps,duration)
    if preset is None:return clip
    clip=clip.for_mode(preset)
    check(not clip.dest.exists(),"已有同名结果")
    return clip

def digest(src):
    with src.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def upload(service,clip,sha,progress):
    clip.unchanged()
    oss=service.call("oss")
    bucket=oss.get("bucketName","")
    check(re.fullmatch(r"[\w-]+",bucket,re.ASCII) and oss.get("token"),"没有取得视频上传授权。")
    suffix=clip.src.suffix.lower()
    key=bucket+"/video/"+uuid.uuid4().hex+suffix
    boundary="----Shuo"+uuid.uuid4().hex
    fields="".join('--'+boundary+'\r\nContent-Disposition: form-data; name="'+n+'"\r\n\r\n'+v+'\r\n'
                   for n,v in (("token",oss["token"]),("key",key)))
    mime={".mp4":"video/mp4",".mov":"video/quicktime",".avi":"video/x-msvideo"}[suffix]
    prefix=(fields+'--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="input'+suffix+
             '"\r\nContent-Type: '+mime+'\r\n\r\n').encode()
    tail=('\r\n--'+boundary+'--\r\n').encode()
    conn=secure_connection("up-z2.qiniup.com",90)
    h=hashlib.sha256()
    try:
        conn.putrequest("POST","/")
        conn.putheader("Content-Type","multipart/form-data; boundary="+boundary)
        conn.putheader("Content-Length",str(len(prefix)+clip.size+len(tail)))
        conn.endheaders(prefix)
        sent=0
        with clip.src.open("rb") as f:
            while b:=f.read(1024**2):
                sent+=len(b)
                check(sent<=clip.size,"上传时原片发生变化")
                h.update(b)
                conn.send(b)
                progress("上传视频  "+str(sent*100//clip.size)+"%")
        check(h.hexdigest()==sha,"上传时原片发生变化")
        conn.send(tail)
        r=conn.getresponse()
        check(200<=r.status<300,"剧梦存储未接收文件，请检查上传权限和网络。")
        v=json.loads(r.read(65536))
        check(v.get("key")==key and not v.get("error"),"上传回执与本次文件不一致")
    finally:conn.close()
    return "https://"+CDN+"/"+key
