import tempfile,unittest,os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import actual_refs as ar,project_index as pi,probe_inputs as inputs,timeline_catalog as tc
from verify_media import digest

class Recovery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.folder=self.base/'master'
        self.project=self.base/'project'
        self.project.mkdir()
        self.line='a-b'
        d=self.folder/'Timelines'/self.line
        d.mkdir(parents=True)
        (d/'draft_content.json').write_bytes(b'opaque')
        pi.save_meta(d.parent/'project.json',dict(timelines=[dict(name='9',id=self.line),dict(name='8',id='a-c')]))
        self.ep=tc.handle(self.folder,self.line)
        self.ver=ar.version(self.folder,self.line)
        self.rows=[]
        self.src=self.base/'downloads'
        self.src.mkdir()
        for i in ['A','B']:
            f=self.make('《示例》-第8集-8-'+i+'.mp4')
            self.rows.append(SimpleNamespace(name=f.name,obj=dict(found=str(f),_evidence='unavailable')))
        self.target=self.make('《示例》-第9集-9-C.mp4')
        self.duplicate=self.make('《示例》-第9集-9-C (1).mp4')
        self.index=self.project/pi.HERE
        pi.save_meta(self.index,dict(projects=[str(self.folder)],rows=[],timeline_catalog=dict(
            tabs=[dict(handle=self.ep,project=str(self.folder))])))
        self.before=digest(self.index)
        root=patch.object(ar,'ROOT',self.base/'proof')
        root.start();self.addCleanup(root.stop)
    def make(self,name):
        p=self.src/name
        p.write_bytes(b'original')
        return p
    def test_never_choose_by_filename_or_sha(self):
        for name in ['《另一部》-第9集-9-C.mp4','《示例》-第19集-19-C.mp4','《示例》-第9集-9-C_视频增强C.mp4']:
            self.make(name)
        seen=inputs.neighbors(self.folder,self.rows)
        self.assertEqual(seen,{self.target,self.duplicate})
        self.assertEqual(digest(self.index),self.before)
        self.assertFalse(inputs.neighbors(self.folder,self.rows[:1]))
        self.assertEqual(inputs.archive_observed(self.project,self.folder,self.ep,self.ver,{self.duplicate},
            {p:ar.file_state(p) for p in seen}),1)
        rec,=pi.plain_json(self.index)['rows']
        self.assertEqual(rec['name'],self.duplicate.name)
        self.assertEqual(digest(pi.group(self.project,9)/rec['name']),digest(self.duplicate))
        self.assertEqual(ar.lookup(self.folder,dict(rec,ep=self.ep))[1],self.duplicate)
        self.assertEqual(digest(next(self.project.glob('.index-before-probe-*'))),self.before)
        self.duplicate.write_bytes(b'changed')
        self.assertIsNone(ar.lookup(self.folder,dict(rec,ep=self.ep)))
    def test_changed_source_rejected(self):
        prior={self.target:ar.file_state(self.target)}
        self.target.write_bytes(b'changed input')
        with self.assertRaises(ValueError):
            inputs.archive_observed(self.project,self.folder,self.ep,self.ver,{self.target},prior)
        self.assertEqual(digest(self.index),self.before)
    def test_only_full_valid_scope_suppresses_recheck(self):
        inputs.archive_observed(self.project,self.folder,self.ep,self.ver,{self.target},
            {self.target:ar.file_state(self.target)},native=True)
        item=dict(pi.plain_json(self.index)['rows'][0],ep=self.ep)
        self.assertEqual(ar.lookup(self.folder,item)[0],'剪映外链')
        self.assertIsNone(ar.proven_scope(self.folder,self.ep,[item]))
        ar.save_scope(self.folder,self.ep,self.ver,{self.target})
        self.assertEqual(ar.proven_scope(self.folder,self.ep,[item]),{self.target})
        self.assertIsNone(ar.proven_scope(self.folder,self.ep,[]))
        self.target.write_bytes(b'changed source')
        self.assertIsNone(ar.proven_scope(self.folder,self.ep,[item]))
    def test_do_not_overwrite_archive(self):
        dst=pi.group(self.project,9)/self.target.name
        dst.parent.mkdir()
        dst.write_bytes(b'other')
        with self.assertRaises(ValueError):
            inputs.archive_observed(self.project,self.folder,self.ep,self.ver,{self.target},{self.target:ar.file_state(self.target)})
        self.assertEqual(dst.read_bytes(),b'other')
        self.assertEqual(digest(self.index),self.before)
    def test_repeat_only_on_short_reads(self):
        import threading,draft_render as dr
        def run():
            return inputs.native(self.folder,self.line,'stable',{self.target,self.duplicate},lambda _:None,threading.Event())
        with patch.object(dr,'jy_running',return_value=False),patch.object(dr,'revision',return_value='stable'):
            with patch.object(inputs,'native_once',side_effect=[(2,{self.target}),(2,{self.duplicate})]):
                self.assertEqual(run(),{self.target,self.duplicate})
            with patch.object(inputs,'native_once',side_effect=[(2,{self.target}),(3,{self.duplicate})]):
                with self.assertRaises(ValueError):run()
            with patch.object(inputs,'native_once',return_value=(1,{self.target})) as once:
                self.assertEqual(run(),{self.target})
                self.assertEqual(once.call_count,1)
