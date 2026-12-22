import os,unittest,tempfile,time,threading
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
import actual_refs as refs,timeline_catalog as tc,project_index as pi
import scan_fast as fast,workflows as flow,verify_media as vm
import test_workbench as existing

class Incremental(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name).resolve()
        self.line='line1';self.ep=tc.handle(self.d,self.line)
        self.tab=self.d/'Timelines'/self.line;self.tab.mkdir(parents=True)
        (self.tab/'common_attachment').mkdir()
        self.ids=self.tab/'common_attachment'/'attachment_id_mapping.json'
        pi.save_meta(self.ids,{'id_mapping':{'mapping':[{'uuid':'one'}]}})
        pi.save_meta(self.tab.parent/'project.json',{'timelines':[{'id':self.line,'name':'1'},{'id':'line2','name':'2'}]})
        (self.tab/'draft_content.json').write_bytes(b'opaque')
        self.a=self.d/'a.mp4';self.a.write_bytes(b'initial')
        self.data={'one':{'materialName':'a.mp4','materialId':'a'},'two':{'materialName':'b.mp4','materialId':'b'}}
        self.lookup=self.d/'key_value.json'
        pi.save_meta(self.lookup,self.data)
        self.obj=dict(ep=self.ep,name=self.a.name,archive=vm.digest(self.a),found=str(self.a),
                      _evidence='unavailable',_line=self.line,_source=str(self.d))
        self.enterContext(patch.object(refs,'ROOT',self.d/'receipts'))
        self.ver=refs.version(self.d,self.line)
        refs.store(self.d,self.obj,self.ver,self.a,{self.a},native=True)
        refs.save_scope(self.d,self.ep,self.ver,{self.a})
    def test_only_unrelated_edit(self):
        self.data['two']['materialId']='other'
        pi.save_meta(self.lookup,self.data)
        self.assertNotEqual(refs.version(self.d,self.line),self.ver)
        self.assertEqual(refs.lookup(self.d,self.obj)[1],self.a)
        self.assertEqual(refs.needs_probe(self.d,self.ep,[NS(obj=self.obj)]),[])
        self.data['one']['materialId']='relinked'
        pi.save_meta(self.lookup,self.data)
        self.assertIsNone(refs.lookup(self.d,self.obj))
        self.assertIsNone(refs.proven_scope(self.d,self.ep,[self.obj]))
    def test_mapping_changed_without_draft_change(self):
        pi.save_meta(self.ids,{'id_mapping':{'mapping':[{'uuid':'two'}]}})
        self.assertIsNone(refs.lookup(self.d,self.obj))
    def test_projection_cannot_authorize_a_move(self):
        self.a.write_bytes(b'replaced')
        self.assertIsNone(refs.lookup(self.d,self.obj))
    def test_doc_change_always_invalidates(self):
        (self.tab/'draft_content.json').write_bytes(b'edited')
        self.assertIsNone(refs.lookup(self.d,self.obj))
    def test_no_scope_when_evidence_is_incomplete(self):
        self.lookup.write_text('{}')
        self.assertIsNone(refs.lookup(self.d,self.obj))
        self.assertEqual(refs.dependency(self.d,self.line),'')
    def test_old_receipt_is_strict(self):
        dst=refs.record_path(self.d,self.obj)
        data=pi.plain_json(dst);data.pop('tab');data.pop('map_stamp');pi.save_meta(dst,data)
        self.assertTrue(refs.lookup(self.d,self.obj))
        self.data['two']['materialId']='other';pi.save_meta(self.lookup,self.data)
        self.assertIsNone(refs.lookup(self.d,self.obj))
    def test_warm_scan_fresh_write(self):
        read=Mock(wraps=vm.digest)
        with fast.snapshot():value=fast.fingerprint(self.a,read)
        with fast.snapshot():self.assertEqual(fast.fingerprint(self.a,read),value)
        self.assertEqual(read.call_count,1)
        self.assertEqual(fast.fingerprint(self.a,read),value)
        self.assertEqual(read.call_count,2)
        self.a.write_bytes(b'new')
        with fast.snapshot():self.assertNotEqual(fast.fingerprint(self.a,read),value)
        self.assertEqual(read.call_count,3)
    def test_parallel_keeps_order(self):
        ids=set();barrier=threading.Barrier(2,timeout=5)
        def work(v):
            ids.add(threading.get_ident());barrier.wait();return v
        self.assertEqual(fast.ordered_map(work,[5,3],2),[5,3])
        self.assertEqual(len(ids),2)

