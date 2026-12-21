"""Read-only sources for timeline splitting. Never obtain media from another draft."""
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass,field
import re
import av
from project_index import plain_json,group,HERE,episode_view
from verify_media import digest,plain,stamp

VIDEO={'.mov','.mp4','.avi','.mkv','.m4v'}
AUDIO={'.wav','.mp3','.aac','.m4a','.ogg','.flac','.opus'}
MEDIA=VIDEO|AUDIO|{'.png','.jpg','.jpeg','.webp','.bmp','.gif'}
ENHANCED=re.compile(r'视频增强|超分|(?:^|[\s._-])(?:upscaled?|enhanced?|super[\s_-]*resolution)(?=[\s._-]|$)',re.I)

def enhanced(path):
    return bool(ENHANCED.search(str(path).replace('\\','/').replace('/',' ')))

def media_name(value):
    if not isinstance(value,str) or not value or len(value)>255 or '\0' in value:return ''
    p=Path(value)
    return value if p.name==value and ':' not in value and p.suffix.lower() in MEDIA else ''

def source_path(base,value):
    if not isinstance(value,str) or not value or '\0' in value or len(value)>1800 or '://' in value:return None
    p=Path(value)
    if p.suffix.lower() not in MEDIA or str(p).startswith('\\\\') or '..' in p.parts:return None
    if not p.is_absolute():
        if p.drive or p.root:return None
        rel=value.replace('\\','/')
        p=base/'Resources'/rel.split('Resources/',1)[1] if 'Resources/' in rel else base/p
    return p

def safe_origin(src,p,title=''):
    if enhanced(p) or enhanced(title):return '检测到超分或增强标记'
    if not p.is_absolute() or str(p).startswith('\\\\') or p.resolve()!=p:return '原路径不可确认'
    if not p.is_relative_to(src):
        for parent in p.parents:
            if (parent/'Timelines/project.json').is_file() or (parent/'draft_content.json').is_file():
                return '来自另一剪映工程'
    if not plain(p):return '原文件不可用'
    return ''

def resolution_matches(p,w,h):
    if p.suffix.lower() not in VIDEO or not w or not h:return True
    try:
        with av.open(str(p)) as container:
            track=container.streams.video[0].codec_context
            return (track.width,track.height) in {(int(w),int(h)),(int(h),int(w))}
    except (IndexError,ValueError,OSError,TypeError):return False

@dataclass
class Originals:
    src:Path
    packed:dict=field(default_factory=dict)
    packed_aliases:dict=field(default_factory=dict)
    archived:dict=field(default_factory=lambda:defaultdict(set))
    blocked:dict=field(default_factory=dict)
    expected:dict=field(default_factory=dict)
    high:dict=field(default_factory=lambda:defaultdict(set))
    hashes:dict=field(default_factory=dict)
    restored:dict=field(default_factory=dict)
    ledger:object=None
    folder:Path|None=None
    def payload(self,p):
        return self.restored.get(p,p)
    def recover(self,p,original,expected):
        if not self.ledger or safe_origin(self.src,p) or safe_origin(self.src,original):return False
        if self.sha(original)!=expected or not self.ledger.matches(p,expected,self.sha(p)):return False
        if p in self.restored and self.sha(self.restored[p])!=expected:return False
        self.restored[p]=original
        return True
    def sha(self,p):
        key=p,stamp(p)
        if key not in self.hashes:
            value=digest(p)
            if stamp(p)!=key[1]:raise ValueError('核对时文件已变化，请重新检查 '+p.name)
            self.hashes[key]=value
        return self.hashes[key]
    def reject(self,p,title='',width=0,height=0):
        bad=safe_origin(self.src,p,title)
        if bad:return bad
        current=p
        p=self.payload(p)
        if self.ledger and p.suffix.lower() in VIDEO and self.sha(p) in self.ledger.enhanced:
            return '替换记录确认这是超分版，未找到对应原片'
        if not resolution_matches(p,width,height) and not (p!=current and resolution_matches(current,width,height)):
            return '分辨率与原工程记录不符'
        if p.suffix.lower() in VIDEO:
            for known in self.high.get(p.stat().st_size,()):
                if p==known or self.sha(p)==self.sha(known):return '文件内容与超分版一致'
            expected=self.expected.get(p.name.casefold())
            if expected and self.sha(p)!=expected:return '文件内容与原片归档不符'
        return ''
    def allow(self,p):
        self.archived[p.name.casefold()].add(p)
    def known_enhanced(self,p):
        if p.is_absolute() and not str(p).startswith('\\\\') and plain(p) and p.resolve()==p:
            self.high[p.stat().st_size].add(p)

