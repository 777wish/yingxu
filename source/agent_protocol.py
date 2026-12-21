"""Small shared vocabulary. Neither the desktop pipe nor stdout accepts arbitrary code."""
import hashlib,json,re

VERSION='5.7.0'
SCHEMA='yingxu/1'

class Problem(Exception):
    def __init__(self,code,detail,action='',*,retry=False,**data):
        super().__init__(detail)
        self.info=dict(code=code,message=detail,next_action=action,retryable=retry,**data)

def check(ok,*args,**kw):
    if not ok:raise Problem(*args,**kw)

def safe(text):
    text=re.sub(r'(?i)(?:jmcli_|bearer\s+)[^\s"<>]+','[redacted]',str(text))
    return re.sub(r'https?://[^\s"<>]+','[url]',text)

def plan_id(obj):
    raw=json.dumps(obj,ensure_ascii=True,default=str,sort_keys=True,separators=(',',':'))
    return hashlib.sha256(raw.encode()).hexdigest()

def approve(a,plan):
    stamp=plan_id([SCHEMA,a.cmd,plan])
    if a.apply:
        check(a.confirm==stamp,'PLAN_CHANGED','未提供本次预检编号或执行范围已变化。','重新预检，核对范围后使用新的 plan_id。')
    return stamp

def episodes(text):
    from project_index import epset
    nums=epset(text) if text else set()
    check(not text or nums and min(nums)>0,'BAD_SCOPE','集数必须是正整数。')
    return nums

def choose(labels,expr):
    if not expr:return list(labels)
    wanted=episodes(expr)
    picks=[k for k,nums in labels.items() if wanted.intersection(nums)]
    hit=set().union(*(set(labels[k]) for k in picks))
    check(hit==wanted,'BAD_SCOPE','所选集数不完整或包含合并时间线。','核对时间线名称，合并集须按完整范围选择。',missing=sorted(wanted-hit),extra=sorted(hit-wanted))
    return picks

def readable_error(exc):
    if isinstance(exc,Problem):return exc.info
    import dreama_c as c
    if isinstance(exc,(c.Verify,c.WebNeeded)):
        return Problem('AUTH_REQUIRED','需要重新验证剧梦身份或完成网页登录。','在映序验证当前账号，再恢复原任务。').info
    if isinstance(exc,(c.Network,c.QueueFull)):
        return Problem('TEMPORARY',safe(exc),'等待后仅查询原任务，不重新创建。',retry=True).info
    if isinstance(exc,PermissionError):
        return Problem('FILE_BUSY','文件正在使用或目录没有写入权限。','核对路径、占用程序和备份，待释放后重查。',retry=True).info
    if isinstance(exc,FileNotFoundError):
        return Problem('MISSING_PATH','缺少文件或工程路径已变化。','执行 doctor 和 repair 预检。').info
    if isinstance(exc,(ValueError,c.Issue,FileExistsError)):
        return Problem('CHECK_FAILED',safe(exc),'核对范围、引用和现有文件，再运行预检。').info
    import traceback
    frame=traceback.extract_tb(exc.__traceback__)[-1:] if exc.__traceback__ else []
    return Problem('INTERNAL','操作未完成。','检查错误位置，先用隔离副本复现。',kind=type(exc).__name__,
                   origin=[dict(module=re.split(r'[/\\]',f.filename)[-1],function=f.name,line=f.lineno) for f in frame]).info
