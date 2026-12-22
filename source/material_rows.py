from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass
from verify_media import plain,EXT,key,DONE,COLLIDE,MISSING,STOP,EXTRA
from pair_recovery import CHECKING
import studio,swap,draft_links,result_index,workflows as flow,timeline_catalog as tc
from project_index import live_targets

NEW='待预检'
LOST='缺原片'
NO_PATH='待定路径'
def read_dir(d,suffix='',high=False):
    m=defaultdict(list)
    if d.is_dir():
        for p in d.iterdir():
            if p.suffix.lower() in EXT and plain(p):m[key(p,high,suffix)].append(p)
    return m

@dataclass
class Row:
    ep:int
    name:str
    a:Path
    b:Path|None
    obj:dict
    state:str
    @property
    def uid(self):return (self.ep,self.name)
    def valid(self):return self.b and self.state not in (COLLIDE,LOST,MISSING,EXTRA,CHECKING)

def material_row(ep,a,files,obj,dupe=False):
    b=files[0] if len(files)==1 else None
    if not plain(a):state=LOST
    elif dupe or len(files)>1:state=COLLIDE
    elif obj.get('_warning'):state=STOP
    elif obj.get('_copy_confirmed') and b and plain(b):state=DONE
    elif not b:state=MISSING
    elif a.stat().st_size==b.stat().st_size and swap.digest(a)==swap.digest(b):
        state=CHECKING if "archive" in obj else DONE
    elif obj.get('blocked'):state=STOP
    elif obj.get('_draft'):state=NEW
    elif not obj.get('target') or not plain(Path(obj['target'])):state=NO_PATH
    elif Path(obj["target"]).stat().st_size==b.stat().st_size and swap.digest(Path(obj["target"]))==swap.digest(b):state=DONE
    else:state=NEW
    return Row(ep,a.name,a,b,obj,state)

def project_rows(p,meta):
    """A shared, read-only view for the desktop and the agent CLI."""
    new=[]
    sets={}
    index=result_index.records()
    refs={}
    active={} if meta.get('_tabs') else live_targets(meta,refs)
    views=tc.contexts(meta) if meta.get('_tabs') else draft_links.contexts(meta,refs)
    folders={};archives={};saved_by_path={}
    for original in meta["rows"]:
        paths=active.get(original["name"],set())
        obj=dict(original) if '_line' in original else dict(original,target=str(next(iter(paths))) if len(paths)==1 else "")
        e=obj['ep']
        if e not in folders:folders[e]=flow.source_folder(views.get(e),e)
        linked=folders[e]
        if linked:
            obj['_draft']=str(linked)
            obj.setdefault('_index_target',original.get('target',''))
        if len(paths)>1:obj["note"]="工程记录了同名的多个位置，请指定实际工作目录。"
        storage=(obj.get('_store_ep',e),obj.get('_archive_ep'),obj['name'])
        if storage not in archives:
            archives[storage]=(studio.archive_dir(p,e,[obj])/obj["name"],studio.archive_dir(p,e,[obj],True))
        f,bucket=archives[storage]
        if bucket not in sets:sets[bucket]=read_dir(bucket,meta.get('suffix',''),True)
        files=sets[bucket].get(key(f),[])
        tag=f,obj.get('archive')
        if tag not in saved_by_path:saved_by_path[tag]=result_index.find(index,f,obj,verify=False)
        status,saved=saved_by_path[tag]
        if saved and (not files or files==[saved]):
            files=[saved];obj['_saved']=True
        elif not files and status:obj['_remote']=status
        if obj.get('_copy_confirmed'):
            files=[Path(obj['_copy_confirmed'])]
        row=material_row(e,f,files,obj)
        new.append(row)
    return new,views