def original_index(src,folder=None,*,others=()):
    """The source project must be explicitly associated. Enhanced files serve only as exclusions."""
    out=Originals(src)
    from split_lineage import select
    folder,content,out.ledger=select(src,folder,others)
    if not content:return out
    out.folder=folder
    data=episode_view(content)
    archive=[]
    for r in data['rows']:
        name=media_name(r.get('name'))
        if not name or type(r.get('ep')) is not int:continue
        origins={Path(p) for p in r.get('source_projects',[])}
        if src not in origins:continue
        ep=r.get('_archive_ep',r['ep'])
        if type(ep) is not int:continue
        if r.get('hd'):out.known_enhanced(Path(r['hd']))
        archive.append((r,group(folder,ep)/name))
    for ep in {n for r,_ in archive for n in (r['ep'],r.get('_archive_ep',r['ep']))}:
        high=group(folder,ep,True)
        if high.is_dir() and high.resolve()==high:
            for p in high.iterdir():
                if p.suffix.lower() in VIDEO:out.known_enhanced(p)
    for row,p in archive:
        key=p.name.casefold()
        # A hash record recovers the original display name, never an arbitrary input path.
        located=[c for c in row.get('local_copies',[]) if isinstance(c,dict) and Path(c.get('project',''))==src]
        if located:out.packed[key]=(p.name,[])
        expected=row.get('archive','')
        if not re.fullmatch(r'[a-fA-F0-9]{64}',expected or ''):
            out.blocked[key]='没有原片校验记录';continue
        if row.get('blocked'):
            out.blocked[key]='原片索引存在冲突';continue
        out.expected[key]=expected.lower()
        if safe_origin(src,p) or out.sha(p)!=expected.lower():
            out.blocked[key]='原片归档已变动或缺失';continue
        if out.reject(p):
            out.blocked[key]='归档与增强素材冲突';continue
        # The download and the project-local copy may have been replaced
        # independently. Never use one as evidence for a change to the other.
        found=source_path(src,row.get('found',''))
        if found and plain(found) and (safe_origin(src,found) or out.sha(found)!=expected.lower()):
            if not out.recover(found,p,expected.lower()) and not located:
                out.blocked[key]='原片与整理时的内容不一致';continue
        for value in [row.get('asset_path'),row.get('target'),*row.get('paths',[])]:
            direct=source_path(src,value)
            if direct and direct!=found and plain(direct):out.recover(direct,p,expected.lower())
        if located:
            from project_index import local_media,numbered_lines,episode,numeric_video
            from local_inventory import family
            root=local_media(src)
            ep=episode(p.name) or numeric_video(p.name)
            if not root or ep!=row.get('ep') or ep not in numbered_lines(src):
                out.blocked[key]='工程副本或集数已变化';continue
            paths=[]
            for copy in located:
                leaf=media_name(copy.get('file'))
                if not leaf or Path(leaf).suffix.lower()!=p.suffix.lower():break
                local=root/leaf
                if safe_origin(src,local):break
                if out.sha(local)!=expected.lower() and not out.recover(local,p,expected.lower()):break
                paths.append(local)
            if len(set(paths))!=len(located):
                out.blocked[key]='工程副本已变化，请重新搜索素材';continue
            out.packed[key]=(p.name,paths)
            for alias in row.get('download_aliases',[]):
                if media_name(alias) and family(alias)==family(p.name):
                    out.packed_aliases[alias.casefold()]=key
        out.allow(p)
    return out

def records(src):
    """Only local entries of the chosen draft. Ignore cached stock, previews and proxies."""
    meta=plain_json(src/'draft_meta_info.json')
    found=[]
    if isinstance(meta,dict):
        for group0 in meta.get('draft_materials') or []:
            if not isinstance(group0,dict) or group0.get('type') not in (0,'0'):continue
            for rec in group0.get('value') or []:
                if not isinstance(rec,dict):continue
                p=source_path(src,rec.get('file_Path') or rec.get('file_path'))
                if p:found.append((p,media_name(rec.get('extra_info')) or p.name,rec))
    return found
