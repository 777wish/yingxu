"""In-process video decoding. No external ffmpeg programs or console windows."""
import av
from functools import lru_cache
from fractions import Fraction
from pathlib import Path
from hashlib import sha256
import os

def ensure(test, msg):
    if not test: raise ValueError(msg)

def info(v):
    cc=v.codec_context
    ensure(v.duration and v.time_base and v.average_rate, "缺少时间信息，需人工核对")
    return cc.width,cc.height,float(v.average_rate),float(v.duration*v.time_base),int(v.frames or 0)

def read_video(p):
    with av.open(str(p)) as c:
        ensure(len(c.streams.video)==1 and len(c.streams.audio)<=1,"多轨素材需人工核对")
        v=c.streams.video[0]
        w,h,f,t,n=info(v)
        ensure(not v.sample_aspect_ratio or v.sample_aspect_ratio==1,"像素比例异常")
        pts=[]
        a=c.streams.audio[0] if c.streams.audio else None
        hasher=sha256()
        for q in c.demux(*([v,a] if a is not None else [v])):
            if not q.size:continue
            if q.stream.index==v.index:
                ensure(q.pts is not None,"缺少视频时间戳")
                pts.append(q.pts)
            elif a is not None:hasher.update(q)
        pts.sort()
        ensure(len(pts)>1 and (not n or len(pts)==n),"帧数无法核对")
        audio=(a.codec_context.name,a.codec_context.sample_rate,a.codec_context.channels,hasher.digest()) if a else None
        return w,h,f,t,[x*float(v.time_base) for x in pts],audio,float((a.start_time or 0)*a.time_base) if a else 0.

def samples(p,count,all_frames=False):
    positions=range(count) if all_frames else {round(k*(count-1)/6) for k in range(7)}
    frames=[]
    with av.open(str(p)) as c:
        stream=c.streams.video[0]
        stream.codec_context.thread_count=4
        stream.thread_type='AUTO'
        for i,f in enumerate(c.decode(stream)):
            if i not in positions:continue
            ensure(not f.rotation,"有旋转信息，需要人工核对")
            plane=f.reformat(width=32,height=48,format="gray",interpolation="AREA").planes[0]
            raw=bytes(plane)
            frames.append(b"".join(raw[y*plane.line_size:y*plane.line_size+32] for y in range(48)))
    ensure(len(frames)==len(positions),"抽样画面数量不一致")
    return frames

def compare(a,b,*,all_frames=False):
    w,h,f,t,pts,sound,offset=read_video(a)
    W,H,F,T,PTS,SOUND,OFFSET=read_video(b)
    ensure(W>w and H>h,"宽高未同时提升")
    ensure(abs((W*h)/(H*w)-1)<=.015,"画幅变化超过 1.5%")
    ensure(len(pts)==len(PTS),f"帧数不一致 {len(pts)} / {len(PTS)}")
    ensure(f>0 and abs(F-f)<=.01,f"平均帧率不一致 {f:.4f} / {F:.4f}")
    delta=max(abs(x-y) for x,y in zip(pts,PTS))
    ensure(max(delta,abs(t-T),abs(offset-OFFSET))<0.49/f,"时长或帧时间偏差过大")
    ensure(sound==SOUND,"音轨、采样率或声道不一致")
    left,right=samples(a,len(pts),all_frames),samples(b,len(PTS),all_frames)
    diffs=[sum(abs(x-y) for x,y in zip(u,v))/len(u) for u,v in zip(left,right)]
    ensure(max(diffs)<18 and sum(diffs)/len(diffs)<9,"抽样内容差异大，可能是其他版本")
    return f"{w}×{h} → {W}×{H}，{len(pts)} 帧，最大帧偏差 {delta*1000:.2f} ms，"+("音轨一致" if sound else "均无音轨")

def image(path,pos,maxsize):
    from PySide6.QtGui import QImage
    with av.open(str(path)) as c:
        v=c.streams.video[0]
        v.codec_context.thread_count=2
        w,h,f,t,n=info(v)
        target=int((v.start_time or 0)+(v.duration-1)*min(max(pos,0),1))
        c.seek(max(0,target),stream=v)
        frame=None
        for fr in c.decode(v):
            frame=fr
            if fr.pts is None or fr.pts>=target:break
        if frame is None:raise ValueError("无法解码")
        ratio=min(maxsize/max(w,h),1)
        fr=frame.reformat(width=max(1,round(w*ratio)),height=max(1,round(h*ratio)),format='rgb24')
        plane=fr.planes[0]
        return (w,h,f,t,n),QImage(bytes(plane),fr.width,fr.height,plane.line_size,QImage.Format_RGB888).copy()
