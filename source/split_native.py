"""Native import on an owned one-timeline snapshot. Never export or edit the master."""
import sys,threading,time,uuid,shutil,os
from pathlib import Path
from dataclasses import replace
import draft_render as dr
import timeline_split as sp
import preview_copy as pc
from verify_media import plain,digest,require
from project_index import plain_json

RECEIPT='.yingxu-split.json'

class LocalLinksMissing(ValueError):
    """The native editor explicitly requested missing media on the empty snapshot."""

class WindowUnavailable(ValueError):
    """Retry only after the owned native session and its snapshot have been released."""

RELINK='剪映提示「链接媒体」，当前时间线引用的文件未找到。'

def import_state(frame):
    from jy_local_export import sig,fits
    if not fits(frame,'open'):return 'opening'
    if (frame.width(),frame.height())!=(1936,1096):return 'size'
    if sig(frame,1242,567,70,16)!='c362b3087cccb70ce441':return 'panel'
    return {'c1bee4bfe8099326e672':'keep','5c1a6dab733595abbbc0':'copy'}.get(
            sig(frame,1042,261,89,19),'unknown')

def state_message(state):
    return dict(opening='剪映编辑窗口未就绪，请检查是否有弹窗。',
                size='剪映窗口尺寸与当前自动化布局不匹配。',
                panel='剪映未显示可确认的草稿设置按钮。',
                unknown='无法确认此版剪映的导入方式。',
                media='剪映没有返回本集的素材编号，请核对这条时间线是否为空。',
                copy='剪映显示为复制至草稿，尚未确认本集文件。').get(state,'草稿未准备好。')

def media_ids(folder):
    store=plain_json(folder/'draft_virtual_store.json')
    return [a['child_id'] for row in store.get('draft_virtual_store',[]) if row.get('type')==1
            for a in row.get('value',[]) if a.get('child_id')]

def validate_request(folder,job):
    marker=plain_json(folder/pc.MARKER)
    token=marker.get('session','')
    req=plain_json(job/'split.json')
    require(req.get('mode') in ('copy','keep','discover','confirm') and job.parent==dr.CACHE/'jobs' and job.resolve()==job and job.name==req.get('job')
            and len(token)==32 and folder.name=='JYP'+token[:15] and folder.resolve()==folder
            and str(folder)==marker.get('path') and req.get('owner')==marker
            and marker.get('line')==dr.current_line(folder).get('id') and len(sp.active_lines(folder))==1
            and Path(marker['source']).parent==folder.parent and Path(marker['source'])!=folder,
            '只允许处理本次拆分新建的独立副本。')
    return req['mode']

def observed_files(session,main,check,mode):
    """Inspect only an isolated one-line copy. A bare directory has no library to thumbnail."""
    from jy_local_export import picture
    from render_evidence import pids
    folder=session.folder
    staged=sp.media_inputs(folder)
    require(staged,'总工程内没有可读的本地素材。')
    discovery=mode=='discover'
    session.step('正在核对时间线实际打开的草稿内文件' if discovery else '正在复核本集原片与素材库')
    def ready():
        check(main)
        if session.find('RelinkMediaView_','链接媒体'):
            raise ValueError('总工程内也未找到此时间线所需的全部素材，请在剪映中检查链接媒体。')
        return import_state(picture(main))=='copy'
    session.wait(ready,16,'无法确认本条时间线的「复制至草稿」状态，未更改导入方式。')
    def verify():
        require(ready(),'剪映显示的导入状态发生了变化。')
        ids=media_ids(folder)
        if discovery:
            require(not ids,'同时存在外部引用与内置素材，无法逐一确认，未创建本集。')
        else:
            require(len(ids)==len(staged)==len(set(ids)),'剪映识别的素材数与分集原片不一致。')
    verify()
    seen={}
    for _ in range(7):
        check(main)
        for path in staged:
            if session.pid in pids(path):seen[path.name]=seen.get(path.name,0)+1
        time.sleep(.45)
    verify()
    require(seen and min(seen.values())>=2,'未能稳定核对本集实际打开的文件，未按集数猜测。')
    names=sorted(seen)
    if not discovery:
        require(names==sorted(p.name for p in staged),'剪映未能读回所有原片。')
    session.put(copied=names,mode=mode)
    return 0

