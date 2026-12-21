import os,time,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch,MagicMock
import workflows as flow
from workflows import Item,Run,plan
import draft_render as dr
from preview_ui import Approval
import dreama_c as c
import delivery
from verify_media import digest,stamp

class QueueFake:
    def __init__(self):
        self.history=[];self.sent=[]
        self.api=MagicMock()
    def rows(self):return list(self.history)
    def check_batch(self,clips,p,report):return [(a,digest(a.src)) for a in clips]
    def submit(self,batch,p,report,precharge=None):
        if precharge:precharge()
        for clip,sha in batch:
            self.sent.append(sha)
            self.history.append(dict(sha=sha,state='排队中',task='mock',src=str(clip.src),dest=str(clip.dest),req=sha,saved='',note=''))
    def refresh_one(self,r,report):
        Path(r['dest']).write_bytes(b'ok')
        r.update(state='已保存',saved=r['dest'])
        for item in self.history:
            if item['sha']==r['sha']:item.update(r)

class TestFlow(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup);self.base=Path(tmp.name).resolve()
        self.draft=self.base/'draft'
        self.local=self.draft/'Resources'/'local';self.local.mkdir(parents=True)
        self.out=self.base/'hd';self.out.mkdir()
        (self.draft/'draft_content.json').write_text('{}')
        self.q=QueueFake()
        self.no_upload=patch.object(c,'upload',side_effect=AssertionError("no upload")).start()
        self.addCleanup(patch.stopall)
    def sample(self,i,kind='原素材',content=None):
        p=self.base/f'test-{i}.mp4';p.write_bytes(content or str(i).encode())
        s=p.stat();clip=c.Clip(p,self.out/p.name,kind,s.st_size,s.st_mtime_ns,480,854,24,10)
        return Item(1,p.name,clip=clip,sha=digest(p),status="待超分")
    def test_no_upload_no_confirmation(self):
        x=self.sample(1,"粗剪成片");self.assertEqual(plan([x],self.q,'low',print),0)
        self.assertEqual(x.status,'需核对')
    def approved(self):
        x=self.sample(1,'粗剪成片');p=x.clip.src
        x.approval=Approval(p,stamp(p),digest(p),self.draft,dr.revision(self.draft));return x
    def test_draft_change_after_preview(self):
        x=self.approved()
        self.assertEqual(plan([x],self.q,'low',print),10)
        run=Run([x],self.q,'low',10)
        (self.draft/'draft_content.json').write_text('{"tracks":[]}')
        run.cycle(print);self.assertFalse(self.q.sent)
    def test_revision_includes_replaced_media(self):
        x=self.approved()
        (self.local/'m.wav').write_bytes(b'changed')
        with self.assertRaises(ValueError):x.approval.check()
    def test_replaced_preview(self):
        x=self.approved();x.clip.src.write_bytes(b'different')
        with self.assertRaises(ValueError):x.approval.check()
    def test_correct_approval(self):
        x=self.approved()
        run=Run([x],self.q,'high',20,True)
        run.cycle(print);run.cycle(print)
        self.assertEqual(x.status,'已保存');self.assertFalse(x.auto)
    def test_budget(self):
        with self.assertRaises(ValueError):Run([self.sample(1)],self.q,'high',19)
    def test_queue_sizes(self):
        items=[self.sample(i) for i in range(12)];run=Run(items,self.q,'low',120)
        for count in [12,12]:
            run.cycle(print);self.assertEqual(len(self.q.sent),count)
        self.assertEqual(len(set(self.q.sent)),12)
        self.assertFalse(run.pending())
    def test_incomplete_receipt_not_resubmitted(self):
        x=self.sample(1);run=Run([x],self.q,'low',10)
        orig=self.q.submit
        def partial(*a,**kw):
            orig(*a,**kw);raise OSError("network")
        self.q.submit=partial
        run.cycle(print);self.assertEqual(x.status,'跟踪原任务')
        run.cycle(print);self.assertEqual(len(self.q.sent),1)
    def test_recovery_download(self):
        x=self.sample(1);self.q.submit([(x.clip,x.sha)],'low',print)
        self.q.history[0].update(state='已保存',saved=str(x.clip.dest))
        self.assertEqual(plan([x],self.q,'low',print),0)
        run=Run([x],self.q,'low',0)
        run.cycle(print);run.cycle(print);self.assertFalse(run.pending())
        self.assertEqual(len(self.q.sent),1)
    def test_no_new_submission_if_hold(self):
        x=self.sample(1);run=Run([x],self.q,'low',10);run.paused=True
        run.cycle(print);self.assertFalse(self.q.sent)
    def test_duplicates(self):
        a,b=self.sample(1),self.sample(2,content=b'1')
        self.assertEqual(plan([a,b],self.q,'low',print),10)
        run=Run([a,b],self.q,'low',10)
        with patch.object(flow.film,'compare',return_value='matched'):
            run.cycle(print);run.cycle(print)
        self.assertEqual(len(self.q.sent),1)
        self.assertEqual(digest(a.hd),digest(b.hd))
    def test_moved_source(self):
        x,y=self.sample(1),self.sample(2)
        run=Run([x,y],self.q,'high',40)
        x.clip.src.write_bytes(b'other')
        run.cycle(print);self.assertEqual(self.q.sent,[y.sha])
    def test_target_change(self):
        x=self.sample(1);x.target=self.local/'target.mp4';x.target.write_bytes(b'changed')
        x.folder=self.draft;x.project=self.base;x.auto=True;x.hd=x.clip.src;x.hdsha=x.sha
        with self.assertRaises(ValueError):flow.conform(x)
    def test_manifest(self):
        src=self.sample(1).clip.src
        root=self.base/'delivery';root.mkdir()
        dest=Path('第39集-测试/补/39-1-1-1219-v1.mp4')
        items=[(src,dest,digest(src))]
        self.assertEqual(delivery.send(items,root)[0][1],"已核对")
        self.assertEqual(delivery.send(items,root)[0][1],"已相同")
        (root/dest).write_bytes(b'new')
        self.assertIn('未覆盖',delivery.send(items,root)[0][1])
        self.assertEqual((root/dest).read_bytes(),b'new')
    def test_path_escape(self):
        src=self.sample(1).clip.src
        out=delivery.send([(src,Path('../attack.mp4'),digest(src))],self.out)
        self.assertIn('无效',out[0][1]);self.assertFalse((self.base/'attack.mp4').exists())
    def test_tracks(self):
        (self.draft/'draft_content.json').write_text(json.dumps({'tracks':[{'type':'video','segments':[{'material_id':'a'}]}],'materials':{'videos':[{'id':'a','path':'C:/a.mp4'},{'id':'b','path':'C:/unused.mp4'}]}}))
        self.assertEqual(flow.timeline_sources(self.draft,39),{'a.mp4'})
    def test_queue_automated_conform(self):
        x=self.sample(1);x.target=self.local/'target.mp4';x.target.write_bytes(x.clip.src.read_bytes())
        x.folder=self.draft;x.project=self.base
        run=Run([x],self.q,'low',10,True)
        run.cycle(print)
        with patch.object(flow,'conform',return_value='已回套') as check:run.cycle(print);check.assert_called_once()
        self.assertEqual(x.status,'已回套')
    def test_wrong_desktop(self):
        self.assertEqual(dr.worker('Default','',self.draft,self.out),9)
    def test_changed_after_upload_before_charge(self):
        x=self.approved()
        run=Run([x],self.q,'low',10)
        orig=self.q.submit
        def changed(*args,**kwargs):
            (self.draft/'draft_content.json').write_text('{"version":2}')
            orig(*args,**kwargs)
        self.q.submit=changed
        run.cycle(print);self.assertFalse(self.q.sent);self.assertEqual(x.status,'需核对')
    def test_malformed_cache(self):
        ver=dr.revision(self.draft);f=self.base/ver;f.mkdir()
        (f/'preview.json').write_text(json.dumps({'file':'../abc.mp4','version':ver}))
        self.assertEqual(dr.cached(self.draft,self.base),(None,ver))
