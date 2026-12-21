from pathlib import Path
import unittest,tempfile,shutil,json,io,contextlib
from unittest.mock import patch
import timeline_catalog as tc,media_search as ms,project_index as pi
from test_auto_replace import video
import actual_refs,workflows as flow,studio,auto_replace,desktop
from verify_media import digest

class Catalog(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.d=self.root/'1-9'
        self.dest=self.root/'结果'
        self.t=self.d/'Timelines'
        self.local=self.d/'Resources/local';self.local.mkdir(parents=True)
        self.a=self.root/'外部原片'/'素材.mp4';self.a.parent.mkdir()
        self.b=self.local/'素材.mp4'
        self.c=self.local/('e'*32+'.mp4')
        for j,p in enumerate((self.a,self.b,self.c)):video(p,light=40+j*40,count=36)
        self.titles=['9','4-1','5-1','6','7-1','8','悬疑','搞笑','1','2+3','7-2','5-2','4-2','抽象','时间线01','时间线02','时间线03']
        self.write(self.d/'draft_content.json',{})
        self.write(self.t/'project.json',dict(id='master',timelines=[dict(id=f'L{i}',name=n) for i,n in reversed(list(enumerate(self.titles)))]+[dict(id='old',name='已删除',is_marked_delete=True)]))
        self.layout([f'L{i}' for i in range(len(self.titles))])
        for i in range(len(self.titles)):self.line(i,[])
        self.line(0,[self.b])
        self.line(1,[self.a,self.c,self.a])
        self.line(12,[self.a])
        for v in (patch.object(ms,'fixed_drives',return_value=[self.root]),patch.object(pi,'default_roots',return_value=[]),patch.object(actual_refs,'ROOT',self.root/'receipts')):
            v.start();self.addCleanup(v.stop)
    def write(self,p,obj):
        p.parent.mkdir(exist_ok=True,parents=True);p.write_text(json.dumps(obj),encoding='utf8')
    def layout(self,order):
        self.write(self.d/'timeline_layout.json',dict(activeTimeline='L2',dockItems=[dict(dockIndex=2,timelineIds=order[2:]),dict(dockIndex=1,timelineIds=['old',*order[:2],order[0]])]))
    def line(self,i,paths):
        doc=dict(id=f'L{i}',materials=dict(videos=[dict(id=str(j),type='video',path=str(p)) for j,p in enumerate(paths)]),tracks=[dict(type='video',segments=[dict(material_id=str(j),id=f'seg{i}-{j}',target_timerange=dict(start=j*100)) for j,p in enumerate(paths)])])
        self.write(self.t/f'L{i}/draft_content.json',doc)
        return doc
    def runscan(self,refresh=False,eps=''):
        before={p:digest(p) for p in self.d.rglob('*') if p.is_file()}
        with contextlib.redirect_stdout(io.StringIO()):
            data=pi.collect([self.d],self.dest,eps=eps,refresh=refresh,searcher=ms.Search(timelines=True))
        self.assertEqual(before,{p:digest(p) for p in self.d.rglob('*') if p.is_file()})
        self.m=tc.project(data)
        self.rows=[]
        for r in self.m['rows']:
            a=studio.archive_dir(self.dest,r['ep'],[r])/r['name']
            self.rows.append(desktop.Main.newrow(None,r['ep'],a,[],r))
        return self.m
    def tab(self,i):return tc.handle(self.d,f'L{i}')
    def batch(self,idx,save=False):
        scope={self.tab(i) for i in idx}
        return flow.inventory(self.dest,tc.contexts(self.m),[r for r in self.rows if r.ep in scope],scope,lambda *a:None,save_only=save)
    def test_tab_order(self):
        m=self.runscan()
        self.assertEqual(self.titles,[v['title'] for v in m['_tabs'].values()])
        self.assertEqual(4,len(m['rows']))
        self.assertEqual(3,len(list(tc.distinct(self.rows))))
        self.assertEqual([str(self.b),str(self.a),str(self.c),str(self.a)],[r['_asset'] for r in m['rows']])
        self.assertNotEqual(self.rows[0].a,self.rows[1].a)
        self.assertEqual(digest(self.rows[0].a),digest(self.b))
        self.assertEqual(digest(self.rows[1].a),digest(self.a))
        self.assertEqual(len(m['rows'][1]['_segments']),2)
        self.assertEqual('live',m['_tabs'][self.tab(6)]['state'])
        self.assertEqual([2,3],m['_tabs'][self.tab(9)]['episodes'])
    def test_filter(self):
        m=self.runscan(eps='4')
        self.assertEqual(['4-1','4-2'],[v['title'] for v in m['_tabs'].values()])
    def test_duplicate_title(self):
        data=pi.plain_json(self.t/'project.json')
        for v in data['timelines']:
            if v['id']=='L12':v['name']='4-1'
        self.write(self.t/'project.json',data)
        self.assertEqual([self.tab(1),self.tab(12)],list(self.runscan(eps='4')['_tabs']))
    def test_reload(self):
        self.runscan()
        ids=list(self.m['_tabs'])
        self.layout(['L12','L1','L0'])
        m=self.runscan(True)
        self.assertEqual(list(m['_tabs'])[:3],[ids[12],ids[1],ids[0]])
        self.assertEqual(len(ids),len(m['_tabs']))
    def test_shared(self):
        self.runscan()
        batch=self.batch([1,12])
        self.assertEqual(2,len(batch),[(v.name,v.status,v.detail) for v in batch])
        self.assertEqual({self.a,self.c},{v.target for v in batch if v.eligible()},[(v.name,v.status,v.detail) for v in batch])
        for item in batch:item.confirm_source()
    def test_shared_end_to_end(self):
        import enhance_jobs as jobs,swap,dreama_c as c
        from unittest.mock import MagicMock
        self.runscan()
        item=next(x for x in self.batch([1,12]) if x.target==self.a)
        old=digest(self.a)
        hd=self.root/'hd.mp4'
        video(hd,2,light=40,count=36)
        fake=MagicMock();fake.ids=dict(userId=999,teamId=999)
        fake.call.side_effect=lambda method,**kw:dict(id='123',status='SUCCEEDED',url='offline')
        book=jobs.Jobs(fake,self.root/'db')
        commit=studio.commit
        def isolated(plans,yes):
            self.assertEqual(set(plans),{self.a.parent})
            return commit(plans,yes,self.root/'备份')
        quiet=lambda *_:None
        with patch.object(studio,'commit',side_effect=isolated),patch.object(c,'upload',return_value='offline') as up,patch.object(
             jobs,'fetch',side_effect=lambda url,dest,progress:shutil.copyfile(hd,dest)):
            price=flow.plan([item],book,'low',quiet)
            self.assertGreater(price,0,item.detail)
            run=flow.Run([item],book,'low',price,True)
            run.cycle(quiet);run.cycle(quiet)
            self.assertEqual(item.status,'已回套',item.detail)
            self.assertEqual(up.call_count,1)
        self.assertEqual(digest(self.a),digest(hd))
        self.assertNotEqual(digest(self.b),digest(hd))
        self.assertEqual(digest(item.clip.src),old)
        [(job,meta)]=swap.history(self.root/'备份')
        swap.restore(job,meta)
        self.assertEqual(digest(self.a),old)
    def test_new_unselected_reference(self):
        self.runscan()
        item=self.batch([0])[0]
        self.assertTrue(item.eligible(),item.detail)
        self.line(6,[self.b])
        self.assertRaises(ValueError,item.confirm_source)
    def test_backup_receipt(self):
        doc=self.line(0,[self.b])
        p=self.t/'L0'
        self.write(p/'template.json.bak',doc)
        self.write(p/'common_attachment/attachment_id_mapping.json',dict(id_mapping=dict(mapping=[dict(uuid='seg0-0')])))
        (p/'draft_content.json').write_bytes(b'opaque')
        m=self.runscan()
        row=m['rows'][0]
        actual_refs.store(self.d,row,actual_refs.version(self.d,'l0'),self.b,actual_refs.possible(self.d,row))
        self.assertTrue(self.batch([0])[0].eligible(),self.batch([0])[0].detail)
        (p/'draft_content.json').write_bytes(b'changed')
        self.assertFalse(self.batch([0])[0].eligible())
    def test_unknown_unmapped(self):
        (self.t/'L2/draft_content.json').write_bytes(b'opaque')
        p=self.local/('b'*32+'.mp4')
        video(p,count=36)
        m=self.runscan()
        r=next(x for x in m['rows'] if x['ep']==self.tab(2) and x['name']==p.name)
        self.assertTrue(r['_pool'])
        self.assertFalse(any(x.eligible() for x in self.batch([2])))
        actual_refs.store(self.d,r,actual_refs.version(self.d,'l2'),p,actual_refs.possible(self.d,r))
        self.assertEqual([x.target for x in self.batch([2]) if x.eligible()],[p])
        renewed=tc.project(studio.load_project(self.dest),receipts=True)
        row=next(x for x in renewed['rows'] if x['ep']==self.tab(2) and x['name']==p.name)
        self.assertTrue(row['_proven'])
    def test_only_one_selected(self):
        self.runscan()
        batch=self.batch([1])
        self.assertEqual([self.c],[v.target for v in batch if v.eligible()],[(v.name,v.status,v.detail) for v in batch])
        self.assertEqual(2,len([v for v in self.batch([1],True) if v.eligible()]))
    def test_changed_before_charge(self):
        self.runscan()
        item=self.batch([0])[0]
        self.assertTrue(item.eligible(),item.detail)
        self.line(0,[self.a])
        with self.assertRaises(ValueError):item.confirm_source()
    def test_hidden(self):
        doc=self.line(2,[self.a])
        doc['tracks'][0]['visible']=False
        self.write(self.t/'L2/draft_content.json',doc)
        m=self.runscan()
        self.assertNotIn(self.tab(2),[r['ep'] for r in m['rows']])
    def test_backup(self):
        doc=self.line(0,[self.b])
        p=self.t/'L0'
        self.write(p/'template.json.bak',doc)
        self.write(p/'common_attachment/attachment_id_mapping.json',dict(id_mapping=dict(mapping=[dict(uuid='seg0-0')])))
        (p/'draft_content.json').write_bytes(b'opaque')
        m=self.runscan()
        self.assertEqual('backup',m['_tabs'][self.tab(0)]['state'])
        self.assertFalse(self.batch([0])[0].eligible())
        self.assertFalse(self.batch([0],save=True)[0].eligible())
        self.assertFalse(m['rows'][0]['target'])
    def test_malformed_mixed(self):
        (self.t/'L3/draft_content.json').write_bytes(b'opaque')
        self.write(self.t/'L3/template.json.bak',self.line(5,[self.c]))
        m=self.runscan()
        self.assertEqual('unavailable',m['_tabs'][self.tab(3)]['state'])
        self.assertTrue(self.batch([0])[0].eligible())
    def test_root(self):
        d=self.root/'第59集'
        doc=self.line(0,[self.a]);doc.pop('id')
        self.write(d/'draft_content.json',doc)
        self.d=d
        m=self.runscan()
        self.assertEqual([59],list(m['_tabs'].values())[0]['episodes'])
        self.assertEqual(actual_refs.lookup(d,m['rows'][0])[1],self.a)
    def test_missing(self):
        self.line(2,[self.root/'没了.mp4'])
        self.runscan()
        self.assertEqual(1,sum(r.state==desktop.LOST for r in self.rows))
        self.assertTrue(self.batch([0])[0].eligible())
    def test_version_mismatch(self):
        doc=self.line(2,[self.a])
        doc['materials']['videos'][0].update(width=1078,height=1920)
        self.write(self.t/'L2/draft_content.json',doc)
        self.runscan()
        self.assertFalse(self.batch([2],True)[0].eligible())
        self.assertTrue(self.batch([0])[0].eligible())
