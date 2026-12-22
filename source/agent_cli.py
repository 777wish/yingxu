"""No implicit cloud submissions. One JSON document on stdout, optional events on stderr."""
import sys,json,contextlib,os,argparse,time
from pathlib import Path
from agent_protocol import SCHEMA,VERSION,check,Problem,readable_error,safe

class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise Problem('USAGE','参数错误。','运行 help 或命令名加 --help 检查参数。',reason=message.split(':')[0][:100])

def positive(s):
    n=int(s)
    if not 0<=n<=100000000:raise argparse.ArgumentTypeError('需要非负整数')
    return n

def parser():
    p=Parser(prog='yingxu',description='映序 Agent CLI。默认只读预检，写入需 --apply。只向 stdout 输出一个 JSON。',allow_abbrev=False)
    p.add_argument('--events',action='store_true',help='进度 JSONL 发送到 stderr')
    p.add_argument('--version',action='store_true')
    subs=p.add_subparsers(dest='cmd')
    def sub(name,title,write=False,guard=False):
        opt=subs.add_parser(name,description=title,help=title,allow_abbrev=False)
        opt.add_argument('--events',action='store_true',default=argparse.SUPPRESS)
        if write:opt.add_argument('--apply',action='store_true',help='执行已授权操作')
        if guard:opt.add_argument('--confirm',metavar='PLAN_ID',help='与预检范围绑定的 plan_id')
        return opt
    def project(q,required=True):q.add_argument('--project',required=required,help='映序分集目录或唯一项目名')
    def draft(q):q.add_argument('--draft',required=True,help='剪映总工程目录或首页唯一名称')
    def scope(q,required=False):q.add_argument('--episodes',default='',required=required,help='例如 180-190 或 180,183')
    def budget(q):
        q.add_argument('--budget',type=positive,default=0,help='本次新增积分上限，默认 0')
        q.add_argument('--wait',type=positive,default=0,help='等待队列的秒数。默认提交可用名额后保存进度')
    sub('help','列出命令、选项和调用约定')
    sub('version','程序和协议版本')
    project(sub('doctor','诊断剪映、验证状态、队列和项目原片'),False)
    sub('projects','列出映序项目')
    sub('drafts','列出剪映工程')
    draft(sub('timelines','按剪映标签顺序列出时间线和 ID'))
    q=sub('inspect','按集查看原片、高清和匹配状态');project(q);scope(q);q.add_argument('--details',action='store_true')
    q=sub('collect','将剪映素材归集到新目录',True);draft(q);scope(q)
    q.add_argument('--search',action='append',default=[],help='附加搜索目录，可重复')
    q.add_argument('--output',required=True)
    project(sub('rescan','使用原工程和搜索范围刷新整个项目索引',True))
    project(sub('repair','找回改名工程，按原始内容校验值补齐缺失归档，不覆盖已有素材',True))
    q=sub('probe','用剪映临时副本核验实际读取的素材',True);project(q);scope(q,True)
    for name,title in [('split','拆分独立分集或从已完成的位置续拆'),('preview','准备单条时间线的本地成片预览')]:
        q=sub(name,title,True);draft(q)
        sel=q.add_mutually_exclusive_group(required=True)
        sel.add_argument('--episodes');sel.add_argument('--timeline',help='精确名称或时间线 ID')
        if name=='split':
            sel.add_argument('--all',action='store_true',help='包含没有集数标记的时间线')
            project(q,False);q.add_argument('--output');q.add_argument('--suffix',default='')
            q.add_argument('--register',action='store_true',help='备份后登记到剪映首页')
            q.add_argument('--keep',action='store_true',help='保留原引用。默认复制实际使用的原片到新草稿')
    q=sub('enhance','按集或单文件预检剧梦超分，可自动回套',True,True)
    source=q.add_mutually_exclusive_group(required=True);project(source,False);source.add_argument('--file')
    scope(q);budget(q)
    q.add_argument('--mode',choices=['low','high','a1k','a2k'],default='low',help='增强 C 闲时、C 优先、A 1K、A 2K')
    q.add_argument('--cloud-limit',type=positive,default=0,help='0 按平台可用名额')
    q.add_argument('--auto-replace',action='store_true',help='包括已配对素材，确认后备份并原位回套')
    q.add_argument('--verified-only',action='store_true',help='只处理预检已核实的时间线素材，单列未确认项。')
    q.add_argument('--output',help='单文件的结果目录')
    q.add_argument('--screened',action='store_true',help='仅当用户已审片并确认成片时指定')
    q=sub('replace','只回套本地高清，校验并备份原片',True,True);project(q);scope(q,True)
    q.add_argument('--verified-only',action='store_true',help='只处理已核实的时间线素材，单列未确认项。')
    q.set_defaults(auto_replace=True,mode='low',cloud_limit=0,wait=0,budget=0)
    q=sub('queue','读取本地任务及待恢复批次');q.add_argument('--id');q.add_argument('--limit',type=positive,default=60)
    q=sub('refresh','查询一个原回执，补下载结果，不创建任务',True);q.add_argument('--id',required=True,help='queue 返回的 req')
    q=sub('resume','按原回执恢复队列，未提交项仍受原预算限制',True,True);q.add_argument('--id',required=True,help='queue 返回的批次 id');budget(q)
    sub('backups','列出映序的备份记录')
    sub('restore','按备份标识还原，保护已变化的文件',True,True).add_argument('--id',required=True)
    q=sub('ui','查询或控制当前用户打开的映序桌面窗口',True)
    q.add_argument('operation',choices=['status','home','episode','pause','resume']);scope(q)
    return p,subs.choices

