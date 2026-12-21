"""Offline AI Lab choices, matching and billing. No real account or uploads."""
import os,time,unittest,tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch,MagicMock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
import dreama_c as c,enhance_ui as ui,enhance_jobs as jobs,workflows as flow
from verify_media import key,digest

def quiet(*args):pass

class OptionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.api=c.Service(c.Ticket("test-only-not-credentials",time.time(),{"userId":55,"teamId":8}))
        self.jobs=jobs.Jobs(self.api,self.root)
        self.src=self.root/"第180集-A.mp4";self.src.write_bytes(b"video")
        self.raw=c.Clip(self.src,self.root/"HD"/"temp.mp4","原素材",5,self.src.stat().st_mtime_ns,480,854,24,30.04)
        self.req=self.stub(c,"request",return_value={"id":"101"})
        self.upload=self.stub(c,"upload",return_value="offline")
    def stub(self,obj,attr,**kw):
        p=patch.object(obj,attr,**kw)
        self.addCleanup(p.stop)
        return p.start()
    def send(self,code):
        v=self.raw.for_mode(code)
        batch=self.jobs.check_batch([v],code,quiet)
        self.jobs.submit(batch,code,quiet)
        row=self.jobs.rows()[0]
        self.assertEqual(row['priority'],code)
        self.assertEqual(row['cost'],60 if code=='high' else 30)
        self.assertEqual(row['dest'],str(v.dest))
        self.assertEqual(key(v.dest,True),key(v.src))
        self.assertEqual(self.upload.call_count,1)
        self.assertEqual([a.args[1] for a in self.req.call_args_list[:2]],[c.TASKS+'/running-count?type='+c.mode(code).task_type]*2)
        self.assertEqual(self.req.call_args.args[1],c.TASKS)
        return self.req.call_args.args[2]
    def test_1k(self):
        data=self.send("a1k")
        self.assertEqual(data['type'],'video-enhancement-aliyun')
        self.assertNotIn('priority',data)
        self.assertNotIn('videoEnhancementParams',data)
    def test_2k(self):
        data=self.send("a2k")
        self.assertEqual(data['type'],'video-enhancement-aliyun')
        self.assertNotIn('priority',data)
        self.assertEqual(data['videoEnhancementParams'],dict(resolution='2k'))
    def test_c_high(self):
        data=self.send("high")
        self.assertEqual(data['type'],c.TYPE)
        self.assertEqual(data['priority'],'high')
        self.assertNotIn('videoEnhancementParams',data)
    def test_c_low(self):
        data=self.send("low")
        self.assertEqual(data['type'],c.TYPE)
        self.assertEqual(data['priority'],'low')
        self.assertNotIn('videoEnhancementParams',data)
    def test_mode_picker(self):
        app=QApplication.instance() or QApplication([])
        w=ui.Options();self.addCleanup(w.deleteLater)
        self.assertEqual(w.code(),"low")
        w.variant.setCurrentIndex(1)
        self.assertEqual(w.code(),"high")
        w.package.setCurrentIndex(1)
        self.assertEqual(w.code(),"a1k")
        self.assertIn("200 MB",w.limit.text())
        w.variant.setCurrentIndex(1)
        self.assertEqual(w.code(),"a2k")
        w.package.setCurrentIndex(0)
        self.assertEqual(w.code(),"high")
        self.assertIn('2 积分',w.price.text())
        w.package.setCurrentIndex(1)
        self.assertEqual(w.code(),"a2k")
    def test_unknown_mode_rejected(self):
        with self.assertRaises(c.Issue):self.api.call("submit",preset="other",payload={})
        with self.assertRaises(c.Issue):self.api.call("submit",payload={})
        self.req.assert_not_called()
    def test_channel_boundaries(self):
        v=replace(self.raw,duration=120,rate=60,size=200*1024**2)
        self.assertEqual(v.for_mode('a1k').cost('a1k'),120)
        with self.assertRaises(c.Issue):v.for_mode('low')
        with self.assertRaises(c.Issue):replace(v,duration=120.01).for_mode('a2k')
        with self.assertRaises(c.Issue):replace(v,size=v.size+1).for_mode('a1k')
        v=replace(v,duration=300,rate=30,size=600*1024**2)
        self.assertEqual(v.for_mode('high').cost('high'),600)
        with self.assertRaises(c.Issue):replace(v,duration=300.1).for_mode('low')
    def test_older_c_task_does_not_count_as_a(self):
        self.send('low')
        clip=self.raw.for_mode('a1k')
        item=flow.Item(180,clip.src.name,status='待超分',clip=clip,sha=digest(clip.src))
        self.assertEqual(flow.plan([item],self.jobs,'a1k',quiet),0)
        self.assertFalse(item.eligible())
        self.assertIn('闲时生成',item.detail)
    def test_wrong_job_receipt(self):
        self.send('a2k')
        self.req.return_value={'type':c.TYPE_A,'id':'101','payload':{'videoEnhancementParams':{'resolution':'1k'}},'resultUrl':'offline','status':'COMPLETED'}
        with patch.object(jobs,'fetch') as fetch:
            with self.assertRaises(c.Issue):self.jobs.refresh_one(self.jobs.rows()[0],quiet)
            fetch.assert_not_called()
    def test_a_queue_busy(self):
        self.req.return_value={'counts':{c.TYPE_A:201}}
        with self.assertRaises(c.Issue):self.jobs.check_batch([self.raw.for_mode("a1k")],"a1k",quiet)
        self.upload.assert_not_called()
    def test_a_reconnect_from_history(self):
        self.send('a2k')
        row=self.jobs.rows()[0]
        self.jobs.update(row['req'],task="",state="待确认")
        self.req.return_value={'items':[dict(id="101",name=row['name'],type=c.TYPE_A,status="COMPLETED",
                    result=dict(aliyunTranscodeUrl='offline'),payload={'videoEnhancementParams':{'resolution':'2k'}})]}
        book=jobs.Jobs(self.api,self.root)
        with patch.object(jobs,'fetch',side_effect=lambda u,p,r:p.write_bytes(b'output')),patch('film.compare',return_value='ok'):
            self.assertEqual(book.refresh(quiet,True),1)
        self.assertIn('type=video-enhancement-aliyun',self.req.call_args.args[1])
        self.assertEqual(book.rows()[0]['state'],'已保存')
        self.assertEqual(self.upload.call_count,1)
    def test_mismatch_before_upload(self):
        with self.assertRaises(c.Issue):self.jobs.check_batch([self.raw.for_mode("a1k")],"a2k",quiet)
        self.upload.assert_not_called();self.req.assert_not_called()
    def test_web_bridge_args(self):
        self.api.web=MagicMock()
        self.api.web.call.return_value={'id':'101'}
        clip=self.raw.for_mode("a2k")
        self.jobs.submit([(clip,digest(clip.src))],'a2k',quiet)
        data=self.api.web.call.call_args.kwargs
        self.assertEqual(data['preset'],'a2k')
        self.assertEqual(data['payload']['videoEnhancementParams'],{'resolution':'2k'})
        self.assertNotIn('priority',data['payload'])
        self.req.assert_not_called()
    def test_a_only_access(self):
        self.req.side_effect=[c.Issue("C unavailable"),{'counts':{c.TYPE_A:0}},[]]
        self.api.connect()
        self.assertIn('type=video-enhancement-aliyun',self.req.call_args.args[1])