class Stream(unittest.TestCase):
    def setUp(self):
        self.fixture=f=existing.TestFlow();self.addCleanup(f.doCleanups);f.setUp()
        self.items=[f.sample(i) for i in range(3)]
        self.run=flow.Run(self.items,f.q,'low',30)
        self.run.cycle(lambda _:None)
        for x in self.items:x.auto=True
    def test_one_result_one_commit(self):
        events=[]
        with patch.object(flow,'conform',side_effect=lambda x:events.append(x.name) or '已回套'):
            for n in (1,2,3):
                self.run.pump(lambda _:None)
                self.assertEqual(len(events),n)
                self.assertEqual(self.run.quick_poll,n<3)
        self.assertFalse(self.run.pending())
        self.assertEqual(len(self.fixture.q.sent),3)
    def test_cloud_progress_while_probe_holds_writes(self):
        self.run.hold_writes=True
        with patch.object(flow,'conform',return_value='已回套') as write:
            self.run.pump(lambda _:None)
            self.assertEqual(self.items[0].status,'待回套')
            write.assert_not_called()
            self.run.hold_writes=False
            self.run.pump(lambda _:None)
            self.assertEqual(write.call_count,2)
    def test_one_bad_file_does_not_block_next(self):
        with patch.object(flow,'conform',side_effect=[ValueError('changed'),'已回套','已回套']):
            for _ in range(3):self.run.pump(lambda _:None)
        self.assertEqual([i.status for i in self.items],['需核对','已回套','已回套'])
        self.assertEqual(self.run.reserved,30)
    def test_not_ready_does_not_starve_others(self):
        self.items[-1].auto=False
        get=self.fixture.q.refresh_one
        self.fixture.q.refresh_one=lambda row,r:None if row['sha']==self.items[0].sha else get(row,r)
        with patch.object(flow,'conform',return_value='已回套'):
            for _ in range(2):self.run.pump(lambda _:None)
        self.assertEqual([i.status for i in self.items],['增强中','已回套','已保存'])
        self.assertFalse(self.run.quick_poll)

class MixedBatch(unittest.TestCase):
    def test_separate_bills_and_no_writes_during_verification(self):
        from PySide6.QtWidgets import QApplication,QWidget,QCheckBox
        import queue_ui as ui,panels,draft_render
        app=QApplication.instance() or QApplication([])
        m=QWidget();m.folder=Path('demo');m.busy=None;m.preparing=None;m.render_wait=None
        m.queue=q=NS(done=False,stop_requested=False,exiting=False,progress=Mock(),tick=Mock(),
                     run=NS(hold_writes=False),pending_review=None)
        todo=[];scopes=[];bills=[]
        def job(title,work,then):
            self.assertFalse(m.busy)
            m.busy=panels.Busy(m,title)
            todo.append((work,then))
        m.job=job
        def drive():
            work,then=todo.pop(0)
            outcome=work();dialog=m.busy;m.busy=None
            dialog.done(0);then(outcome)
        def dialog(d):
            box=d.findChild(QCheckBox)
            self.assertTrue(box)
            box.setChecked(True)
            self.assertEqual(d.ok.text(),'核对第一批')
            return 1
        def probe(folder,e,rows,*a,**k):
            self.assertTrue(q.run.hold_writes)
            self.assertEqual(e,2)
            return 1
        def ready(pending,start):
            self.assertEqual(pending,{2});start(q)
        def inventory(failures,selection):
            scopes.append(selection);return ['2']
        rows=[NS(ep=e,obj={'found':'clip'},b=None) for e in (1,2)]
        self.enterContext(patch.object(ui.Dialog,'exec',dialog))
        self.enterContext(patch.object(flow,'source_folder',return_value=m.folder))
        self.enterContext(patch.object(refs,'needs_probe',side_effect=lambda f,e,g:g if e==2 else []))
        self.enterContext(patch.object(refs,'probe',side_effect=probe))
        self.enterContext(patch.object(draft_render,'jy_running',return_value=False))
        ui.checked_scan(m,rows,{},inventory,bills.append,early=ready)
        drive();self.assertTrue(q.run.hold_writes)
        drive();app.processEvents()
        self.assertFalse(q.run.hold_writes)
        self.assertEqual(bills,[])
        q.done=True;q.pending_review();drive()
        self.assertEqual(scopes,[{2}]);self.assertEqual(bills,[['2']])
        m.deleteLater()