def configure(session,main):
    """Verified Jianying 12 controls only. Refuse unrecognised windows and layouts."""
    from jy_local_export import picture,sig,fits
    folder=session.folder
    mode=validate_request(folder,session.job)
    def check(h):
        session.verify(h)
        validate_request(folder,session.job)
        require((folder/'.locked').is_file(),'临时副本未打开。')
    check(main)
    if mode in ('discover','confirm'):return observed_files(session,main,check,mode)
    candidates=plain_json(session.job/'split.json').get('candidates',[]) if mode=='keep' and session.job else []
    session.step('剪映正在读取本条时间线的素材')
    reason='opening'
    def ready():
        nonlocal reason
        check(main)
        if session.find('RelinkMediaView_','链接媒体'):raise LocalLinksMissing(RELINK)
        frame=picture(main)
        reason=import_state(frame)
        if reason=='copy' and mode=='keep':
            raise ValueError('本时间线引用草稿内文件，请选择「复制至草稿」。')
        if reason in ('keep','copy') or (mode=='keep' and fits(frame,'open')):
            ids=media_ids(folder)
            if ids:return (reason,ids)
            reason='media'
    try:initial,ids=session.wait(ready,16,'split:not-ready')
    except ValueError as e:
        if str(e)!='split:not-ready':raise
        if candidates and reason=='media' and not media_ids(folder) and not sp.media_inputs(folder):
            doc=plain_json(folder/'common_attachment/attachment_id_mapping.json')
            if doc.get('id_mapping',{}).get('mapping')==[]:
                check(main)
                session.put(empty=True,mode=mode,copied=[],observed=[])
                return 0
        raise ValueError(state_message(reason)) from e
    time.sleep(.65)
    check(main)
    require(ready()==(initial,ids) and len(ids)==len(set(ids)),
            '剪映素材清单尚未稳定，已停止。')
    observed=[]
    if candidates:
        from render_evidence import pids
        from collections import Counter
        require(mode=='keep' and session.pid and len(candidates)<=2048,'核验范围异常。')
        sources=[Path(v) for v in candidates]
        require(all(p.is_absolute() and len(p.drive)==2 and p.suffix.lower()=='.mp4' and
                    p.resolve()==p and plain(p) for p in sources),'实际引用候选已变化。')
        session.step('正在核对单时间线副本读取的原片路径')
        seen=Counter()
        early=getattr(session,'observed_sources',None)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=12) as pool:
            for attempt in range(12):
                check(main)
                for i,owners in enumerate(pool.map(pids,sources)):
                    if session.pid in owners:seen[i]+=1
                if attempt>=2 and sum(max(seen[i],early[i] if early else 0)>=2 for i in range(len(sources)))==len(ids):break
                time.sleep(.20)
        observed=[i for i in range(len(sources)) if max(seen[i],early[i] if early else 0)>=2]
        require(ready()==(initial,ids),'核验中素材清单发生变化。')
    files=sp.media_inputs(folder)
    if mode=='keep':
        require(not files,'出现了本地素材，请改用「复制至草稿」。')
        session.step('正在保存本集封面和时长')
        time.sleep(1.2)
        check(main)
        require(ready()==(initial,ids),'生成封面时素材发生了变化。')
        session.put(copied=ids,mode=mode,observed=observed)
        return 0
    def switch(to_copy):
        check(main)
        source='keep' if to_copy else 'copy'
        require(complete(source) and not sp.media_inputs(folder),'临时副本的引用已变化。')
        session.click(main,1276,574)
        dialog=session.wait(lambda:session.find('ProjectConfigDialog_','草稿设置'),6,'未找到剪映草稿设置。')
        def selected(top):
            check(dialog)
            im=picture(dialog)
            if (im.width(),im.height())!=(344,792) or sig(im,145,230,87,42)!='a31c35f8b646b63991b6' or sig(im,26,751,130,22)!='f2478265ea97d1ada961':return False
            return im.pixelColor(134,238 if top else 262).blue()>165 and im.pixelColor(134,262 if top else 238).blue()<150
        session.wait(lambda:selected(not to_copy),4,'未能确认当前导入方式，已停止。')
        session.click(dialog,134,238 if to_copy else 262)
        session.wait(lambda:selected(to_copy),4,'剪映未允许切换临时副本的导入方式。')
        require(sorted(media_ids(folder))==sorted(ids) and not sp.media_inputs(folder),'临时副本的素材清单已变化。')
        session.click(dialog,94,760)
    def complete(state):
        if session.find('ProjectConfigDialog_','草稿设置'):return False
        current=ready()
        return bool(current and current[0]==state and sorted(current[1])==sorted(ids))
    def saved():
        return complete('copy') and len(sp.media_inputs(folder))==len(ids)
    if files:
        require(initial=='copy','临时副本出现了未确认的素材。')
    else:
        # A multi-timeline draft can have copy enabled while older clips still
        # reference external files. Re-apply that preference only on our snapshot.
        if initial=='copy':
            session.step('正在核对临时副本中尚未复制的引用')
            switch(False)
            session.wait(lambda:complete('keep'),12,'剪映未能刷新临时副本的外部引用。')
            time.sleep(.9)
            require(complete('keep'),'临时副本的导入设置尚未稳定。')
        session.step('正在复制时间线使用的文件')
        switch(True)
    session.wait(saved,180,'剪映未能完整复制本集素材，请核对媒体是否离线。')
    time.sleep(1)
    require(saved() and set(ids)==set(media_ids(folder)),'素材数量或编号在复制时发生变化。')
    session.put(copied=ids,mode=mode)
    return 0

