"""Check native cover and timeline summary before publishing a new single-line draft."""
from pathlib import Path
from PySide6.QtGui import QImage
from verify_media import require,plain
from project_index import plain_json

def visible(image):
    if image.isNull() or min(image.width(),image.height())<8:return False
    small=image.scaled(48,48).convertToFormat(QImage.Format_Grayscale8)
    levels=bytes(small.constBits())
    return max(levels)>12 and sum(v>10 for v in levels)>=10

def check_cover(path):
    require(plain(path) and path.resolve()==path and visible(QImage(str(path))),
            '本集封面缺失或全黑，未写入剪映首页。')

def native_summary(tmp,owner,registry):
    import timeline_split as sp
    data=plain_json(registry)
    rows=[row for row in data.get('all_draft_store',[]) if row.get('draft_id')==owner['id']
          and Path(row.get('draft_fold_path',''))==tmp and row.get('draft_name')==tmp.name]
    require(len(rows)==1 and not (tmp/'.locked').exists(),'未能确认剪映刚刚保存的分集工程。')
    duration=int(rows[0].get('tm_duration') or 0)
    total=int(rows[0].get('draft_timeline_materials_size') or 0)
    require(duration>0,'剪映尚未写入这条时间线的实际时长，已停止。')
    cover=tmp/'draft_cover.jpg'
    if not cover.exists():
        line_cover=tmp/'Timelines'/owner['line']/'draft_cover.jpg'
        check_cover(line_cover)
        sp.copy_new(line_cover,cover)
    check_cover(cover)
    return duration,total

def readable_cover(part,work):
    """Use the saved timeline artwork or decode within a used source range only."""
    import av
    from split_sources import source_path
    cover=work/'draft_cover.jpg'
    if plain(cover) and visible(QImage(str(cover))):return
    mats={r.get('id'):r for r in part.doc.get('materials',{}).get('videos',[]) if isinstance(r,dict)}
    spans=[]
    for track in part.doc.get('tracks',[]):
        if track.get('visible') is False:continue
        for seg in track.get('segments',[]):
            v=mats.get(seg.get('material_id'))
            if not v or seg.get('visible') is False:continue
            asset=part.files.get(source_path(part.src,v.get('path') or v.get('file_Path') or v.get('source_path')))
            if not asset or not asset.chosen:continue
            tr=seg.get('target_timerange') or {}
            spans.append((int(tr.get('start',0)),asset.content,seg.get('source_timerange') or {}))
    for _,file,src in sorted(spans,key=lambda v:v[0]):
        try:
            with av.open(str(file)) as clip:
                stream=clip.streams.video[0]
                begin=max(0,int(src.get('start',0)))
                end=begin+max(1,int(src.get('duration') or clip.duration or 1000000))
                if begin:clip.seek(begin)
                for frame in clip.decode(stream):
                    at=int((frame.time or 0)*1000000)
                    if at<begin:continue
                    if at>=end or at>begin+2500000:break
                    rgb=frame.reformat(format='rgb24')
                    plane=rgb.planes[0]
                    image=QImage(bytes(plane),rgb.width,rgb.height,plane.line_size,QImage.Format_RGB888).copy()
                    if not visible(image):continue
                    if image.width()>960 or image.height()>960:
                        from PySide6.QtCore import Qt
                        image=image.scaled(960,960,Qt.KeepAspectRatio,Qt.SmoothTransformation)
                    require(image.save(str(cover),'JPEG',88),'无法写入本集封面。')
                    check_cover(cover)
                    return
        except (IndexError,ValueError,OSError):continue
    raise ValueError('未从已使用的画面中取得有效封面，未发布空白草稿。')
