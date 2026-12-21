from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import timeline_split as sp
import split_native as sn
import verify_media as vm

class TrackOnly(TestCase):
    def setUp(self):
        sandbox=TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.base=Path(sandbox.name).resolve()
        self.src=self.base/'总工程'
        self.line=dict(id='t181',name='181集')
        sp.new_json(self.src/'Timelines/project.json',dict(timelines=[self.line]))
        self.doc=self.src/'Timelines/t181/draft_content.json'
        self.doc.parent.mkdir()
        self.f=[]
        for name in ('181-A.mp4','181-A (1).mp4','181-A重拍.mp4','181-配音.wav'):
            path=self.src/'Resources/local'/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(b'original' if len(self.f)<2 else name.encode())
            self.f.append(path)
        self.out=self.base/'output';self.out.mkdir()
        sp.new_json(self.src/'draft_meta_info.json',dict(draft_materials=[dict(type=0,value=[
            dict(id=str(i),file_Path=str(p),extra_info=p.name) for i,p in enumerate(self.f)])]))
        sp.new_json(self.src/'key_value.json',{'other':dict(materialName=self.f[2].name)})
    def plain(self):
        from test_auto_replace import video
        video(self.f[0]);self.f[1].write_bytes(self.f[0].read_bytes())
        items=[dict(id='v'+str(i),path=str(p),material_name=p.name,local_material_id='lib'+str(i)) for i,p in enumerate(self.f)]
        self.tracks=[dict(segments=[dict(id=f's{i}',material_id=f'v{k}') for i,k in enumerate([0,1,0,3])])]
        sp.new_json(self.doc,dict(duration=500000,tracks=self.tracks,config=dict(other=True),materials=dict(videos=items[:3],audios=items[3:])))
    def plan(self,mode):
        return sp.analyze(self.src,self.line,'新181',mode=mode)
    def assert_media(self,mode):
        self.plain()
        plan=self.plan(mode)
        self.assertEqual(len(plan.groups()),2)
        before=vm.digest(self.doc)
        meta,=sp.split([plan],self.out,lambda s:None)
        dest=self.out/plan.title
        saved=sp.plain_json(dest/'draft_content.json')
        video=saved['materials']['videos']
        self.assertEqual(self.tracks,saved['tracks'])
        self.assertEqual({'v0','v1'},{v['id'] for v in video})
        self.assertEqual(len({v['path'] for v in video}),1)
        self.assertEqual(len({v['local_material_id'] for v in video}),1)
        self.assertEqual(saved['config'],dict(other=True,material_save_mode=int(mode=='copy')))
        self.assertEqual(len(meta['draft_materials'][0]['value']),2)
        self.assertEqual(len(sn.media_ids(dest)),2)
        self.assertEqual(meta['draft_cover'],'draft_cover.jpg')
        self.assertEqual(meta['tm_duration'],500000)
        self.assertTrue((dest/'draft_cover.jpg').is_file())
        self.assertEqual(len(sp.media_inputs(dest)),2 if mode=='copy' else 0)
        self.assertEqual(len(sp.plain_json(dest/'draft_agency_config.json')['marterials']),2)
        self.assertEqual(sp.plain_json(dest/'key_value.json'),{})
        self.assertEqual(Path(video[0]['path']),dest/'Resources/local'/self.f[0].name if mode=='copy' else self.f[0])
        self.assertEqual(vm.digest(self.doc),before)
    def test_plain_keep(self):self.assert_media('keep')
    def test_plain_copy(self):self.assert_media('copy')
    def test_native_no_staged_library(self):
        self.doc.write_bytes(b'opaque'*150)
        with patch.object(sp,'source_materials',side_effect=AssertionError),patch.object(sp,'generated_sounds',side_effect=AssertionError),patch.object(sn,'run',side_effect=AssertionError):
            part=self.plan('keep')
            self.assertTrue(part.native and part.ready())
            meta=sp.write_line(part,self.out/part.title,self.out/part.title)
        dest=self.out/part.title
        self.assertEqual(sp.media_inputs(dest),[])
        self.assertEqual(sn.media_ids(dest),[])
        self.assertEqual(meta['draft_materials'][0]['value'],[])
        self.assertEqual(sp.plain_json(dest/'draft_agency_config.json')['marterials'],[])
        self.assertEqual(sp.plain_json(dest/'key_value.json'),{})
        self.assertEqual(vm.digest(self.doc),vm.digest(dest/'draft_content.json'))
    def test_native_copy_requires_native_confirmation(self):
        self.doc.write_bytes(b'opaque'*150)
        with patch.object(sn.dr,'jy_running',return_value=True):
            with self.assertRaisesRegex(ValueError,'剪映已退出'):sp.split([self.plan('copy')],self.out,lambda s:None)
        self.assertEqual(list(self.out.iterdir()),[])
    def test_refuse_malformed_or_empty(self):
        for bad in [b'',b'{}',b'{invalid'*60]:
            self.doc.write_bytes(bad)
            self.assertFalse(self.plan('keep').ready())
    def test_block_mismatched_approval(self):
        self.doc.write_bytes(b'opaque'*150)
        p=self.plan('keep')
        p.files[self.f[2]]=sp.Asset(self.f[2],'181-A重拍.mp4','同集',True)
        with self.assertRaises(ValueError):sp.split([p],self.out)
    def test_native_known_hd_without_original(self):
        self.doc.write_bytes(b'opaque'*150)
        p=self.plan('copy')
        p.originals.ledger=SimpleNamespace(enhanced={vm.digest(self.f[2])})
        with self.assertRaisesRegex(ValueError,'无法确认原片'):sn.recover_files(p,[self.f[2]])
    def test_native_match_by_content(self):
        self.doc.write_bytes(b'opaque'*150)
        p=self.plan('copy')
        p.originals.ledger=SimpleNamespace(enhanced={vm.digest(self.f[2])})
        p.originals.restored[self.f[2]]=self.f[0]
        file=self.base/'new-guid.mp4';file.write_bytes(self.f[2].read_bytes())
        self.assertEqual(sn.recover_files(p,[file])[file],(self.f[0],vm.digest(self.f[0])))
        with self.assertRaisesRegex(ValueError,'同内容'):sn.recover_files(p,[file,self.f[1]])
