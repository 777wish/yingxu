"""Persistent one-shot submissions. No tokens, signed URLs or media bytes in SQLite."""
from pathlib import Path
from contextlib import closing
import sqlite3, os, json, uuid, time, re, http.client, urllib.parse
import av,film
import dreama_c as c
from dreama_c import Issue,Verify,check
from verify_media import plain,key

def fetch(url,path,progress):
    for _ in range(4):
        p=urllib.parse.urlsplit(url)
        host=p.hostname or ""
        check(p.scheme in ("http","https") and p.port in (None,443) and not p.username and
              any(host==k or host.endswith("."+k) for k in ("jxbaobian.cn","duanju.com","aliyuncs.com",
                  "qiniucdn.com","qiniu.com","volces.com","byteimg.com","myqcloud.com")),
              "结果地址不在剧梦媒体域名列表中，请在剧梦官网查看任务。")
        conn=c.secure_connection(host,70)
        try:
            conn.request("GET",urllib.parse.urlunsplit(("","",p.path,p.query,"")))
            r=conn.getresponse()
            if r.status in (301,302,303,307,308):
                url=urllib.parse.urljoin(url,r.getheader("Location",""))
                continue
            check(r.status==200,"下载链接暂不可用，稍后刷新原任务。")
            length=int(r.getheader("Content-Length") or 0)
            total=0
            with path.open("xb") as f:
                while b:=r.read(1024**2):
                    total+=len(b)
                    check(total<=8*1024**3,"结果超出 8 GB，请手动核对。")
                    f.write(b)
                    progress("下载结果  "+(f"{total*100//length}%" if length else f"{total//1024**2} MB"))
                f.flush()
                os.fsync(f.fileno())
            check(total>0 and (not length or length==total),"结果未下载完整")
            with av.open(str(path)) as container:
                check("mp4" in container.format.name and len(container.streams.video)==1 and
                      next(container.decode(video=0),None) is not None,"结果并非有效的 MP4")
            return
        finally:conn.close()
    raise Issue("下载链接重定向次数过多")

def validate_dest(clip):
    clip.unchanged()
    dest=clip.dest
    check(not dest.exists(),"已有同名结果，已跳过")
    if dest.parent.is_dir():
        for v in dest.parent.iterdir():
            if v.suffix.lower()==".mp4" and key(v,True)[0]==key(clip.src)[0]:
                raise Issue("超分目录已有同名配对文件，已跳过")
    check(dest.parent.resolve()!=clip.src.parent.resolve(),"结果需要单独保存，请更换输出文件夹。")

def identity(s):
    return json.dumps({k:str(v) for k,v in s.ids.items()},sort_keys=True)

def message(e):
    if isinstance(e,Issue):return str(e)
    if isinstance(e,PermissionError):return "文件被占用或无目录权限"
    if isinstance(e,FileNotFoundError):return "本地路径已变化"
    if isinstance(e,FileExistsError):return "目标文件已存在，未覆盖"
    if isinstance(e,sqlite3.Error):return "本地任务记录暂时不可用"
    return "网络或文件操作未完成，请核对任务记录和保存位置"

def valid_id(info):
    x=str(info.get("id") or "")
    return x if re.fullmatch(r"[a-zA-Z0-9_-]{1,128}",x) else ""

