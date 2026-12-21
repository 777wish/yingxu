"""Short-lived one-line Jianying project. Only the user's preview action registers it."""
from pathlib import Path
import os,time,uuid,shutil,hashlib,re,tempfile,json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import timeline_split as sp
import draft_render as dr
from project_index import plain_json,entry
from verify_media import require,plain,digest,stamp

MARKER='.jy_preview_owner.json'

def scope(root,lineid):
    return root/'按时间线'/hashlib.sha256(lineid.casefold().encode()).hexdigest()

def selected(src,lineid):
    rows=[x for x in sp.active_lines(src) if x['id'].casefold()==lineid.casefold()]
    require(len(rows)==1,"所选时间线已移动或删除，请重新选择。")
    return rows[0]

def fingerprint(src,line):
    """Version of a saved line. Other tab selections never determine this picture."""
    project=plain_json(src/'Timelines/project.json')
    identity=src.stat()
    relevant=(str(src),identity.st_dev,identity.st_ino,project.get('id'),project.get('config'),
              line['id'].casefold(),line['name'])
    h=hashlib.sha256(json.dumps(relevant,sort_keys=True).encode())
    from actual_refs import preview_inputs
    h.update(preview_inputs(src))
    base=src/'Timelines'/line['id']
    require(plain(base/'draft_content.json'),'请先保存选中时间线。')
    def mark(p,full):
        h.update(os.fsencode(str(p.relative_to(src))))
        h.update((digest(p) if full else str(stamp(p))).encode())
    for p in sorted(base.rglob('*')):
        if p.suffix.lower() in ('.json','.extra') and plain(p):mark(p,True)
    for name in ('draft_biz_config.json','draft_agency_config.json','key_value.json'):
        if plain(src/name):mark(src/name,True)
    for bucket in MEDIA_DIRS:
        directory=src/bucket
        if entry(directory):
            for p in sorted(directory.rglob('*')):
                if plain(p):mark(p,False)
    return h.hexdigest()

def bind_cache(out,ver,signature):
    meta=plain_json(out/ver/'preview.json')
    require(meta.get('version')==ver and meta.get('digest'),'预览版本已变化，请重试。')
    meta['timeline_inputs']=signature
    tmp=out/ver/(uuid.uuid4().hex+'.part')
    sp.new_json(tmp,meta)
    os.replace(tmp,out/ver/'preview.json')

def lookup(src,lineid,root):
    line=selected(src,lineid)
    out=scope(root,lineid)
    ver=dr.revision(src)
    signature=fingerprint(src,line)
    candidates=[out/ver]
    if entry(out):
        candidates.extend(p for p in out.iterdir() if p!=out/ver and re.fullmatch('[0-9a-f]{64}',p.name))
    for p in candidates:
        if not entry(p) or p.resolve()!=p:continue
        info=plain_json(p/'preview.json')
        if not isinstance(info,dict) or info.get('timeline_inputs')!=signature:continue
        hit=dr.cached_version(out,p.name)
        if hit and dr.revision(src)==ver:return hit,ver
    return None,ver

MEDIA_DIRS=('Resources','ai_material','subdraft','adjust_mask','matting','smart_crop','materials','media')