def run(folder,notify,stop,mode,*,candidates=()):
    exe=dr.find_exe()
    require(exe and not dr.jy_running() and dr.unique_title(folder),'请完全退出剪映后再复制原片。')
    token=uuid.uuid4().hex;desktop='Conform_'+token
    jobs=dr.CACHE/'jobs';jobs.mkdir(parents=True,exist_ok=True)
    job=jobs/token;job.mkdir()
    sp.new_json(job/'split.json',dict(job=token,owner=plain_json(folder/pc.MARKER),mode=mode,candidates=list(map(str,candidates))))
    validate_request(folder,job)
    args=[sys.executable]+([] if getattr(sys,'frozen',False) else [Path(__file__).with_name('desktop.py')])
    args+=['--render-worker',desktop,exe,folder,job]
    code=dr.isolated(args,desktop,stop,job/'stop',notify,timeout=320)
    status=plain_json(job/'status.json')
    missing=code!=0 and status.get('error')==RELINK
    retry=code!=0 and (status.get('window_error') is True or status.get('error') in {
        '剪映未提供可用的导出控件，未提交超分。','剪映未能确认所选时间线，未继续操作。',
        '剪映未能打开选中工程。','剪映未就绪，请检查是否有其他对话框。',state_message('opening')})
    empty=bool(candidates and status.get('empty') is True and status.get('copied')==[])
    require(missing or retry or code==0 and (status.get('copied') or empty) and status.get('mode')==mode,status.get('error') or '剪映未完成所选导入方式，未发布新草稿。')
    for _ in range(20):
        if not dr.jy_running() and not (folder/'.locked').exists():break
        time.sleep(.5)
    require(not dr.jy_running() and not (folder/'.locked').exists(),'剪映尚未保存完毕。')
    # No full draft path in a completed worker's request file.
    if job.resolve()==job and job.parent==jobs and job.name==token:
        for name in ('status.json','split.json'):
            if plain(job/name):(job/name).unlink(missing_ok=True)
        try:job.rmdir()
        except OSError:pass
    if missing:raise LocalLinksMissing(RELINK)
    if retry:raise WindowUnavailable(status['error'])
    if candidates:
        seen=status.get('observed',[])
        require(isinstance(seen,list) and all(type(i)==int and 0<=i<len(candidates) for i in seen),'核验结果异常。')
        return status['copied'],{candidates[i] for i in seen}
    return status['copied']

