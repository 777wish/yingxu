"""Exercise the real CLI with isolated folders and a fake enhancement service."""
from pathlib import Path
import os,sys,tempfile,unittest,json,contextlib,shutil,time,io
from unittest.mock import patch,MagicMock
import agent_cli as app,agent_jobs as aj,agent_local as al,agent_protocol as protocol
import timeline_split as sp,project_index as pi,draft_paths as dp
import dreama_c as c,enhance_jobs as ej,resume_queue as rq,swap
from verify_media import digest
from test_auto_replace import video

class AgentTest(unittest.TestCase):
    def setUp(self):
        stack=contextlib.ExitStack();self.addCleanup(stack.close);self.stack=stack
        self.base=Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.db=self.base/'local'
        self.project=self.base/'测试项目'
        self.d=self.base/'剪映原工程'
        sp.new_json(self.d/'Timelines/project.json',dict(id='master-id',timelines=[]))
        sp.new_json(self.d/'draft_content.json',{})
        self.src=self.base/'原始 资料.mp4'
        video(self.src)
        self.target=pi.group(self.project,1)/'1-A.mp4'
        self.row=dict(name=self.target.name,ep=1,archive=digest(self.src),source_projects=[str(self.d)],found=str(self.src))
        self.project.mkdir()
        pi.save_meta(self.project/pi.HERE,dp.remember(dict(version=1,projects=[str(self.d)],rows=[self.row])))
        stack.enter_context(patch.object(c,'ROOT',self.db))
        stack.enter_context(patch.object(rq,'location',return_value=self.db/'batch'))
        stack.enter_context(patch.object(al,'projects',return_value=[self.project]))
        stack.enter_context(patch.object(al.dr,'jy_running',return_value=False))
        stack.enter_context(patch.object(swap,'history',return_value=[]))
        self.api=MagicMock(); self.api.ids={'userId':'u','teamId':'t'}
        self.ticket=c.Ticket('fake',time.time(),self.api.ids)
        self.api.ticket=self.ticket
        stack.enter_context(patch.object(c.Ticket,'load',return_value=self.ticket))
        self.verify=stack.enter_context(patch.object(c,'verify',return_value=(self.ticket,{})))
        self.submit=stack.enter_context(patch.object(c,'upload',return_value='fake'))
        stack.enter_context(patch.object(c,'Service',return_value=self.api))
        self.book=ej.Jobs(self.api,self.db)
        stack.enter_context(patch.object(ej,'Jobs',return_value=self.book))
        self.api.call.return_value={'id':'42','status':'QUEUING'}
        self.enh=['enhance','--file',str(self.src),'--output',str(self.base/'输出')]
    def call(self,*args,ec=0):
        status,msg=app.invoke(list(map(str,args)))
        self.assertEqual(status,ec,str(msg)[:540])
        return msg['error' if status else 'data']
    def test_help(self):
        self.assertIn('split',self.call('help')['commands'])
        self.call('enhance','--file',self.src,'--project','one',ec=2)
        self.call('resume','--id','../oops',ec=2)
        self.call('split','--draft',self.d,ec=2)
        self.assertNotIn('abcdef',protocol.safe('jmcli_abcdef'))
    def test_read_only_repair_and_retry(self):
        self.d.rename(self.base/'renamed')
        args=['repair','--project',self.project]
        snapshot=digest(self.project/pi.HERE)
        self.assertEqual(len(self.call(*args)['actions']),2)
        self.assertFalse(self.target.exists())
        self.assertEqual(digest(self.project/pi.HERE),snapshot)
        repaired=self.call(*args,'--apply')
        self.assertEqual(digest(repaired['actions'][0]['backup']),snapshot)
        self.assertEqual(digest(self.target),digest(self.src))
        self.assertEqual(self.call(*args,'--apply')['actions'],[])
        self.assertEqual(pi.plain_json(self.project/pi.HERE)['projects'],[str(self.base/'renamed')])
    def test_doctor_on_renamed_project_never_writes(self):
        self.d.rename(self.base/'renamed')
        before=digest(self.project/pi.HERE)
        with patch('agent_live.request',return_value={}):
            d=self.call('doctor','--project',self.project)
        self.assertEqual(d['next_action'],'repair')
        self.assertEqual([a['kind'] for a in d['archive']['actions']],['reconnect','restore_archive'])
        self.assertEqual(digest(self.project/pi.HERE),before)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.project/'.映序修复记录').exists())
        self.call('doctor','--project',self.project,'--apply',ec=2)
    def test_missing_hash_and_no_overwrite(self):
        self.src.write_bytes(b'bad')
        self.call('repair','--project',self.project,'--apply',ec=3)
        self.assertFalse(self.target.exists())
        self.target.parent.mkdir();self.target.write_bytes(b'other')
        self.call('repair','--project',self.project,'--apply',ec=3)
        self.assertEqual(self.target.read_bytes(),b'other')
    def test_wrong_episode(self):
        self.call('inspect','--project',self.project,'--episodes','2',ec=2)
        with self.assertRaises(protocol.Problem):protocol.choose({'a':[2,3]},'2')
    def test_directories_and_dash_suffix(self):
        self.assertEqual(app.invoke(['split','--draft',str(self.d),'--suffix','-abc','--all'])[1]['error']['code'],'BAD_SCOPE')
        self.call('collect','--draft',self.d,'--output',self.d/'x',ec=3)
        self.assertFalse((self.d/'x').exists())
    def test_real_plain_split(self):
        lines=[dict(id=f'L{i}',name=f'{i}集') for i in (1,2)]
        pi.save_meta(self.d/'Timelines/project.json',dict(id='master-id',timelines=lines))
        for i,line in enumerate(lines):
            f=self.d/'Resources/local'/('v'+str(i)+'.mp4')
            f.parent.mkdir(parents=True,exist_ok=True);video(f,light=70+i)
            sp.new_json(self.d/'Timelines'/line['id']/'draft_content.json',dict(duration=500000,
                materials={'videos':[dict(id='x',material_name=f.name,path=str(f))]},
                tracks=[dict(type='video',segments=[dict(material_id='x',target_timerange=dict(start=0,duration=500000))])]))
        args=['split','--draft',self.d,'--episodes','1-2','--suffix','-agent']
        self.assertEqual(len(self.call(*args)['parts']),2)
        self.assertFalse((self.base/'1集-agent').exists())
        self.assertEqual(len(self.call(*args,'--apply')['saved']),2)
        self.assertTrue(all(len(sp.media_inputs(self.base/(t['name']+'-agent')))==1 for t in lines))
        self.assertEqual(len(sp.media_inputs(self.d)),2)
        self.call(*args,'--apply',ec=3)
    def test_no_paid_request_in_plan(self):
        for k in c.MODES:
            plan=self.call(*self.enh,'--mode',k)
            self.assertEqual(plan['points'],c.mode(k).rate)
            self.assertEqual(plan['eligible'],1)
        self.assertFalse(self.verify.called or self.submit.called)
        self.assertFalse((self.base/'输出').exists())
    def test_budget_and_plan_guard(self):
        bill=self.call(*self.enh)
        self.assertEqual(self.call(*self.enh,'--screened','--apply','--confirm',bill['plan_id'],'--budget','2',ec=3)['code'],'PLAN_CHANGED')
        self.assertEqual(self.call(*self.enh,'--apply','--confirm',bill['plan_id'],ec=3)['code'],'BUDGET')
        self.assertEqual(self.call(*self.enh,'--mode','high','--apply','--confirm',bill['plan_id'],'--budget','2',ec=3)['code'],'PLAN_CHANGED')
        self.assertFalse(self.submit.called or self.verify.called)
    def test_duplicate_rejected_and_resume_download(self):
        bill=self.call(*self.enh)
        args=self.enh+['--apply','--confirm',bill['plan_id'],'--budget','2']
        one=self.call(*args)
        self.assertEqual(one['waiting'],1)
        self.assertEqual(one['items'][0]['req'],self.book.rows()[0]['req'])
        self.assertEqual(self.call(*args,ec=3)['code'],'PLAN_CHANGED')
        self.assertEqual(self.submit.call_count,1)
        self.assertEqual(len(self.call('queue')['tasks']),1)
        self.assertEqual(self.call(*self.enh)['points'],0)
        res=['resume','--id',one['batch']]
        preview=self.call(*res)
        self.assertEqual(preview['points'],0)
        self.api.call.return_value={'id':'42','status':'SUCCEEDED','url':'fake'}
        with patch.object(ej,'fetch',side_effect=lambda url,dst,notify:video(dst,2)):
            self.assertEqual(self.call(*res,'--apply','--confirm',preview['plan_id'])['counts'],{'已保存':1})
        self.assertEqual(self.submit.call_count,1)
        self.assertEqual(len(self.call('queue')['batches']),0)
        self.assertTrue(self.call(*res)['complete'])
    def test_lost_receipt_never_recreates(self):
        self.api.call.side_effect=c.Network('offline')
        bill=self.call(*self.enh)
        job=self.call(*self.enh,'--apply','--budget','2','--confirm',bill['plan_id'])
        req=self.book.rows()[0]['req']
        self.assertEqual(self.call(*self.enh)['eligible'],0)
        self.api.call.side_effect=None;self.api.call.return_value={'items':[dict(id='42',request=req,status='QUEUED')]}
        self.assertEqual(self.call('refresh','--id',req,'--apply')['task'],'42')
        self.assertEqual(self.submit.call_count,1)
        self.assertEqual(self.call('resume','--id',job['batch'])['points'],0)
    def test_invalid_lock(self):
        from PySide6.QtCore import QLockFile
        l=QLockFile(str(c.ROOT/'yingxu.agent.lock'));self.assertTrue(l.tryLock(0))
        try:
            self.assertEqual(self.call('repair','--project',self.project,'--apply',ec=4)['code'],'APP_BUSY')
            self.assertFalse(self.target.exists())
        finally:l.unlock()
    def test_replace_local_then_rollback(self):
        import auto_replace as ar,studio
        backups=self.base/'备份'
        old_commit=studio.commit
        def isolated(plans,yes):
            self.assertEqual(set(plans),{self.src.parent})
            return old_commit(plans,yes,backups)
        hd=self.base/'本地高清';hd.mkdir()
        clip=c.inspect(self.src,hd,'原素材')
        sha=digest(self.src);video(clip.dest,2)
        def fixture(a,notify):
            x=aj.flow.Item(1,clip.src.name,project=self.project,paired_clip=clip,sha=sha,status='可回套',
                           hd=clip.dest,hdsha=digest(clip.dest),manual_paths=(clip.src,))
            x.replacement=ar.resolve(x);x.target=clip.src
            return self.project,[x]
        with patch.object(aj,'inventory',side_effect=fixture),patch.object(studio,'commit',side_effect=isolated):
            args=['replace','--project',self.project,'--episodes','1']
            plan=self.call(*args)
            self.assertEqual(plan['points'],0)
            self.assertEqual(digest(self.src),sha)
            applied=self.call(*args,'--apply','--confirm',plan['plan_id'])
            self.assertEqual(applied['counts'],{'已回套':1})
        self.assertEqual(digest(self.src),digest(clip.dest))
        manifest=next(backups.glob('*/manifest.json'))
        with patch.object(swap,'history',return_value=[(manifest.parent,pi.plain_json(manifest))]):
            key=self.call('backups')[0]['id']
            restore=['restore','--id',key]
            plan=self.call(*restore)
            self.call(*restore,'--confirm',plan['plan_id'],'--apply')
        self.assertEqual(digest(self.src),sha)
        self.assertFalse(self.submit.called or self.verify.called)
    def test_lost_source_after_plan(self):
        bill=self.call(*self.enh)
        video(self.src,light=90)
        self.call(*self.enh,'--budget','99','--apply','--confirm',bill['plan_id'],ec=3)
        self.assertFalse(self.submit.called)
