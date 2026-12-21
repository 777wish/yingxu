"""Incremental, append-only delivery with an explicit manifest and review."""
import csv,re,os
from pathlib import Path
from datetime import datetime
from skin import *
from panels import Dialog,Field
from project_index import ROOT,group
from verify_media import digest,plain,require
from swap import backup_file
from pair_recovery import linked_folders
from enhance_ui import table
from collections import Counter

def existing_map(manifest):
    with manifest.open(encoding='utf-8-sig',newline='') as f:
        return [d for d in csv.DictReader(f) if d.get('集数','').isdigit() and d.get("共享盘相对路径") and d.get("SHA-256")]

def valid(s):
    return bool(s and s==s.strip().rstrip('.') and not re.search(r'[<>:"/\\|?*\x00-\x1f]',s) and s not in ('.','..') and not Path(s).is_reserved())

def prepare(rows,eps,refs,author,day,project,views):
    require(valid(author) and re.fullmatch(r'\d{4}',day),'请检查姓名与四位日期。')
    datetime.strptime("2000"+day,"%Y%m%d")
    results=[];sources={};extras=[]
    for r in rows:
        if r.ep not in eps or not plain(r.a):continue
        sha=digest(r.a);sources[r.ep,sha]=r.a
        if r.b and digest(r.b)==sha:continue
        if r.state in ("跳过","缺原片","重名","需选草稿","查找原片","已相同"):continue
        extras.append((r,sha))
    used=set()
    for item in refs:
        e=int(item['集数'])
        if e not in eps:continue
        sha=item['SHA-256'];rel=Path(item["共享盘相对路径"])
        if len(rel.parts) not in (2,3) or (len(rel.parts)==3 and rel.parent.name!='补'):continue
        if not re.fullmatch(str(e)+r'-\d+-\d+-\d{4}(?:-(?:v)?\d+)?\.(?:mp4|wav|m4a|mp3|mov)',rel.name,re.I):continue
        p=sources.get((e,sha))
        origin=Path(item.get('草稿实际文件',''))
        if not p and origin.is_absolute() and any(origin.parent==root/'Resources'/'local' for root in linked_folders(views.get(e))):
            if plain(origin) and digest(origin)==sha:p=origin
        filename=re.sub(r'(?<=-)\d{4}(?=[-.])',day,rel.name,1)
        prefix=Path(f'第{e}集-{author}')
        dest=(prefix/'补' if len(rel.parts)==3 else prefix)/filename
        results.append((p,dest,sha,'核对清单' if p else '原件缺失或已变化'))
        used.add((e,sha))
    for r,sha in extras:
        if (r.ep,sha) in used:continue
        m=re.search(rf'(?<!\d){r.ep}-(\d+)([A-Z]?)(?=\s|$|-)',r.a.stem)
        name=''
        if m and not re.search(r'补|重拍',r.name):
            shot=ord(m[2])-64 if m[2] else 1
            v=re.search(r'-(\d+)$',r.a.stem);version=int(v[1])-1 if v else 0
            filename=f'{r.ep}-{m[1]}-{shot}-{day}'+(f'-v{version}' if version>0 else '')+r.a.suffix
            root=Path(f'第{r.ep}集-{author}')
            name=(root/'补' if version>0 else root)/filename
        results.append((r.a,name,sha,'建议命名，请确认' if name else '场次不明确，请填写'))
    return results