def recover_files(part,files):
    """The native import generates fresh GUIDs. Join by verified contents, never by order."""
    index=part.originals
    from split_lineage import Lineage
    ledger=index.ledger or Lineage([])
    known={}
    for path,original in index.restored.items():
        known.setdefault(index.sha(path),set()).add((index.sha(original),original))
    out={};seen=set()
    for path in files:
        require(plain(path) and path.resolve()==path,'剪映返回了不可核对的文件。')
        key=digest(path)
        matches=known.get(key,set())
        if matches:
            require(len({v for v,_ in matches})==1,'同一增强文件对应多个原片，已停止。')
            sha,origin=sorted(matches)[0]
            require(not index.reject(origin) and digest(origin)==sha and origin.suffix.lower()==path.suffix.lower(),
                    '原片归档发生变化，已停止。')
        else:
            require(key not in ledger.enhanced and not sp.enhanced(path.name)
                    and not any(index.sha(p)==key for p in index.high.get(path.stat().st_size,())),
                    '发现已替换的高清文件，无法确认原片，未将其加入新草稿。')
            sha,origin=key,path
        require(sha not in seen,'剪映实际使用了同内容的多个独立编号。无法无损合并，未创建重复草稿。')
        seen.add(sha);out[path]=(origin,sha)
    return out

def collect(part,work,dst):
    version=dr.revision(part.src)
    try:return collect_once(part,work,dst)
    except WindowUnavailable as exc:
        if os.path.lexists(dst) or os.path.lexists(work) or dr.jy_running() or (part.src/'.locked').exists():raise
        part.check()
        require(dr.revision(part.src)==version,'原工程或素材发生变化，未自动重试。')
        getattr(part,'report',print)('剪映窗口暂未就绪，正在用新副本重试一次')
    try:return collect_once(part,work,dst)
    except WindowUnavailable as exc:raise ValueError('窗口重试后仍未就绪。'+str(exc)) from exc

def collect_once(part,work,dst):
    try:return collect_external(part,work,dst)
    except LocalLinksMissing as exc:
        if part.mode!='copy':
            raise ValueError('剪映提示缺少媒体，若原片在总工程内，请选「复制至草稿」。') from exc
    part.check()
    return collect_local(part,work,dst)