def build(src,line,work,dst,stop,notify):
    """Copy the saved line only. Keep project-local media IDs intact for opaque timelines."""
    def interrupted():
        require(not stop.is_set(),"已取消预览")
    def copy(p,dest):
        interrupted()
        require(p.is_relative_to(src) and plain(p) and p.resolve()==p,"工程包含重定向或缺失文件，请检查。")
        sp.copy_new(p,dest)
    k=line['id'];base=src/'Timelines'/k
    require(selected(src,k)==line and dst.parent!=src and not dst.is_relative_to(src),"所选时间线发生变化")
    work.mkdir()
    saved=plain_json(src/'Timelines/project.json')
    saved.update(timelines=[deepcopy(line)],main_timeline_id=k,id=sp.uid())
    sp.new_json(work/'Timelines/project.json',saved)
    sp.new_json(work/'timeline_layout.json',dict(activeTimeline=k,dockItems=[
        dict(dockIndex=0,ratio=1,timelineIds=[k],timelineNames=[line['name']])],layoutOrientation=1))
    for name in ('draft_settings','draft_biz_config.json','crypto_key_store.dat'):
        if plain(src/name):copy(src/name,work/name)
    timeline=work/'Timelines'/k
    for p in base.rglob('*'):
        if p.is_dir():continue
        rel=p.relative_to(base)
        if p.name in ('draft_content.json','draft_content.json.bak','template-2.tmp','template.tmp') or p.name.startswith('.'):continue
        if rel.parts[0]!='common_attachment' and p.name not in ('draft.extra','attachment_editing.json','attachment_pc_common.json','draft_cover.jpg'):continue
        for root in (work,timeline):copy(p,root/rel)
    for root in (work,timeline):
        for name in ('draft_content.json','draft_content.json.bak','template-2.tmp'):
            copy(base/'draft_content.json',root/name)
    for name in ('draft_cover.jpg','attachment_pc_common.json'):
        if not (work/name).exists() and plain(src/name):copy(src/name,work/name)
    # This is a render-only snapshot. No downloaded media, smart matches or guesses
    # about clip order. Keep audio, overlays and references to neighbouring takes.
    files=[]
    for bucket in MEDIA_DIRS:
        root=src/bucket
        if not root.exists():continue
        require(entry(root) and root.resolve()==root,'工程素材目录有重定向')
        for p in root.rglob('*'):
            if p.is_dir():
                require(entry(p) and p.resolve()==p,'工程素材目录有重定向')
            elif not p.name.endswith(('.lock','.part')):files.append(p)
    size=sum(p.stat().st_size for p in files)
    require(shutil.disk_usage(work).free>size+64*1024**2,"预览副本所需空间不足。")
    records=[]
    original={p:(title,obj) for p,title,obj in sp.records(src)}
    def prepare(p):
        rel=p.relative_to(src)
        copy(p,work/rel)
        if rel.parent==Path('Resources/local') and p.suffix.lower() in sp.MEDIA:
            title,old=original.get(p,(p.name,{}))
            return sp.media_record(sp.Asset(p,title,'预览',True,material_id=old.get('id','')),dst/rel)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,record in enumerate(pool.map(prepare,files),1):
            if record:records.append(record)
            if i==1 or i%10==0 or i==len(files):notify(f"正在准备「{line['name']}」的本地素材  {i}/{len(files)}")
    def rebase(value):
        if isinstance(value,list):return [rebase(v) for v in value]
        if isinstance(value,dict):return {k:rebase(v) for k,v in value.items()}
        if isinstance(value,str):
            for a,b in ((str(src)+os.sep,str(dst)+os.sep),(src.as_posix()+'/',dst.as_posix()+'/')):
                if value.casefold().startswith(a.casefold()):return b+value[len(a):]
        return value
    doc=plain_json(base/'draft_content.json')
    part=sp.Part(src,line,dst.name,sp.number(line['name']))
    if isinstance(doc,dict):part.duration=int(doc.get('duration') or 0)
    for p,title,old in sp.records(src):
        if not p.is_relative_to(src) and plain(p):records.append(deepcopy(old))
    meta=sp.metadata(part,dst,records,size)
    if plain(work/'draft_cover.jpg'):meta['draft_cover']='draft_cover.jpg'
    sp.new_json(work/'draft_meta_info.json',meta)
    for name in ('draft_agency_config.json','key_value.json'):
        data=plain_json(src/name)
        if data:sp.new_json(work/name,rebase(data))
    sp.new_json(work/'draft_virtual_store.json',dict(draft_materials=[],draft_virtual_store=[
        dict(type=0,value=[dict(id="",display_name="",filter_type=0,sort_type=0)]),
        dict(type=1,value=[dict(child_id=v['id'],parent_id="") for v in records if v.get('id')]),dict(type=2,value=[])]))
    require(sp.active_lines(work)==[line] and dr.current_line(work)==line and
            digest(work/'draft_content.json')==digest(base/'draft_content.json'),"副本时间线核对失败。")
    return meta

def unregister(path,identity,registry,idle,backup=None):
    """Remove one exact tool-owned row while retaining all intervening registry edits."""
    require(idle() and plain(registry) and registry.resolve()==registry,"剪映首页仍在使用，已保留临时副本。")
    before=digest(registry)
    data=plain_json(registry)
    rows=data.get('all_draft_store',[])
    require(rows and isinstance(data.get('draft_ids'),int),'无法核对剪映首页，已保留临时副本。')
    ours=[r for r in rows if Path(r.get('draft_fold_path',''))==path or r.get('draft_id')==identity]
    if not ours:return
    require(len(ours)==1 and ours[0].get('draft_id')==identity and Path(ours[0]['draft_fold_path'])==path
            and ours[0].get('draft_name')==path.name,"临时草稿标识已变化，已保留副本。")
    data['all_draft_store']=[r for r in rows if r is not ours[0]]
    data['draft_ids']=max(0,data['draft_ids']-1)
    with tempfile.TemporaryDirectory(dir=registry.parent,prefix='.jy_index_') as buf:
        tmp=Path(buf)/'index.json'
        if backup and plain(backup) and plain_json(backup)==data:
            sp.copy_new(backup,tmp)
        else:sp.new_json(tmp,data)
        require(plain_json(tmp)==data and idle() and digest(registry)==before,'草稿列表有变动，已停止清理临时项。')
        os.replace(tmp,registry)

