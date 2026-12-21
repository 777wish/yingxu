"""Explicit, reversible file choices on the final review page. No writes in this module."""
from dataclasses import replace
from pathlib import Path
from collections import defaultdict
import os
import project_index as pi, auto_replace as ar, dreama_c as c, studio
from verify_media import require, plain
from pair_recovery import stable_digest
from enhance_jobs import validate_dest, message
from skin import *
import enhance_ui as ui
from panels import choose


def targets(x):
    if x.replacement:return x.replacement.paths
    return (x.target,) if x.target else ()


def copy_rows(items):
    clones=[replace(x) for x in items]
    copies={id(a):b for a,b in zip(items,clones)}
    for x in clones:
        if x.source_item is not None:x.source_item=copies.get(id(x.source_item),x.source_item)
    return clones


def match_directory(rows,folder,report):
    root=pi.local_media(folder) or folder
    require(root.is_absolute() and pi.entry(root) and root.resolve()==root,"请选择有效的原素材目录或剪映工程。")
    sizes=set()
    for x in rows:
        sizes.add((x.clip or x.paired_clip).size if (x.clip or x.paired_clip) else x.target.stat().st_size)
    found=defaultdict(list)
    for p in root.iterdir():
        if p.suffix.lower()!='.mp4' or not plain(p) or p.stat().st_size not in sizes:continue
        report("匹配原片  ·  "+p.name)
        found[stable_digest(p)[0]].append(p)
    result={}
    for x in rows:
        hit=found.get(x.sha,[])
        require(len(hit)==1,f'{x.name} 匹配到 {len(hit)} 份原片。请用「修改本条」单独选择。本批未更改。')
        result[id(x)]=tuple(hit)
    return result


def bind_explicit(x,paths):
    require(x.target and paths and not x.approval,"请保留至少一份替换文件，或在确认页关闭自动替换。")
    if not x.clip and not x.paired_clip:
        require(x.project and x.hd,"无法确认原素材来源")
        rows=[r for r in studio.load_project(x.project)['rows'] if r['ep']==x.ep and r['name']==x.name]
        require(len(rows)==1,"找不到唯一原片，请重新搜索。")
        src=studio.archive_dir(x.project,x.ep,rows)/x.name
        x.paired_clip=replace(c.inspect(src,x.hd.parent,"原素材",None),dest=x.hd)
    x.manual_paths=tuple(paths)
    x.target=paths[0]
    x.replacement=ar.resolve(x)
    x.evidence=x.replacement.label
    x.detail="已按文件内容核对手动指定的替换位置。"


def plan_paths(items,changes,report,book=None):
    """Build an independent candidate list. A failure leaves the bill and queue untouched."""
    proposed=copy_rows(items)
    reserved={Path(r['dest']):r['sha'] for r in (book.rows() if book else [])
              if r['state'] not in ('失败','已取消') and r.get('dest')}
    results=set();work=set();identities=set()
    for index,x in enumerate(proposed):
        if not x.eligible():continue
        paths,out=changes.get(index,(None,None))
        if index in changes:
            report("核对文件位置  ·  "+x.name)
            if out is not None:
                require(x.clip is not None and not x.hd,"该条已有高清，不移动现有文件。")
                require(out.is_absolute() and pi.entry(out) and out.resolve(strict=True)==out and os.access(out,os.W_OK),
                        "请选择已存在、未重定向且可写的结果目录")
                x.clip=replace(x.clip,dest=out/x.clip.dest.name)
                x.output_dir=out
                validate_dest(x.clip)
                require(reserved.get(x.clip.dest,x.sha)==x.sha,"结果位置已被另一个任务占用。")
                # A split draft normally discovers its result in the archive directory.
                # Preserve its exact target if the result is now being saved elsewhere.
                if x.target and not x.replacement and paths is None:paths=targets(x)
            if paths is not None:bind_explicit(x,paths)
            x.confirm_source()
            if x.replacement:require(ar.resolve(x)==x.replacement,"原片或工程发生变化，请重新核对。")
        for p in targets(x):
            stat=p.stat()
            ident=(stat.st_dev,stat.st_ino)
            require(p not in work and (not stat.st_ino or ident not in identities),"多条素材指向同一替换文件，请检查。")
            work.add(p);identities.add(ident)
        path=x.hd or (x.clip.dest if x.clip else None)
        if path:
            require(path not in results,"多条素材将保存到同一文件，请分开选择目录。")
            results.add(path)
    require(not (work & results),"结果文件与替换目标冲突。")
    return proposed