def doctor(a,notify):
    import dreama_c as c,agent_jobs as jobs,agent_local as local
    from agent_live import request
    ticket=c.Ticket.load()
    data=dict(jianying=local.dr.find_exe(),editor_running=local.dr.jy_running(),verified=bool(ticket),
              expires=ticket.until if ticket else None,pending_batches=len(jobs.batches()),
              modes=[dict(code=m.code,label=m.label,points_per_second=m.rate) for m in c.MODES.values()])
    try:data['ui']=request('status')
    except Problem as e:data['ui']=e.info
    if a.project:
        data['archive']=local.repair(a,notify)
        data['next_action']='repair' if data['archive']['actions'] else 'rescan' if data['archive']['unresolved'] else 'inspect'
    return data

def dispatch(a,notify):
    import agent_local as local
    if a.cmd=='doctor':return doctor(a,notify)
    if a.cmd=='projects':return [dict(name=p.name,path=p) for p in local.projects()]
    if a.cmd=='drafts':return local.list_drafts()
    if a.cmd in ('timelines','preview','split'):return local.timeline(a,notify)
    if a.cmd in ('collect','rescan'):return local.collect(a,notify)
    if a.cmd in ('inspect','probe'):return local.inspect_project(a,notify)
    if a.cmd=='repair':return local.repair(a,notify)
    if a.cmd in ('backups','restore'):return local.backups(a)
    if a.cmd=='ui':
        import agent_live
        return agent_live.request(a.operation,a.episodes,a.apply)
    import agent_jobs as jobs
    if a.cmd=='queue':return jobs.queue(a)
    if a.cmd=='refresh':return jobs.refresh(a,notify)
    if a.cmd=='resume':return jobs.resume(a,notify)
    if a.cmd in ('enhance','replace'):
        check(not (getattr(a,'file',None) and a.episodes),'BAD_SCOPE','单文件不能同时指定集数。')
        return jobs.execute(a,notify)
    raise Problem('USAGE','未知命令。')

@contextlib.contextmanager
def exclusive(a):
    if not getattr(a,'apply',False) or a.cmd=='ui':
        yield;return
    from PySide6.QtCore import QLockFile
    import dreama_c as c
    c.ROOT.mkdir(parents=True,exist_ok=True)
    writer=QLockFile(str(c.ROOT/'yingxu.agent.lock'))
    writer.setStaleLockTime(0)
    check(writer.tryLock(0),'APP_BUSY','另一个 CLI 正在写入。','等待已有操作结束。',retry=True)
    lock=QLockFile(str(c.ROOT/'yingxu.queue.lock'))
    lock.setStaleLockTime(0)
    try:
        if not lock.tryLock(0):
            from agent_live import claim
            claim(a.cmd)
        yield
    finally:
        if lock.isLocked():lock.unlock()
        writer.unlock()

def invoke(argv,events=None):
    p,commands=parser()
    result=dict(schema=SCHEMA,version=VERSION,ok=True)
    try:
        if not argv or argv==['help'] or '--help' in argv or '-h' in argv:
            cmd=next((v for v in argv if not v.startswith('-')),'help')
            check(cmd in commands,'USAGE','命令不存在。','运行 help。')
            data=dict(usage=(p if cmd=='help' else commands[cmd]).format_help(),
                      commands=list(commands),exits={'0':'ok','2':'invalid','3':'blocked','4':'retryable','5':'internal'})
            return 0,dict(result,command='help',data=data)
        argv=list(argv)
        for i in range(len(argv)-2,-1,-1):
            if argv[i]=='--suffix' and argv[i+1].startswith('-') and not argv[i+1].startswith('--'):
                argv[i:i+2]=['--suffix='+argv[i+1]]
        a=p.parse_args(argv)
        if a.version or a.cmd=='version':return 0,dict(result,command='version',data={'version':VERSION})
        check(a.cmd in commands,'USAGE','必须指定命令。')
        result.update(command=a.cmd,apply=bool(getattr(a,'apply',False)))
        def notify(message):
            if a.events and events:
                print(json.dumps(dict(schema=SCHEMA,progress=safe(message))),file=events,flush=True)
        with exclusive(a):
            result['data']=dispatch(a,notify)
        return 0,result
    except KeyboardInterrupt:
        return 3,dict(result,ok=False,error=Problem('INTERRUPTED','操作已中断。','查询 queue 后按回执继续。').info)
    except Exception as exc:
        info=readable_error(exc)
        code=4 if info['retryable'] else 2 if info['code'] in ('USAGE','BAD_SCOPE') else 5 if info['code']=='INTERNAL' else 3
        return code,dict(result,ok=False,error=info)

def main(argv):
    from PySide6.QtCore import QCoreApplication
    app=QCoreApplication.instance() or QCoreApplication(['yingxu'])
    output=sys.stdout
    with contextlib.redirect_stdout(None):
        code,result=invoke(argv,sys.stderr)
    if output:
        def scrub(value):
            if isinstance(value,dict):return {k:scrub(v) for k,v in value.items()}
            if isinstance(value,(tuple,list)):return [scrub(v) for v in value]
            return safe(value) if isinstance(value,(str,Path)) else value
        text=json.dumps(scrub(result),ensure_ascii=not output.isatty(),default=str,allow_nan=False)
        print(text,file=output,flush=True)
    return code
