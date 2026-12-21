from pathlib import Path
import tempfile,threading,unittest,json,contextlib
from unittest.mock import patch
import timeline_split as sp,draft_render as dr
from verify_media import digest

class PerTimeline(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.out=Path(t.name).resolve()
        self.src=s=self.out/'汇总';s.mkdir()
        self.lines=[dict(id=f'line-{i}',name=x,is_marked_delete=(i==4)) for i,x in enumerate(['一','1集','第2集','时间线08','删除'],0)][1:]
        self.files=[]
        for name in ['一.mp4','二.mp4','原配音.wav','废弃.mov','特效.png']:
            f=s/'Resources/local'/name
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(name.encode()*32);self.files.append(f)
        sp.new_json(s/'Timelines/project.json',dict(timelines=self.lines,main_timeline_id='line-1'))
        sp.new_json(s/'timeline_layout.json',dict(activeTimeline='line-1'))
        self.doc=lambda x:s/'Timelines'/x['id']/'draft_content.json'
        for i,x in enumerate(self.lines):
            segs=[dict(material_id=str(i%2),target_timerange=dict(start=300000,duration=1200000)),dict(material_id='2')]
            mats=[dict(id=str(j),path=str(p),material_name=p.name) for j,p in enumerate(self.files)]
            sp.new_json(self.doc(x),dict(duration=1500000,tracks=[dict(segments=segs)],materials=dict(videos=mats[:2]+mats[3:],audios=mats[2:3])))
        self.snapshot=lambda:{p:digest(p) for p in s.rglob('*') if p.is_file()}
        self.before=self.snapshot()
    def parts(self):
        return [sp.analyze(self.src,x,x['name'],{}) for x in sp.active_lines(self.src) if sp.number(x['name'])]
    def do(self):
        return sp.split(self.parts(),self.out,lambda *_:None)
    def test_only_used_media_and_sound(self):
        self.assertEqual(len(sp.active_lines(self.src)),3)
        records=self.do()
        self.assertEqual(2,len(set(m['draft_id'] for m in records)))
        self.assertEqual(self.before,self.snapshot())
        for i,r in enumerate(records):
            d=Path(r['draft_fold_path'])
            self.assertEqual(sp.active_lines(d),[self.lines[i]])
            self.assertEqual({p.name for p in sp.media_inputs(d)},{self.files[i].name,'原配音.wav'})
            self.assertEqual(dr.current_line(d),self.lines[i])
            doc=sp.plain_json(d/'draft_content.json')
            self.assertEqual(doc['tracks'],sp.plain_json(self.doc(self.lines[i]))['tracks'])
            self.assertEqual(len(doc['materials']['videos']),1)
            for k in ('videos','audios'):
                self.assertTrue(Path(doc['materials'][k][0]['path']).is_relative_to(d))
    def test_no_clobber(self):
        self.do()
        with self.assertRaises(ValueError):self.do()
        self.assertEqual(self.before,self.snapshot())
    def test_stale(self):
        parts=self.parts()
        self.files[1].write_bytes(b'new')
        with self.assertRaises(ValueError):sp.split(parts,self.out)
        self.assertFalse((self.out/'1集').exists())
    def test_missing_audio(self):
        p=self.files[2]
        p.rename(p.with_name('other.wav'))
        self.assertTrue(self.parts()[1].problems)
    def test_registry(self):
        rows=self.do();files=[Path(x['draft_fold_path']) for x in rows]
        idx=self.out/'sample.json'
        initial=dict(draft_ids=1,all_draft_store=[dict(draft_fold_path=str(self.src))])
        sp.new_json(idx,initial)
        with self.assertRaises(ValueError):sp.register(files,idx,lambda:False)
        self.assertEqual(2,sp.register(files,idx,lambda:True))
        self.assertEqual(0,sp.register(files,idx,lambda:True))
        self.assertEqual(sp.plain_json(next(self.out.glob('*.bak'))),initial)
        self.assertEqual(sp.plain_json(idx)['all_draft_store'][2:],initial['all_draft_store'])
    def test_only_matching_names(self):
        self.doc(self.lines[0]).write_bytes(b'opaque')
        names=['1-1-1-1219.mp4','2-1-1-1219.mp4']
        sp.new_json(self.src/'key_value.json',{n:dict(materialName=n) for n in names})
        for n in names:(self.out/n).write_bytes(n.encode())
        part=sp.analyze(self.src,self.lines[0],'1集',{},sp.collect_candidates(self.src,[],[self.out]))
        self.assertEqual([f.path.name for f in part.choices()],names[:1])
    def test_mismatch(self):
        with self.assertRaises(ValueError):dr.confirm_line(self.src,'line-2')
    def test_busy_immediate(self):
        with patch.object(dr,'cached',return_value=(None,'id')),patch.object(dr,'find_exe',return_value='jy'),patch.object(dr,'drafts',return_value=[self.src]),patch.object(dr,'jy_running',return_value=True),patch.object(dr,'isolated') as iso:
            with self.assertRaisesRegex(ValueError,'正在运行'):dr.render(self.src,lambda *_:None,threading.Event(),lineid='line-1')
            iso.assert_not_called()
    def test_cache_without_launch(self):
        with patch.object(dr,'cached',return_value=(self.files[0],'id')),patch.object(dr,'find_exe') as launch:
            self.assertEqual(dr.render(self.src,lambda *_:None,threading.Event(),lineid='line-1')[0],self.files[0])
            launch.assert_not_called()