class Edit(ui.Window):
    def __init__(self,bill,index,mode='one'):
        super().__init__(bill,{'one':'修改本条位置','target':'批量指定替换目录','output':'批量更改结果目录'}[mode],765)
        self.index=index;self.mode=mode;self.bill=bill;self.proposed=None
        self.list=None;self.field=None;self.initial=None
        self.items=bill.items
        self.x=x=self.items[index] if index>=0 else None
        if mode=='one':
            self.l.addWidget(label(bench_name(x),WHITE,17,True))
            if x.target:
                row,h=box(gap=7);h.addWidget(label("替换文件",WHITE,14,True))
                h.addStretch()
                h.addWidget(btn("重新选择文件…","folder",self.browse_files,"soft"))
                self.l.addWidget(row)
                self.sub("只替换打勾的文件。取消勾选可排除多余副本，双击路径可直接改。只接受与原片内容一致的本地 MP4。")
                self.list=QListWidget();self.list.setMinimumHeight(91);self.list.setMaximumHeight(161)
                self.list.setStyleSheet("QListWidget{background:#F3F7F6;border:1px solid #DAE5E3;border-radius:10px;padding:5px;} QListWidget::item{padding:5px;}")
                self.list.setTextElideMode(Qt.ElideMiddle)
                self.files(targets(x))
                self.l.addWidget(self.list)
            if x.clip and not x.hd:self.directory('结果保存目录',x.clip.dest.parent)
            elif x.hd:self.sub('已保存的高清文件保持原位。'+str(x.hd))
        elif mode=='target':
            n=sum(1 for t in self.items if t.eligible() and t.target)
            self.l.addWidget(label(f"重新匹配 {n} 条素材的替换文件",WHITE,18,True))
            self.sub("选择剪映工程目录或存放原片的文件夹。逐条核对文件内容，忽略文件名。缺少匹配或出现多个相同副本时，整批保留原设置。")
            self.directory("原素材所在目录",next(t.target.parent for t in self.items if t.eligible() and t.target))
        else:
            todo=[t for t in self.items if t.eligible() and t.clip and not t.hd]
            self.l.addWidget(label(f"更改 {len(todo)} 条结果的保存目录",WHITE,18,True))
            self.sub("所有新结果将直接放在所选目录，保留原有文件名。已保存的高清文件不会移动。")
            self.directory("统一保存到",todo[0].clip.dest.parent)
        self.note=label("此处仅核对位置，返回确认页后才可提交。",DIM,12)
        self.note.setWordWrap(True);self.l.addWidget(self.note)
        self.footer("应用到本次任务")
        self.resize(765,self.sizeHint().height())
    def files(self,paths):
        self.list.clear()
        for p in paths:
            it=QListWidgetItem(str(p));it.setToolTip(str(p));it.setFlags(it.flags()|Qt.ItemIsEditable|Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked);self.list.addItem(it)
    def browse_files(self):
        files,_=QFileDialog.getOpenFileNames(self,"选择本条需要替换的文件",str(self.x.target.parent),"原素材 (*.mp4)")
        if files:self.files(files)
    def directory(self,title,initial):
        self.l.addWidget(label(title,WHITE,14,True))
        self.initial=initial
        self.field=QLineEdit(str(initial));self.field.setClearButtonEnabled(True)
        row,h=box(gap=9);h.addWidget(self.field,1)
        def browse():
            p=choose(self,title,self.field.text() or initial)
            if p:self.field.setText(str(p))
        h.addWidget(btn('浏览…','folder',browse));self.l.addWidget(row)
        if self.mode=='one':
            self.sub('文件名  '+self.x.clip.dest.name)
        if self.mode!='target':
            self.sub("改到分集超分目录以外时，可从任务记录定位文件。画廊自动配对仍读取原分集目录。")
    def status(self,s):
        self.note.setText(self.note.fontMetrics().elidedText(s,Qt.ElideMiddle,680))
    def lock(self,on):
        for b in self.findChildren(QPushButton):b.setEnabled(not on)
        for w in (self.list,self.field):
            if w is not None:w.setEnabled(not on)
    def failed(self,e):
        self.note.setStyleSheet('color:'+DANGER+';font-size:12px')
        self.note.setText(str(e) if isinstance(e,(c.Issue,ValueError,OSError)) else message(e))
        self.adjustSize()
    def accept(self):
        if self.busy:return
        folder=Path(self.field.text().strip().strip('"')) if self.field is not None else None
        paths=None
        if self.list is not None:
            paths=tuple(Path(it.text().strip().strip('"')) for it in (self.list.item(i) for i in range(self.list.count())) if it.checkState()==Qt.Checked)
            if paths==targets(self.x):paths=None
        if self.mode=='one' and folder==self.initial:folder=None
        if self.mode=='one' and folder is None and paths is None:return self.reject()
        if paths is not None and not paths:
            return self.failed(ValueError('至少勾选一份替换文件，或返回确认页取消自动替换。'))
        def run(report):
            if self.mode=='target':
                selected=[x for x in self.items if x.eligible() and x.target]
                matches=match_directory(selected,folder,report)
                updates={i:(matches[id(x)],None) for i,x in enumerate(self.items) if id(x) in matches}
            elif self.mode=='output':
                updates={i:(None,folder) for i,x in enumerate(self.items) if x.eligible() and x.clip and not x.hd}
            else:updates={self.index:(paths,folder)}
            return plan_paths(self.items,updates,report,self.bill.book)
        def applied(proposed):
            self.proposed=proposed;QDialog.accept(self)
        self.run("正在核对…",run,applied,self.failed)


def bench_name(x):
    import bench
    return bench.short(x.name)
