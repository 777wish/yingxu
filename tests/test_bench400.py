"""Offline tests for the workbench, local batch previews and receipt recovery."""
import unittest,threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_auto_replace as fixtures,workflows as flow,resume_queue as journal
import task_hub as hub,bench,dreama_c as c
from verify_media import MISSING,digest
quiet=fixtures.quiet

class RecoveryTest(unittest.TestCase):
    def setUp(self):
        f=self.f=fixtures.AutoReplace();self.addCleanup(f.doCleanups);f.setUp()
        self.file=f.r/'local.batch'
        self.loc=patch.object(journal,'location',return_value=f.r)
        self.loc.start();self.addCleanup(self.loc.stop)
    def save(self,run,stop=False):
        journal.checkpoint(run,self.file,self.f.root,stop)
        self.assertNotIn(str(self.f.root).encode(),self.file.read_bytes())
        return journal.read(self.file)
    def test_resubmit_guard(self):
        f=self.f;x=f.bind();run=f.queue(x);run.cycle(quiet)
        self.assertEqual(x.status,'增强中')
        saved=self.save(run)
        items=journal.restore(saved,f.book,quiet)
        self.assertEqual(items[0].status,'跟踪原任务',items[0].detail)
        second=flow.Run(items,f.book,'low',0,True);second.cycle(quiet)
        self.assertEqual(items[0].status,"已回套",items[0].detail)
        self.assertEqual(digest(f.target),digest(f.hd))
        self.save(second);self.assertEqual(list(journal.pending()),[])
        f.upload.assert_called_once()
    def test_crash_before_second_checkpoint(self):
        f=self.f;x=f.bind();run=f.queue(x);first=self.save(run)
        run.cycle(quiet)
        [restored]=journal.restore(first,f.book,quiet)
        self.assertEqual(restored.status,'跟踪原任务',restored.detail)
        self.assertEqual(restored.price('low'),0)
        f.upload.assert_called_once()
    def test_early_exit_and_stop(self):
        f=self.f;x=f.bind();run=f.queue(x)
        first=self.save(run)
        self.assertEqual(len(list(journal.pending())),1)
        [restored]=journal.restore(first,f.book,quiet)
        self.assertEqual(restored.price('low'),1,restored.detail)
        self.assertEqual(restored.status,'待超分')
        self.save(run,True)
        self.assertEqual(list(journal.pending()),[])
        f.upload.assert_not_called()
    def test_other_team(self):
        f=self.f;first=self.save(f.queue(f.bind()))
        with self.assertRaises(ValueError):journal.restore(first,SimpleNamespace(owner='another'),quiet)
        f.upload.assert_not_called()
    def test_new_original(self):
        f=self.f;first=self.save(f.queue(f.bind()))
        f.src.write_bytes(b'changed')
        [item]=journal.restore(first,f.book,quiet)
        self.assertEqual(item.status,'需核对')
        f.upload.assert_not_called()
    def test_no_receipt(self):
        f=self.f;first=self.save(f.queue(f.bind()))
        first['rows'][0]['state']='增强中'
        [item]=journal.restore(first,f.book,quiet)
        self.assertEqual(item.status,'需核对')
        f.upload.assert_not_called()
    def test_network_delay(self):
        f=self.f;x=f.bind();run=f.queue(x);run.cycle(quiet)
        with patch.object(f.book,'refresh_one',side_effect=OSError('offline')):
            run.cycle(quiet);self.assertEqual(x.retries,1)
        saved=self.save(run)
        items=journal.restore(saved,f.book,quiet)
        second=flow.Run(items,f.book,'low',0,False);second.cycle(quiet)
        self.assertEqual(items[0].status,'已保存',items[0].detail)
        self.assertEqual(digest(f.target),digest(f.old))
        f.upload.assert_called_once()

class Local(unittest.TestCase):
    def test_name(self):
        self.assertEqual(bench.title_parts('示例剧-第39集-39-2B 这是示例镜头-2.mp4'),('39-2B','这是示例镜头  ·  第2版'))
        self.assertEqual(bench.short('虚构片名，你准备好了吗？第二季-第189集-189-A 示例镜头名-1.mp4'),'189-A 示例镜头名-1')
    def test_quote(self):
        x=[SimpleNamespace(a=str(i),state=MISSING) for i in range(4)]
        for mode in c.MODES:
            self.assertEqual(bench.quote(x,{'0':(30.04,24,3000000),'1':(2.74,24,3500000),'2':False},mode)[1:],(33*c.mode(mode).rate,1,1))
    def test_preview_order(self):
        rows=[dict(folder=Path('temp'),ep=i,title=str(i),key=i,state="等待中") for i in range(4)]
        stop=threading.Event();called=[]
        def render(folder,note,flag,lineid,copy_line):
            called.append(lineid);self.assertTrue(copy_line)
            if lineid==0:raise ValueError('offline')
            if lineid==2:flag.set()
            return Path('ready.mp4'),'v1'
        with patch.object(hub.pc,'selected',side_effect=lambda p,k:{'name':str(k)}),patch.object(hub.dr,'render',side_effect=render):
            hub.prepare(rows,stop,quiet)
        self.assertEqual(called,[0,1,2])
        self.assertEqual([r['state'] for r in rows],['需核对','可播放','可播放','已停止'])