def collect_local(part,work,dst):
    """Stage unregistered copies for discovery, then verify a fresh, minimal project."""
    source=part.src;line=part.line['id'];stop=threading.Event()
    report=getattr(part,'report',print)
    report('剪映要求链接媒体，正在核对总工程内的相对路径')
    version=dr.revision(source)
    paths=sp.media_inputs(source)
    require(paths and all(p.resolve()==p and plain(p) for p in paths),
            '剪映提示链接媒体，总工程中没有可核对的本地文件。')
    require(shutil.disk_usage(source).free>sum(p.stat().st_size for p in paths)+64*1024**2,
            '草稿盘空间不足，无法核对本集的内置素材。')
    def discover(src,selected,stage,temp,token,notify):
        require(src==source and selected==part.line,'时间线已更新。')
        meta=sp.write_line(replace(part,title=temp.name,mode='keep'),stage,temp)
        for p in paths:sp.copy_new(p,stage/p.relative_to(src))
        return meta
    with pc.snapshot(source,line,version,report,stop,builder=discover) as probe:
        hits=run(probe,report,stop,'discover')
        used=[p for p in paths if p.name in hits]
        require(len(used)==len(hits)==len(set(hits)) and not media_ids(probe)
                and all(digest(probe/p.relative_to(source))==digest(p) for p in used),
                '剪映返回的引用与总工程内的文件不一致。')
    part.check()
    require(dr.revision(source)==version,'总工程或素材已变化。')
    linked=[(p,*info) for p,info in recover_files(part,used).items()]
    linked.sort(key=lambda x:x[1].name.casefold())
    report(f'已定位 {len(linked)} 个草稿内文件，正在复核独立分集')
    def prepare(src,selected,stage,temp,token,notify):
        require(src==source and selected==part.line,'时间线已更新。')
        return sp.write_line(replace(part,title=temp.name),stage,temp,linked=linked)
    with pc.snapshot(source,line,version,report,stop,builder=prepare) as tmp:
        from split_cover import native_summary,check_cover
        owner=plain_json(tmp/pc.MARKER)
        before=media_ids(tmp)
        names=run(tmp,report,stop,'confirm')
        require(sorted(names)==sorted(p.name for p in used) and len(before)==len(used)
                and sorted(before)==sorted(media_ids(tmp)) and dr.current_line(tmp).get('id')==line
                and len(sp.active_lines(tmp))==1 and len(sp.media_inputs(tmp))==len(used)
                and all(digest(tmp/p.relative_to(source))==sha for p,_,sha in linked),
                '独立复核后，剪映的实际文件或编号发生变化。')
        duration,_=native_summary(tmp,owner,sp.ROOT_META)
        part.check()
        require(dr.revision(source)==version,'总工程或素材已变化。')
        meta=sp.write_line(replace(part,duration=duration),work,dst,linked=linked,
                           cover=tmp/'draft_cover.jpg')
        check_cover(work/'draft_cover.jpg')
        require(len(media_ids(work))==len(used) and meta['draft_timeline_materials_size_']>0,
                '未能核对草稿内原片。')
        meta.update(used=len(used),restored=sum(p!=original for p,original,_ in linked),mode='copy')
        sp.new_json(work/RECEIPT,dict(meta=meta,stamp=digest(work/'draft_meta_info.json'),line=line,
                    source=str(source),revision=version,proof=proof(work,line)))
    return meta

def collect_external(part,work,dst):
    source=part.src;line=part.line['id'];stop=threading.Event()
    require(not dr.jy_running(),'生成分集封面和时长需要剪映已退出。')
    require(not (source/'.locked').exists(),'总工程仍在编辑。')
    def build_empty(src,selected,stage,temp,token,notify):
        require(src==source and selected==part.line,'源时间线已更新。')
        return sp.write_line(replace(part,title=temp.name,mode='keep'),stage,temp)
    report=getattr(part,'report',print)
    revision=dr.revision(source)
    with pc.snapshot(source,line,revision,report,stop,builder=build_empty) as tmp:
        owner=plain_json(tmp/pc.MARKER)
        ids=run(tmp,report,stop,part.mode)
        from split_cover import native_summary,check_cover
        duration,total=native_summary(tmp,owner,sp.ROOT_META)
        files=sp.media_inputs(tmp)
        copy=part.mode=='copy'
        require(ids and len(ids)==len(set(ids))==len(media_ids(tmp)) and
                len(files)==(len(ids) if copy else 0) and
                set(ids)==set(media_ids(tmp)) and len(sp.active_lines(tmp))==1 and dr.current_line(tmp).get('id')==line,
                '素材文件数、时间线和剪映使用记录不匹配，未写入新草稿。')
        require(digest(tmp/'draft_content.json')==digest(tmp/'Timelines'/line/'draft_content.json'),
                '剪映尚未保存完整时间线。')
        report('核对本集原片、封面和实际时长' if copy else '核对本集引用、封面和实际时长')
        sources=recover_files(part,files) if copy else {}
        work.mkdir()
        for name in ('draft_content.json','draft_content.json.bak','template-2.tmp','draft_meta_info.json',
                     'draft_virtual_store.json','draft_cover.jpg','draft_settings','draft_biz_config.json',
                     'draft_agency_config.json','attachment_pc_common.json','attachment_editing.json','draft.extra',
                     'timeline_layout.json','key_value.json','crypto_key_store.dat'):
            path=tmp/name
            if plain(path):sp.copy_new(path,work/name)
        for sub in ('common_attachment','Timelines'):
            for path in (tmp/sub).rglob('*'):
                if not plain(path) or path.suffix.lower() in sp.MEDIA and path.name!='draft_cover.jpg':continue
                require(path.resolve()==path and path.is_relative_to(tmp),'副本路径异常。')
                sp.copy_new(path,work/path.relative_to(tmp))
        restored=0
        for path,(origin,sha) in sources.items():
            target=work/path.relative_to(tmp)
            sp.copy_new(origin,target)
            require(digest(target)==sha,'保存的分集原片核对失败。')
            restored+=int(origin!=path)
        part.check()
        require(len(sp.media_inputs(work))==len(files) and media_ids(work)==media_ids(tmp)
                and dr.current_line(work).get('id')==line and len(sp.active_lines(work))==1,'新的分集草稿核验失败。')
        check_cover(work/'draft_cover.jpg')
        size=sum(p.stat().st_size for p in sp.media_inputs(work)) if copy else total
        require(size>0,'剪映未保存本集媒体大小，暂不发布。')
        meta=sp.metadata(part,dst,[],size)
        meta.update(draft_id=owner['id'],used=len(ids),restored=restored,mode=part.mode,
                    draft_cover='draft_cover.jpg',tm_duration=duration)
        require(dr.revision(source)==revision,'总工程或工程内素材已变化，请重新核对。')
        sp.new_json(work/RECEIPT,dict(meta=meta,stamp=digest(work/'draft_meta_info.json'),line=line,
                    source=str(source),revision=revision,proof=proof(work,line)))
    return meta

