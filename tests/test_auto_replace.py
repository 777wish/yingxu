"""No network, no user files. Exercise the real queue, media checks, backup and restore."""
import json,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import MagicMock,patch
import av
import auto_replace as ar, dreama_c as c, enhance_jobs as jobs
import project_index as pi, media_access, studio, swap, workflows as flow
from verify_media import digest

def video(p,scale=1,light=46,count=12):
    with av.open(str(p),"w",format="mp4") as container:
        stream=container.add_stream("mpeg4",rate=24)
        stream.width,stream.height=64*scale,112*scale
        stream.pix_fmt="yuv420p"
        for i in range(count):
            frame=av.VideoFrame(stream.width,stream.height,"yuv420p")
            for j,plane in enumerate(frame.planes):
                plane.update(bytes([128 if j else light+i])*plane.buffer_size)
            for packet in stream.encode(frame):container.mux(packet)
        for packet in stream.encode():container.mux(packet)

def quiet(*args):pass

class AutoReplace(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.r=Path(tmp.name).resolve()
        self.root=self.r/"归档";self.d=self.r/"总工程"
        self.local=self.d/"Resources"/"local";self.local.mkdir(parents=True)
        self.draft=self.d/"draft_content.json";self.draft.write_text('{}')
        self.src=pi.group(self.root,181)/"181-A.mp4";self.src.parent.mkdir(parents=True)
        self.out=pi.group(self.root,181,True);self.out.mkdir()
        self.target=self.local/"01.mp4";self.second=self.local/"02.mp4"
        self.old=self.r/"原始.mp4";self.hd=self.r/"增强.mp4"
        video(self.old);video(self.hd,2)
        for p in (self.target,self.src):shutil.copyfile(self.old,p)
        self.obj=dict(name=self.src.name,ep=181,archive=digest(self.src),blocked=False,source_projects=[str(self.d)])
        self.index()
        self.backups=self.r/"备份"
        self.api=MagicMock();self.api.ids=dict(userId=888,teamId=123)
        self.api.call.side_effect=lambda method,**kw:dict(id="900",status="SUCCEEDED",url="mock")
        self.book=jobs.Jobs(self.api,self.r/"db")
        self.upload=self.hook(c,'upload',return_value='offline')
        self.hook(jobs,'fetch',side_effect=lambda url,dest,progress:shutil.copyfile(self.hd,dest))
        original=studio.commit
        def isolated(plans,yes):
            for folder in plans:self.assertTrue(folder.is_relative_to(self.r))
            return original(plans,yes,self.backups)
        self.hook(studio,"commit",side_effect=isolated)
    def hook(self,module,name,**kw):
        p=patch.object(module,name,**kw);self.addCleanup(p.stop);return p.start()
    def index(self):
        (self.root/pi.HERE).write_text(json.dumps(dict(version=1,projects=[str(self.d)],rows=[self.obj])))
    def twin(self):
        shutil.copyfile(self.old,self.second)
        self.obj['local_copies']=[dict(project=str(self.d),file=p.name) for p in (self.target,self.second)]
        self.index()
    def item(self,src=None):
        path=src or self.src
        clip=c.inspect(path,self.out,"原素材")
        return flow.Item(0,path.name,clip=clip,sha=digest(path),status="待超分")
    def bind(self):
        x=self.item()
        ar.bind([x],self.root,{self.src:(181,self.src.name,self.d)},set(),quiet)
        return x
    def queue(self,x,auto=True):
        price=flow.plan([x],self.book,'low',quiet)
        self.assertEqual(price,1,x.detail)
        return flow.Run([x],self.book,'low',price,auto)
    def finish(self,x,auto=True):
        run=self.queue(x,auto)
        run.cycle(quiet);run.cycle(quiet)
        return run
    def test_two_draft_copies_one_job_and_restore(self):
        self.twin()
        x=self.bind();self.assertEqual(x.replacement.paths,(self.target,self.second))
        run=self.finish(x);self.assertFalse(run.pending())
        self.assertEqual(x.status,"已回套",x.detail);self.upload.assert_called_once()
        for p in (self.target,self.second,x.clip.dest):self.assertEqual(digest(p),digest(self.hd))
        self.assertEqual(digest(self.src),digest(self.old))
        self.assertEqual(self.draft.read_text(),'{}')
        [(job,meta)]=swap.history(self.backups)
        self.assertEqual(len(meta['files']),2)
        swap.restore(job,meta)
        for p in (self.target,self.second):self.assertEqual(digest(p),digest(self.old))
    def test_default_off(self):
        x=self.item()
        self.finish(x,False)
        self.assertEqual(x.status,"已保存")
        self.assertEqual(digest(self.target),digest(self.old));self.assertFalse(self.backups.exists())
    def test_cancel_at_confirmation(self):
        x=self.bind()
        self.finish(x,False)
        self.assertEqual(x.status,"已保存")
        self.assertFalse(x.target);self.assertFalse(self.backups.exists())
    def test_explicit_manual_file(self):
        path=self.r/"我的文件.mp4";shutil.copyfile(self.old,path)
        x=self.item(path)
        ar.bind([x],None,{}, {path},quiet)
        self.assertEqual(x.replacement.kind,"本地原片")
        self.finish(x)
        self.assertEqual(x.status,"已回套",x.detail)
        self.assertEqual(digest(path),digest(self.hd));self.assertEqual(digest(self.target),digest(self.old))
    def test_direct_archive_blocked(self):
        x=self.item()
        ar.bind([x],None,{}, {self.src},quiet)
        self.assertFalse(x.eligible())
    def test_ambiguous_or_disappeared_draft(self):
        for idx in ({self.src:(181,self.src.name,None)},{}):
            x=self.item()
            ar.bind([x],self.root,idx,set(),quiet)
            self.assertFalse(x.eligible())
    def test_unknown_second_copy(self):
        shutil.copyfile(self.old,self.second)
        self.assertFalse(self.bind().eligible())
    def test_target_added_after_consent(self):
        x=self.bind();run=self.queue(x);run.cycle(quiet)
        self.twin()
        run.cycle(quiet)
        self.assertEqual(x.status,"需核对")
        self.assertEqual(digest(self.target),digest(self.old))
        self.assertTrue(x.clip.dest.exists());self.assertFalse(self.backups.exists())
    def test_no_external_guess(self):
        self.target.rename(self.r/self.src.name)
        self.obj.update(target=str(self.r/self.src.name),found=str(self.r/self.src.name));self.index()
        self.assertFalse(self.bind().eligible())
    def test_link_must_still_be_in_draft(self):
        p=self.r/self.src.name
        self.target.rename(p)
        self.obj.update(target=str(p));self.index()
        self.draft.write_text(json.dumps({'file_path':str(p)}))
        x=self.bind()
        self.assertEqual(x.replacement.kind,'工程外链')
        run=self.queue(x);run.cycle(quiet);self.draft.write_text('{}')
        run.cycle(quiet)
        self.assertEqual(x.status,"需核对");self.assertEqual(digest(p),digest(self.old))
    def test_occupied_then_released(self):
        x=self.bind()
        with patch.object(media_access,"inspect_files",return_value=media_access.Blocked({self.target:'文件被占用'})):
            run=self.finish(x)
        self.assertEqual(x.status,"等待释放")
        self.assertFalse(self.backups.exists())
        run.cycle(quiet)
        self.assertEqual(x.status,"已回套",x.detail)
        self.upload.assert_called_once()
    def test_changed_while_paying(self):
        x=self.bind()
        self.upload.side_effect=lambda *_:self.target.write_bytes(b'changed')
        run=self.queue(x);run.cycle(quiet)
        self.assertFalse(self.book.rows());self.api.call.assert_not_called()
        self.assertEqual(self.target.read_bytes(),b'changed')
    def test_conflicting_destinations(self):
        a,b=self.bind(),self.bind()
        ar.bind([a,b],self.root,{self.src:(181,self.src.name,self.d)},set(),quiet)
        self.assertFalse(a.eligible());self.assertFalse(b.eligible())
    def test_invalid_result_frame_count(self):
        video(self.hd,2,count=10)
        x=self.bind();self.finish(x)
        self.assertEqual(x.status,"需核对")
        self.assertFalse(self.backups.exists());self.assertEqual(digest(self.target),digest(self.old))
    def test_wrong_video(self):
        video(self.hd,2,light=169)
        x=self.bind();self.finish(x)
        self.assertEqual(x.status,"需核对")
        self.assertFalse(self.backups.exists());self.assertEqual(digest(self.target),digest(self.old))
    def test_backup_failure(self):
        x=self.bind()
        self.hook(swap,'backup_file',side_effect=OSError("disk full"))
        self.finish(x)
        self.assertEqual(x.status,'需核对')
        self.assertEqual(digest(self.target),digest(self.old))
    def test_roll_back_both_if_second_locked(self):
        self.twin();x=self.bind()
        original=swap.swap_file
        def fail_second(source,target,*rest):
            if target==self.second:raise ValueError('busy')
            original(source,target,*rest)
        self.hook(swap,'swap_file',side_effect=fail_second)
        self.finish(x)
        self.assertEqual(x.status,'需核对')
        for p in [self.target,self.second]:self.assertEqual(digest(p),digest(self.old))
    def test_final_cannot_bind(self):
        x=self.item()
        x.clip=c.inspect(self.src,self.out,"粗剪成片")
        ar.bind([x],self.root,{self.src:(181,self.src.name,self.d)},set(),quiet)
        self.assertFalse(x.eligible())
