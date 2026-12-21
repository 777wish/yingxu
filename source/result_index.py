"""Read the enhancement ledger without opening a service or moving custom outputs."""
from contextlib import closing
from pathlib import Path
import sqlite3
import dreama_c as c
from verify_media import plain, key, digest, stamp

def records(root=None):
    db=(root or c.ROOT)/'enhance-c.sqlite3'
    if not db.is_file():return {}
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
            return {(Path(src),sha):(state,Path(output)) for src,sha,state,output in con.execute(
                """SELECT src,sha,state,coalesce(nullif(saved,''),dest) FROM jobs
                   WHERE kind='原素材' AND state NOT IN ('失败','已取消') ORDER BY started""")}
    except (sqlite3.Error,OSError):return {}

def find(index,src,obj,*,verify=True):
    hit=index.get((src,obj.get('archive')))
    if not hit:return '',None
    state,out=hit
    if state!='已保存':return state,None
    try:
        if (out.is_absolute() and not str(out).startswith('\\\\') and out.parent!=src.parent
            and out.suffix.lower()=='.mp4' and key(out,True)[0]==key(src)[0]
            and plain(out) and out.resolve()==out and out.stat().st_size and plain(src)
            and (not verify or digest(src)==obj['archive'])):
            return state,out
    except OSError:pass
    return '结果待找回',None

def replaced(obj,hd):
    # Content equality on an import copy cannot establish which file the editor reads.
    try:
        import actual_refs as refs
        projects={Path(p) for p in obj.get('source_projects',[])}
        folder=Path(obj['_draft']) if obj.get('_draft') else next(iter(projects)) if len(projects)==1 else None
        if folder and refs.needed(folder,obj):return refs.confirmed(folder,obj,hd)
        if obj.get('found') or obj.get('source_candidates'):return False
        paths=[Path(d['project'])/'Resources'/'local'/d['file'] for d in obj.get('local_copies',[])
               if Path(d['file']).name==d['file']]
        if not paths or len(paths)!=len(obj['local_copies']):return False
        before=stamp(hd)
        if any(not plain(p) or p.stat().st_size!=before[0] for p in paths):return False
        sha=digest(hd)
        for p in paths:
            info=stamp(p)
            if digest(p)!=sha or stamp(p)!=info:return False
        return before==stamp(hd)
    except (OSError,KeyError,TypeError,ValueError):return False

def merge(row,job):
    """Reconcile only the exact source in the currently open project."""
    if not job.clip or job.clip.src!=row.a or job.sha!=row.obj.get('archive'):return False
    if job.status not in ('已保存','已回套','待回套','等待释放') or not job.hd or not job.hdsha:return False
    if not plain(job.hd) or row.b and row.b!=job.hd:return False
    from verify_media import DONE, MISSING
    if row.state!=MISSING and row.b!=job.hd:return False
    old=(row.b,row.state)
    row.b=job.hd
    row.obj['_saved']=True
    row.obj.pop('_remote',None)
    if job.status=='已回套':row.state=DONE
    elif row.state==MISSING:row.state='待预检'
    return old!=(row.b,row.state)