class Jobs:
    def __init__(self,service,root=c.ROOT):
        self.api=service
        self.owner=identity(service)
        root.mkdir(exist_ok=True,parents=True)
        self.db=root/"enhance-c.sqlite3"
        with closing(self.open()) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS jobs(
                req TEXT PRIMARY KEY, owner TEXT NOT NULL, sha TEXT NOT NULL, started REAL NOT NULL,
                src TEXT NOT NULL, dest TEXT NOT NULL, kind TEXT, name TEXT NOT NULL, priority TEXT,
                cost INTEGER, state TEXT, task TEXT DEFAULT '', note TEXT DEFAULT '', saved TEXT DEFAULT '');
              CREATE UNIQUE INDEX IF NOT EXISTS once_only ON jobs(sha) WHERE state NOT IN ('失败','已取消');
              CREATE UNIQUE INDEX IF NOT EXISTS destination ON jobs(dest COLLATE NOCASE)
                WHERE state NOT IN ('失败','已取消');
            """)
    def open(self):
        db=sqlite3.connect(self.db,timeout=10,isolation_level=None)
        db.row_factory=sqlite3.Row
        return db
    def rows(self):
        with closing(self.open()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM jobs WHERE owner=? ORDER BY started DESC",(self.owner,))]
    def update(self,req,**data):
        assert set(data)<={"task","state","note","saved"}
        with closing(self.open()) as db:
            db.execute("UPDATE jobs SET "+",".join(k+"=?" for k in data)+" WHERE req=? AND owner=?",
                       (*data.values(),req,self.owner))
    def check_batch(self,clips,priority,progress):
        self.api.ticket.guard()
        spec=c.mode(priority)
        check(len(clips)>0,"请选择要超分的素材。")
        result=[]
        with closing(self.open()) as db:
            for clip in clips:
                progress("检查重复文件  ·  "+clip.src.name)
                spec.validate(clip.size,clip.duration,clip.rate)
                check(clip.dest==clip.for_mode(priority).dest,"文件名与所选套餐不一致，请重新检查")
                validate_dest(clip)
                sha=c.digest(clip.src)
                check(not any(h==sha or x.dest==clip.dest for x,h in result),"选中了相同内容或同名结果，请取消重复项。")
                row=db.execute("SELECT req FROM jobs WHERE (sha=? OR dest=? COLLATE NOCASE) AND state NOT IN ('失败','已取消')",
                               (sha,str(clip.dest))).fetchone()
                check(row is None,clip.src.name+" 已有任务，请在任务记录中查看，勿重复提交。")
                result.append((clip,sha))
        self.api.capacity(priority,len(result))
        return result
    def reserve(self,clip,sha,priority):
        spec=c.mode(priority)
        req="video-enhancement:"+str(uuid.uuid4())
        name=clip.src.stem[:36]+"_"+spec.channel+"_"+req[-12:]
        with closing(self.open()) as db:
            try:
                db.execute("INSERT INTO jobs(req,owner,sha,started,src,dest,kind,name,priority,cost,state) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (req,self.owner,sha,time.time(),str(clip.src),str(clip.dest),clip.kind,name,priority,clip.cost(priority),"待确认"))
            except sqlite3.IntegrityError:raise Issue("其他窗口已有该任务，本次未提交。") from None
        return req,name
    def submit(self,batch,priority,progress,*,precharge=None):
        count=0
        spec=c.mode(priority)
        self.api.capacity(priority,len(batch))
        for i,(clip,sha) in enumerate(batch,1):
            def report(text):progress(f"{i}/{len(batch)}   {text}   ·   {clip.src.name}")
            self.api.ticket.guard()
            check(clip.dest==clip.for_mode(priority).dest,"所选套餐已变化，请重新检查")
            validate_dest(clip)
            clip.dest.parent.mkdir(parents=True,exist_ok=True)
            check(os.access(clip.dest.parent,os.W_OK),"保存目录不可写")
            url=c.upload(self.api,clip,sha,report)
            report("提交"+spec.label)
            validate_dest(clip)
            self.api.ticket.guard()
            if precharge:precharge()
            req,name=self.reserve(clip,sha,priority)
            try:
                t=self.api.call("submit",preset=priority,payload=dict(videoUrl=url,name=name,fileName=clip.src.name,
                                 duration=clip.duration,clientRequestId=req))
                spec.check_receipt(t)
                task=valid_id(t)
                check(task,"无任务编号")
                self.update(req,task=task,state="排队中")
                count+=1
            except Exception:
                self.update(req,note="提交回执不完整，刷新时只查询原任务。")
                raise Issue(f"已确认 {count} 条，另有 1 条待核对。后续文件已暂停，请刷新任务记录，勿重复提交。") from None
        return count
    def locate(self,row):
        found=self.api.call("find",name=row["name"],preset=row["priority"])["items"]
        hits=[v for v in found if valid_id(v) and (v.get("request")==row["req"] or
              (not v.get("request") and v.get("name")==row["name"])) and
              (not row["task"] or valid_id(v)==row["task"])]
        return hits[0] if len(hits)==1 else None
    def refresh(self,progress,manual=False):
        self.api.ticket.guard()
        n=0
        for row in self.rows():
            if row["state"] in ("已保存","需核对","失败","已取消"):continue
            if not manual and row["state"] in ("待确认","待下载","查询异常"):continue
            progress("查询原任务  ·  "+Path(row["src"]).name)
            try:
                n+=self.refresh_one(row,progress)
            except Verify:raise
            except Exception as e:
                state="待下载" if row.get("downloading") else ("查询异常" if row["task"] else "待确认")
                self.update(row["req"],state=state,note=message(e))
        return n
    def refresh_one(self,row,progress):
        self.api.ticket.guard()
        spec=c.mode(row["priority"])
        req=row["req"]
        tid=row["task"]
        v=self.api.call("poll",task=tid,preset=spec.code) if tid else self.locate(row)
        if not v:
            self.update(req,note="尚未匹配到唯一回执，保留拦截。请在剧梦按任务名核对。")
            return 0
        spec.check_receipt(v)
        if v.get("status") in ("COMPLETED","SUCCEEDED") and not v.get("url"):
            v=self.locate(row) or v
        spec.check_receipt(v)
        check(not v.get("userId") or str(v["userId"])==str(self.api.ids["userId"]),"任务账号不符")
        task=valid_id(v)
        check(task and (not tid or task==tid),"任务编号不符，未下载")
        row["task"]=task
        state=v.get("status")
        if state not in ("SUCCEEDED","COMPLETED"):
            label={"FAILED":"失败","CANCELLED":"已取消","CANCELED":"已取消","RUNNING":"增强中","PROCESSING":"增强中",
                   "QUEUING":"排队中","PENDING":"排队中","QUEUED":"排队中","CREATED":"排队中","WAITING":"排队中"}.get(state,"查询异常")
            self.update(req,task=task,state=label,note="请在剧梦查看原因" if label in ("失败","查询异常") else "")
            return 0
        row["downloading"]=True
        self.update(req,task=task,state="待下载",note="")
        check(v.get("url"),"结果链接尚未就绪，请稍后刷新。")
        dest,src=Path(row["dest"]),Path(row["src"])
        check(not dest.exists(),"本地已有同名文件，未覆盖。")
        dest.parent.mkdir(exist_ok=True,parents=True)
        temp=dest.with_name("."+uuid.uuid4().hex+".part")
        try:
            self.api.ticket.guard()
            fetch(v["url"],temp,progress)
            progress("核对帧数、声音和画面  ·  "+src.name)
            try:
                check(plain(src) and c.digest(src)==row["sha"],"原文件已变化或移动")
                reason=film.compare(src,temp)
                state="已保存"
                if row["kind"]=="原素材" and src.suffix.lower()!=".mp4":
                    reason+="。原格式不同，仅另存 MP4。"
            except Exception as exc:
                reason=str(exc) if isinstance(exc,(Issue,ValueError)) else "无法核对源片，请人工检查"
                state="需核对"
                dest=dest.parent/"待核对"/dest.name
                dest.parent.mkdir(exist_ok=True)
            check(not dest.exists(),"本地已有同名结果，未覆盖。")
            # On Windows rename is atomic and refuses existing destinations.
            os.rename(temp,dest)
            self.update(req,task=task,state=state,saved=str(dest),note=reason)
            return 1
        finally:
            if temp.is_file():temp.unlink()
