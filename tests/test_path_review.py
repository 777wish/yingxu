"""Real, disposable media and draft files. Mocked enhancement service."""
from pathlib import Path
import shutil,unittest
from unittest.mock import patch
import path_review as loc, test_auto_replace as fixtures
import auto_replace as ar, resume_queue as journal, workflows as flow
from verify_media import digest
import dreama_c as c
quiet=fixtures.quiet

class ReviewPaths(unittest.TestCase):
    def setUp(self):
        f=self.f=fixtures.AutoReplace();self.addCleanup(f.doCleanups);f.setUp()
        self.output=f.r/'结果';self.output.mkdir()
        self.work=f.r/'工作副本';self.work.mkdir()
        self.target=self.work/'改名.mp4'
        shutil.copyfile(f.old,self.target)
    def test_one_of_two(self):
        f=self.f;f.twin();x=f.bind()
        [y]=loc.plan_paths([x],{0:((f.second,),self.output)},quiet,f.book)
        self.assertEqual(loc.targets(x),(f.target,f.second))
        self.assertEqual(loc.targets(y),(f.second,))
        f.finish(y)
        self.assertEqual(y.status,'已回套',y.detail)
        self.assertEqual(digest(f.target),digest(f.old))
        self.assertEqual(digest(f.second),digest(f.hd))
        self.assertEqual(digest(self.output/x.clip.dest.name),digest(f.hd))
        self.assertFalse(x.clip.dest.exists())
    def test_alternate_target_and_backup(self):
        f=self.f
        [y]=loc.plan_paths([f.bind()],{0:((self.target,),None)},quiet)
        f.finish(y)
        self.assertEqual(y.status,'已回套',y.detail)
        self.assertEqual(digest(f.target),digest(f.old))
        self.assertEqual(digest(self.target),digest(f.hd))
        self.assertTrue(f.backups.is_dir())
    def test_change_only_output(self):
        f=self.f;x=f.bind()
        [y]=loc.plan_paths([x],{0:(None,self.output)},quiet)
        self.assertEqual(loc.targets(y),loc.targets(x))
        f.finish(y)
        self.assertEqual(y.status,'已回套',y.detail)
        self.assertEqual(digest(y.clip.dest),digest(f.hd))
    def test_single_episode(self):
        f=self.f;x=f.bind()
        x.replacement=None
        [y]=loc.plan_paths([x],{0:(None,self.output)},quiet)
        f.finish(y)
        self.assertEqual(y.status,'已回套',y.detail)
        self.assertEqual(digest(f.target),digest(f.hd))
    def test_save_without_replacing(self):
        f=self.f;x=f.bind()
        [y]=loc.plan_paths([x],{0:((self.target,),self.output)},quiet)
        f.finish(y,False)
        self.assertEqual(y.status,'已保存',y.detail)
        self.assertEqual(y.clip.dest.parent,self.output)
        self.assertEqual(digest(self.target),digest(f.old))
        self.assertFalse(f.backups.exists())
    def test_content_not_name(self):
        f=self.f;x=f.bind()
        self.assertEqual(loc.match_directory([x],self.work,quiet)[id(x)],(self.target,))
        shutil.copyfile(f.old,self.work/'duplicate.mp4')
        with self.assertRaises(ValueError):loc.match_directory([x],self.work,quiet)
        self.assertEqual(loc.match_directory([x],f.d,quiet)[id(x)],(f.target,))
    def test_wrong_file_and_invalid_location(self):
        f=self.f;x=f.bind()
        for change in [((),None),((f.src,),None),((f.hd,),None),((self.target,self.target),None),
                       (None,f.src.parent),(None,f.local),(None,self.output/'missing')]:
            with self.subTest(change=change),self.assertRaises((ValueError,c.Issue,OSError)):
                loc.plan_paths([x],{0:change},quiet)
        self.assertEqual(loc.targets(x),(f.target,))
        self.assertEqual(x.clip.dest.parent,f.out)
        f.upload.assert_not_called()
    def test_existing_result_kept(self):
        f=self.f;x=f.bind()
        previous=self.output/x.clip.dest.name
        previous.write_bytes(b'original')
        with self.assertRaises(c.Issue):loc.plan_paths([x],{0:(None,self.output)},quiet)
        self.assertEqual(previous.read_bytes(),b'original')
    def test_changed_before_submission(self):
        f=self.f;x=f.bind()
        [y]=loc.plan_paths([x],{0:((self.target,),None)},quiet)
        run=f.queue(y)
        self.target.write_bytes(b'new')
        run.cycle(quiet)
        self.assertEqual(y.status,'需核对');f.upload.assert_not_called()
    def test_resume_modified_targets(self):
        f=self.f;f.twin();x=f.bind()
        [y]=loc.plan_paths([x],{0:((f.second,),self.output)},quiet)
        run=f.queue(y);run.cycle(quiet)
        path=f.r/'job.batch'
        journal.checkpoint(run,path,f.root)
        [z]=journal.restore(journal.read(path),f.book,quiet)
        self.assertEqual(z.status,'跟踪原任务',z.detail)
        self.assertEqual(loc.targets(z),(f.second,))
        new=flow.Run([z],f.book,'low',0,True);new.cycle(quiet)
        self.assertEqual(z.status,'已回套',z.detail)
        self.assertEqual(digest(f.second),digest(f.hd))
        self.assertEqual(digest(f.target),digest(f.old))
        f.upload.assert_called_once()
    def test_resume_waiting_for_unlock(self):
        f=self.f;x=f.bind()
        [y]=loc.plan_paths([x],{0:((self.target,),self.output)},quiet)
        with patch.object(flow,'conform',return_value='等待释放'):
            run=f.finish(y)
        path=f.r/'job.batch'
        journal.checkpoint(run,path,f.root)
        [z]=journal.restore(journal.read(path),f.book,quiet)
        self.assertEqual(z.status,'可回套',z.detail)
        new=flow.Run([z],f.book,'low',0,True);new.cycle(quiet)
        self.assertEqual(z.status,'已回套',z.detail)
        self.assertEqual(digest(self.target),digest(f.hd))
        f.upload.assert_called_once()
    def test_existing_hd_only(self):
        f=self.f;x=f.bind()
        x.hd=f.hd;x.hdsha=digest(f.hd);x.clip=None;x.replacement=None;x.status='可回套'
        [y]=loc.plan_paths([x],{0:((self.target,),None)},quiet)
        run=flow.Run([y],None,'low',0,True);run.cycle(quiet)
        self.assertEqual(y.status,'已回套',y.detail)
        self.assertEqual(digest(self.target),digest(f.hd))
        f.upload.assert_not_called()