@contextmanager
def snapshot(src,lineid,version,notify,stop,*,registry=None,idle=None,builder=None):
    registry=registry or sp.ROOT_META
    idle=idle or (lambda:not dr.jy_running())
    line=selected(src,lineid)
    token=uuid.uuid4().hex
    parent=src.parent.resolve(strict=True)
    dst=parent/("JYP"+token[:15])
    require(idle() and not (src/'.locked').exists(),'请先保存并退出剪映，然后重试此集预览。')
    require(entry(src) and src.resolve()==src and not os.path.lexists(dst),'无法建立独立预览副本。')
    with tempfile.TemporaryDirectory(dir=parent,prefix='.jy_snapshot_') as base:
        base=Path(base).resolve()
        work=base/'build'
        meta=(builder or build)(src,line,work,dst,stop,notify)
        owner=dict(session=token,path=str(dst),source=str(src),id=meta['draft_id'],line=line['id'])
        sp.new_json(work/MARKER,owner)
        ident=work.stat().st_ino
        require(idle() and not stop.is_set() and dr.revision(src)==version,'预览已取消，或原工程在准备时发生变化。')
        require(base.parent==parent and dst.parent==parent and work.resolve()==work,'预览目录异常')
        sp.publish_directory(work,dst)
        try:
            require(sp.register([dst],registry,idle,backup_dir=base)==1,"无法登记预览副本。")
            require(dr.current_line(dst)==line and len(sp.active_lines(dst))==1,"临时预览的时间线不符")
            yield dst
        finally:
            for _ in range(20):
                if idle() and not (dst/'.locked').exists():break
                time.sleep(.5)
            require(idle() and not (dst/'.locked').exists() and entry(dst) and dst.resolve()==dst and
                    dst.stat().st_ino==ident and dst.name=="JYP"+token[:15] and plain_json(dst/MARKER)==owner,
                    '临时副本仍在使用或发生变化，已保留 '+str(dst))
            unregister(dst,meta['draft_id'],registry,idle,next(base.glob('root_meta_info.before_split_*.bak'),None))
            require(idle() and not (dst/'.locked').exists() and dst.resolve()==dst and dst.parent==parent
                    and plain_json(dst/MARKER)==owner and base.parent==parent and not work.exists(),
                    '无法核实临时目录，已保留 '+str(dst))
            sp.publish_directory(dst,work)

def render(src,lineid,notify,stop,root):
    line=selected(src,lineid)
    out=scope(root,lineid)
    old,ver=lookup(src,lineid,root)
    if old:return old,ver
    waited=False
    while dr.jy_running():
        if not waited:notify("请保存并退出剪映。退出后将自动预览「"+line['name']+"」，无需切换时间线。")
        waited=True
        require(not stop.wait(2),'已取消预览')
    if waited:
        require(selected(src,lineid)['name']==line['name'],"时间线名称有变化，请重新选择。")
        old,ver=lookup(src,lineid,root)
        if old:return old,ver
    require(dr.find_exe(),'未找到本机剪映安装目录。')
    require(not stop.is_set(),'已取消预览。')
    notify("正在准备独立的「"+line['name']+"」预览副本")
    signature=fingerprint(src,line)
    with snapshot(src,lineid,ver,notify,stop) as draft:
        require(not stop.is_set(),'已取消预览。')
        path,_=dr.export_saved(draft,notify,stop,root,dr.revision(draft),lineid)
        require(not stop.is_set() and dr.revision(src)==ver,"预览已取消或原工程发生变化。")
        dr.confirm_line(draft,lineid)
        from jy_local_export import checkmovie
        checkmovie(path)
        safe=re.sub(r'[^\w-]','_',line['name'])[:32]
        require(fingerprint(src,selected(src,lineid))==signature,'本集时间线或素材已变化，请重新预览。')
        result=dr.save_preview(src,ver,path,out,tag=safe)
        bind_cache(out,ver,signature)
        return result