def send(items,root):
    require(root.is_dir(),'请选择有效的交付目录。')
    known=Counter(str(dest).casefold() for _,dest,_ in items)
    require(all(n==1 for n in known.values()),"同批次出现同名目标，请修改预览。")
    report=[]
    for p,dest,sha in items:
        try:
            require(not dest.is_absolute() and not dest.drive and len(dest.parts) in (2,3) and all(valid(x) for x in dest.parts),'文件名无效')
            require(len(dest.parts)==2 or dest.parts[1]=='补','补镜只放入「补」目录')
            require(p.suffix.lower()==dest.suffix.lower() and plain(p) and digest(p)==sha,'素材已变化')
            path=root/dest
            require(path.resolve().is_relative_to(root.resolve()) and path.resolve().parent==path.parent,'目录存在跳转')
            if path.exists():
                status='已相同' if plain(path) and digest(path)==sha else '同名冲突，未覆盖'
            else:
                path.parent.mkdir(parents=True,exist_ok=True)
                backup_file(p,path,sha);status='已核对'
        except (ValueError,OSError) as err:status=str(err)
        report.append((str(dest),status))
    return report

def start(main):
    require(main.folder is not None,'请先选择分集项目。')
    d=Dialog(main,'分集交付',610)
    d.sub("仅新增到指定目录，保留已有文件。已有核对表可按内容匹配原片及修正对白。")
    author=d.field("姓名",QLineEdit(main.settings.value("author","")))
    author.setPlaceholderText("填写交付署名")
    day=d.field("日期（月日）",QLineEdit(datetime.now().strftime("%m%d")))
    dest=d.field("交付目录",Field("选择本地或共享盘文件夹",main.settings.value("delivery","")))
    options=QComboBox()
    for f in sorted(ROOT.glob('*核对*.csv'),reverse=True):options.addItem(f.name,str(f))
    options.addItem("不使用核对表","")
    d.field("核对表",options)
    every=QCheckBox("包含全部剧集");every.setChecked(main.ep is None);every.setEnabled(main.ep is not None)
    d.l.addWidget(every)
    d.footer("预览交付清单")
    if not d.exec():return
    root=dest.value()
    if not root or not root.is_dir():return warn(main,'目录不可用','请检查交付目录。')
    eps={r.ep for r in main.rows if every.isChecked() or r.ep==main.ep}
    src=options.currentData();person=author.text();date=day.text()
    def work():return prepare(main.rows,eps,existing_map(Path(src)) if src else [],person,date,main.folder,main.draft_views)
    def done(batch):
        review=Dialog(main,"核对交付文件",900);review.resize(900,590)
        review.sub('目标目录  '+str(root)+'\n可双击修改相对路径。建议命名需要逐项勾选，原件缺失项会保留。')
        t=table(['','来源','交付相对路径','依据'],[40,0,310,150],1)
        t.setEditTriggers(QAbstractItemView.DoubleClicked)
        review.l.addWidget(t,1);t.setRowCount(len(batch))
        for i,(p,rel,sha,reason) in enumerate(batch):
            a=QTableWidgetItem();a.setFlags(Qt.ItemIsEnabled)
            if p:
                a.setFlags(a.flags()|Qt.ItemIsUserCheckable)
                a.setCheckState(Qt.Checked if reason=='核对清单' else Qt.Unchecked)
            t.setItem(i,0,a)
            for j,v in enumerate([p.name if p else '缺失',str(rel),reason],1):
                q=brush(v,WHITE if j==2 else DIM);q.setToolTip(str(p) if j==1 else v)
                if j!=2:q.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable)
                t.setItem(i,j,q)
        review.footer('确认交付所选文件')
        if not review.exec():return
        picked=[(p,Path(t.item(i,2).text()),sha) for i,(p,rel,sha,_) in enumerate(batch) if p and t.item(i,0).checkState()==Qt.Checked]
        if not picked:return
        main.settings.setValue("delivery",str(root));main.settings.setValue("author",person)
        def summary(report):
            flags=[k+"    "+v for k,v in report if v not in ("已核对","已相同")]
            warn(main,"交付核对",f"共 {len(report)} 条，成功或已有 {len(report)-len(flags)} 条。\n"+'\n'.join(flags[:10]))
        main.job("分集交付与文件核对",lambda:send(picked,root),summary)
    main.job("建立只读交付清单",work,done)