def proof(path,line):
    files=[path/name for name in ('draft_meta_info.json','draft_content.json','draft_cover.jpg',
           'draft_virtual_store.json','timeline_layout.json','Timelines/project.json')]
    files.append(path/'Timelines'/line/'draft_content.json')
    files.extend(sp.media_inputs(path))
    require(all(plain(f) and f.resolve()==f for f in files),'分集文件不完整或位置已改变。')
    return {f.relative_to(path).as_posix():digest(f) for f in files}

def same_job(path,source,line,mode):
    try:
        if not (sp.entry(path) and path.resolve()==path and plain(path/RECEIPT)):return False
        data=plain_json(path/RECEIPT);row=data['meta']
        return (data['source']==str(source) and data['line']==line['id'] and row['mode']==mode
                and row['draft_name']==path.name and Path(row['draft_fold_path'])==path
                and bool(data['revision']) and bool(data['proof']))
    except (KeyError,ValueError,TypeError,OSError):return False

def resume(part,path):
    """Treat interrupted runs as complete only while source and published outputs still match."""
    require(part.native and same_job(path,part.src,part.line,part.mode)
            and not (path/'.locked').exists(),'同名工程已存在或正在编辑，不会覆盖。')
    part.check()
    data=plain_json(path/RECEIPT)
    require(data['revision']==dr.revision(part.src),'总工程或素材已变化，请换用新的名称。')
    meta=read_meta(path)
    require(meta and len(sp.active_lines(path))==1 and data['proof']==proof(path,part.line['id'])
            and len(media_ids(path))==meta.get('used') and
            len(sp.media_inputs(path))==(meta['used'] if part.mode=='copy' else 0),
            '同名分集已修改或文件不完整，已保留。请换用新的名称。')
    return meta

def read_meta(path):
    meta=plain_json(path/'draft_meta_info.json')
    data=plain_json(path/RECEIPT)
    if not data:return meta if meta.get('draft_id') else {}
    row=data.get('meta',{})
    if (row.get('draft_name')==path.name and Path(row.get('draft_fold_path',''))==path and
        dr.current_line(path).get('id')==data.get('line') and data.get('stamp')==digest(path/'draft_meta_info.json')):
        if row.get('mode') in ('copy','keep'):
            from split_cover import check_cover
            check_cover(path/'draft_cover.jpg')
            require(row.get('tm_duration',0)>0 and row.get('draft_timeline_materials_size_',0)>0,
                    '本集首页信息不完整。')
        return row
    return {}
