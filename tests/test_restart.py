"""Save-and-exit with real local media and ledger. Only a simulated paid endpoint."""
import os,shutil,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch,MagicMock
from PySide6.QtWidgets import QApplication,QWidget,QLabel,QFrame,QPushButton
import bench,atelier,task_hub,queue_ui as ui,resume_queue as journal
import workflows as flow, test_auto_replace as fixtures, result_index as index
import dreama_c as c,path_review,verify_media as media

quiet=fixtures.quiet

class Restart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        f=self.f=fixtures.AutoReplace();self.addCleanup(f.doCleanups);f.setUp()
        self.path=f.r/'run.batch'
        self.hook(journal,'location',return_value=f.r)
    def hook(self,obj,name,**kw):
        p=patch.object(obj,name,**kw);self.addCleanup(p.stop);return p.start()
    def save(self,run):
        journal.checkpoint(run,self.path,self.f.root,restart=True)
        return journal.read(self.path)
    def resume(self,data):
        return journal.restart_run(data,self.f.book,quiet)
    def test_repeated_restart_never_expands_budget(self):
        f=self.f
        run=f.queue(f.bind());run.set_limit(17)
        saved=self.save(run)
        run=self.resume(saved);self.assertEqual(run.cloud_limit,17)
        run.pump(quiet)
        self.assertEqual(self.save(run)['remaining'],0)
        run=self.resume(journal.read(self.path))
        self.assertEqual(run.items[0].status,'跟踪原任务')
        self.assertTrue(run.items[0].auto)
        run=self.resume(self.save(run))
        run.pump(quiet)
        self.assertEqual(run.items[0].status,'已回套',run.items[0].detail)
        self.assertEqual(media.digest(f.target),media.digest(f.hd))
        self.assertFalse(self.save(run)['restart'])
        f.upload.assert_called_once()
    def test_old_manual_queue_never_auto_starts(self):
        f=self.f;run=f.queue(f.bind())
        for stop in (False,True):
            journal.checkpoint(run,self.path,f.root,stop)
            data=journal.read(self.path)
            self.assertFalse(data['restart'])
            with self.assertRaises(ValueError):self.resume(data)
        f.upload.assert_not_called()
    def test_stale_state_pending_matches_ledger(self):
        f=self.f;run=f.queue(f.bind(),auto=False);data=self.save(run)
        run.pump(quiet)
        run=self.resume(data);run.pump(quiet)
        self.assertFalse(run.pending())
        self.assertFalse(run.items[0].auto)
        self.assertEqual(media.digest(f.target),media.digest(f.old))
        f.upload.assert_called_once()
    def test_lost_receipt_only_query(self):
        f=self.f;run=f.queue(f.bind());data=self.save(run)
        f.api.call.side_effect=c.Network('lost')
        run.pump(quiet)
        f.api.call.side_effect=lambda op,**kw:dict(items=[])
        with self.assertRaises(ValueError):self.resume(data)
        self.assertEqual(f.api.call.call_args.args[0],'find')
        f.upload.assert_called_once()
    def test_receipt_becomes_failed_at_recovery(self):
        f=self.f;run=f.queue(f.bind());data=self.save(run)
        run.pump(quiet)
        f.book.update(f.book.rows()[0]['req'],state='查询异常')
        f.api.call.side_effect=lambda op,**kw:dict(id="900",status="FAILED")
        with self.assertRaises(ValueError):self.resume(data)
        f.upload.assert_called_once()
    def test_receipt_resolved_downloaded_and_replaced(self):
        f=self.f;run=f.queue(f.bind())
        run.pump(quiet)
        f.book.update(f.book.rows()[0]['req'],state='查询异常')
        restored=self.resume(self.save(run))
        restored.pump(quiet)
        self.assertEqual(restored.items[0].status,'已回套')
        f.upload.assert_called_once()
    def test_after_all_files_replaced_legacy_match_uses_exact_backup(self):
        import draft_paths,swap,project_index as pi
        f=self.f
        old=f.r/'原目录'
        rows=[];changes=[]
        for i in (1,2):
            name=str(i)*32+'.mp4'
            path=f.local/name
            path.write_bytes(bytes([i+100]))
            original='old'+str(i)
            rows.append(dict(ep=1,archive=original,local_copies=[dict(project=str(old),file=name)]))
            changes.append(dict(name=name,old=original,new=media.digest(path)))
        meta=dict(folder=str(f.local),state='已替换',files=changes)
        with patch.object(pi,'numbered_lines',return_value={1}),patch.object(swap,'history',return_value=[(None,meta)]):
            self.assertEqual(draft_paths._legacy(dict(rows=rows),old,[f.d]),f.d)
            meta['state']='已还原'
            self.assertIsNone(draft_paths._legacy(dict(rows=rows),old,[f.d]))
            meta['state']='已替换';path.write_bytes(b'newer')
            self.assertIsNone(draft_paths._legacy(dict(rows=rows),old,[f.d]))
    def test_owner_budget_and_material_protected(self):
        f=self.f;data=self.save(f.queue(f.bind()))
        for change in (dict(owner='another'),dict(remaining=0),dict(restart=False),dict(stopped=True)):
            with self.assertRaises(ValueError):self.resume(dict(data,**change))
        f.target.write_bytes(b'changed')
        with self.assertRaises(ValueError):self.resume(data)
        f.upload.assert_not_called()
    def test_custom_output_recovery_and_history(self):
        f=self.f;folder=f.r/'自选';folder.mkdir();f.twin()
        [x]=path_review.plan_paths([f.bind()],{0:((f.second,),folder)},quiet)
        run=f.queue(x);run.pump(quiet)
        run=self.resume(self.save(run));run.pump(quiet)
        self.assertEqual(run.items[0].status,'已回套',run.items[0].detail)
        recorded=index.records(f.r/'db')
        state,result=index.find(recorded,f.src,f.obj)
        self.assertEqual(state,'已保存');self.assertEqual(result.parent,folder)
        self.assertFalse(index.replaced(f.obj,result))
        self.assertEqual(media.digest(f.target),media.digest(f.old))
        self.assertEqual(media.digest(f.second),media.digest(result))
        self.assertEqual(media.scan(f.src.parent,f.out,recorded={f.src:result})[0].status,media.READY)
        self.assertIsNone(index.find(recorded,f.src,dict(f.obj,archive='other'))[1])
        f.src.write_bytes(b'new')
        self.assertIsNone(index.find(recorded,f.src,f.obj)[1])
    def test_live_finished_episode_with_empty_old_directory(self):
        f=self.f;x=f.bind();run=f.finish(x)
        row=NS(name=f.src.name,ep=181,a=f.src,b=None,obj=dict(f.obj),state=bench.MISSING,valid=lambda:True)
        m=NS(folder=f.root,queue=NS(run=run,project=f.root),label_state=lambda r:r.state)
        self.assertEqual(bench.progress(m,181,[row])[0],'已完成回套')
        self.assertTrue(index.merge(row,x));self.assertFalse(atelier.pending_row(row))
        self.assertEqual(row.b,x.hd)
    def test_known_unsaved_receipt_not_requoted(self):
        f=self.f;x=f.bind();run=f.queue(x);run.pump(quiet)
        status,path=index.find(index.records(f.r/'db'),f.src,f.obj)
        self.assertIsNone(path)
        self.assertFalse(atelier.pending_row(NS(state=bench.MISSING,obj=dict(_remote=status))))
    def test_open_restores_once_using_original_owner(self):
        f=self.f;run=f.queue(f.bind())
        data=self.save(run)
        m=MagicMock(busy=None,queue=None,preparing=None,render_wait=None)
        m.job.side_effect=lambda title,op,done:done(op())
        self.hook(task_hub.ui,'Gate',return_value=NS(api=f.api,exec=lambda:1))
        self.hook(task_hub,'Jobs',return_value=f.book)
        launch=self.hook(ui,'launch')
        with patch.dict(os.environ,{'JY_UI_TEST':''}),patch.object(c,'ROOT',f.r/'db'):
            task_hub.startup(m)
        launch.assert_called_once()
        self.assertEqual(launch.call_args.kwargs['restored'],data)
        f.upload.assert_not_called()
    def manager(self):
        self.w=w=QWidget()
        w.folder=self.f.root;w.busy=w.preparing=w.render_wait=None
        w.activitybar=QFrame(w);w.activity=QLabel(w);w.actionbtn=QPushButton(w);w.tasks=QPushButton(w)
        self.hook(ui.QSystemTrayIcon,'isSystemTrayAvailable',return_value=False)
        self.hook(ui.QTimer,'singleShot')
        return ui.Manager(w,self.f.queue(self.f.bind()),self.path)
    def test_quit_drains_worker_first(self):
        m=self.manager()
        m.job=MagicMock(error=None)
        m.save_exit()
        self.assertFalse(journal.read(self.path)['restart'])
        self.assertTrue(m.run.paused);self.assertFalse(m.done)
        m.finished()
        self.assertTrue(m.done)
        self.assertTrue(journal.read(self.path)['restart'])
        self.f.upload.assert_not_called()
    def test_write_error_keeps_window(self):
        m=self.manager();self.hook(ui,'warn');self.hook(m,'restore')
        with patch.object(journal,'checkpoint',side_effect=OSError('disk')):
            m.save_exit()
        self.assertTrue(m.run.paused);self.assertFalse(m.done)
        self.assertFalse(m.exiting)
        self.assertFalse(journal.read(self.path)['restart'])
        self.f.upload.assert_not_called()
