"""No real network requests, credentials or charges."""
import os, unittest, tempfile, time, json, shutil
from pathlib import Path
from unittest.mock import patch, Mock
import dreama_c as c,enhance_jobs as j
from dataclasses import replace

def quiet(msg): pass

class TestC(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.ticket=c.Ticket("example-only-12345678",time.time(),{"userId":111,"orgId":7,"teamId":8})
        self.api=c.Service(self.ticket)
        self.src=self.home/"夜归-1.mp4"
        self.src.write_bytes(b"movie")
        dest=self.home/"HD"/"夜归-1_视频增强C.mp4"
        self.clip=c.Clip(self.src,dest,"原素材",5,self.src.stat().st_mtime_ns,480,854,24,38.04)
        self.jobs=j.Jobs(self.api,self.home)
        self.url="https://"+c.CDN+"/bucket/video/"+"a"*32+".mp4"
        req=patch("dreama_c.request",return_value={})
        self.request=req.start()
        self.addCleanup(req.stop)
    def test_encrypted_week(self):
        self.ticket.save(self.home)
        self.assertNotIn(self.ticket.token.encode(),(self.home/"access.dpapi").read_bytes())
        with patch("time.time",return_value=self.ticket.issued+c.WEEK-1):
            self.assertEqual(c.Ticket.load(self.home),self.ticket)
            with patch("dreama_c.cli",return_value={}),patch.object(c.Ticket,"save") as save:
                self.request.return_value=self.ticket.ids
                result,_=c.verify(self.ticket.token,self.ticket)
                self.assertEqual(result.until,self.ticket.until)
                save.assert_not_called()
        with patch("time.time",return_value=self.ticket.issued+c.WEEK):
            self.assertIsNone(c.Ticket.load(self.home))
            with self.assertRaises(c.Verify):self.api.call("oss")
            with self.assertRaises(c.Verify):self.jobs.check_batch([self.clip],"low",quiet)
            with self.assertRaises(c.Verify):self.jobs.refresh(quiet,True)
        with patch("time.time",return_value=self.ticket.issued-1):
            self.assertIsNone(c.Ticket.load(self.home))
    def test_invalid_account(self):
        self.request.return_value={"userId":9}
        with patch("dreama_c.cli",return_value={"userId":111}),patch.object(c.Ticket,"save") as save:
            with self.assertRaises(c.Verify):c.verify(self.ticket.token)
            save.assert_not_called()
    def test_envelopes(self):
        self.assertEqual(c.unpack({"code":"0","result":{"item":{"userId":12}}})["userId"],12)
        self.assertEqual(c.task_info(c.unpack({"code":200,"result":{"id":"09","result":{"MediaUrl":"mp4"}}}))["url"],"mp4")
        self.assertEqual(c.task_info(c.unpack({"data":{"taskId":"12"}}))["id"],"12")
    def test_queue_and_estimates(self):
        self.assertEqual(self.clip.cost("low"),38)
        self.assertEqual(self.clip.cost("high"),76)
        self.request.return_value={c.TYPE+"-priority":1499}
        with self.assertRaises(c.Issue):self.api.capacity("high",2)
        self.api.capacity("low",6)
        self.api.capacity("low",5)
    def test_duplicate_batch(self):
        with self.assertRaises(c.Issue):self.jobs.check_batch([self.clip,self.clip],"low",quiet)
        self.clip.dest.parent.mkdir()
        self.clip.dest.write_bytes(b"old")
        with self.assertRaises(c.Issue):self.jobs.check_batch([self.clip],"low",quiet)
        self.assertEqual(self.clip.dest.read_bytes(),b"old")
        self.assertFalse(self.request.called)
    def test_changed_midway(self):
        batch=self.jobs.check_batch([self.clip],"low",quiet)
        self.src.write_bytes(b"different")
        with patch("dreama_c.upload") as up:
            with self.assertRaises(c.Issue):self.jobs.submit(batch,"low",quiet)
            up.assert_not_called()
    def sent(self):
        self.request.return_value={"id":"123"}
        batch=self.jobs.check_batch([self.clip],"low",quiet)
        with patch("dreama_c.upload",return_value=self.url):
            self.jobs.submit(batch,"low",quiet)
    def test_only_c_once(self):
        self.sent()
        token,path,body=self.request.call_args.args
        self.assertEqual(path,"/nestjs/tasks")
        self.assertTrue(body["enablePointDeduction"])
        self.assertEqual(body["type"],"video-enhancement-c")
        self.assertEqual(body["userId"],"111")
        self.assertEqual(body["priority"],"low")
        self.assertEqual(body["groupId"],7)
        self.assertNotIn("storyBoardId",body)
        self.assertEqual(body["clientRequestId"],self.jobs.rows()[0]["req"])
        self.assertNotIn(self.ticket.token.encode(),self.jobs.db.read_bytes())
        self.assertNotIn(self.url.encode(),self.jobs.db.read_bytes())
        other=j.Jobs(self.api,self.home)
        with self.assertRaises(c.Issue):other.check_batch([self.clip],"high",quiet)
        with self.assertRaises(c.Issue):other.reserve(self.clip,c.digest(self.src),"low")
        self.assertEqual(len(other.rows()),1)
    def test_lost_response(self):
        batch=self.jobs.check_batch([self.clip],"low",quiet)
        self.request.side_effect=[{},TimeoutError()]
        with patch("dreama_c.upload",return_value=self.url):
            with self.assertRaises(c.Issue):self.jobs.submit(batch,"low",quiet)
        stored=self.jobs.rows()[0]
        self.assertEqual(stored["state"],"待确认")
        self.request.side_effect=None
        self.request.return_value={"items":[{"id":"XYZ","name":stored["name"],"status":"RUNNING"}]}
        other=j.Jobs(self.api,self.home)
        other.refresh(quiet,True)
        self.assertEqual(other.rows()[0]["task"],"XYZ")
        self.assertEqual(other.rows()[0]["state"],"增强中")
        self.assertEqual(sum(1 for x in self.request.call_args_list if x.args[1]==c.TASKS),1)
    def test_download(self):
        self.sent()
        self.request.return_value={"id":"123","status":"COMPLETED","result":{"MediaUrl":self.url}}
        with patch("enhance_jobs.fetch",side_effect=lambda u,p,r:p.write_bytes(b"result")),patch("film.compare",return_value="checked"):
            self.assertEqual(self.jobs.refresh(quiet,True),1)
            self.assertEqual(self.jobs.refresh(quiet,True),0)
        self.assertEqual(self.clip.dest.read_bytes(),b"result")
        self.assertEqual(self.src.read_bytes(),b"movie")
        self.assertEqual(self.jobs.rows()[0]["state"],"已保存")
    def test_bad_sound(self):
        self.sent()
        self.request.return_value={"id":"123","status":"COMPLETED","outputUrl":self.url}
        with patch("enhance_jobs.fetch",side_effect=lambda u,p,r:p.write_bytes(b"result")),patch("film.compare",side_effect=ValueError("音轨不一致")):
            self.jobs.refresh(quiet)
        self.assertEqual(self.jobs.rows()[0]["state"],"需核对")
        self.assertFalse(self.clip.dest.exists())
        self.assertTrue((self.clip.dest.parent/"待核对"/self.clip.dest.name).exists())
    def test_wrong_id_or_host(self):
        self.sent()
        self.request.return_value={"id":"xyz","status":"COMPLETED","resultUrl":self.url}
        with patch("enhance_jobs.fetch") as f:
            self.jobs.refresh(quiet)
            f.assert_not_called()
        with self.assertRaises(c.Issue):j.fetch("https://127.0.0.1/movie",self.clip.dest,quiet)
    def test_stream_upload(self):
        self.request.return_value={"bucketName":"example","token":"oss-token"}
        with patch("http.client.HTTPSConnection") as C,patch("uuid.uuid4") as uid:
            uid.return_value.hex="a"*32
            conn=C.return_value
            r=conn.getresponse.return_value
            r.status=200
            r.read.return_value=json.dumps({"key":"example/video/"+"a"*32+".mp4"}).encode()
            dst=c.upload(self.api,self.clip,c.digest(self.src),quiet)
            self.assertIn("/example/video/",dst)
            self.assertNotIn(self.ticket.token,str(C.mock_calls))
            self.assertEqual(C.call_args.args[0],"up-z2.qiniup.com")
            self.assertIn("oss-token",str(conn.endheaders.call_args))
            self.assertEqual(self.request.call_args.args[-1],{"category":"videoAssets"})

if __name__=="__main__":unittest.main()
