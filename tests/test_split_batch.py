from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from PySide6.QtGui import QImage
import timeline_split as sp
import split_native as sn
import draft_render as dr

class BatchTests(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out=Path(scratch.name).resolve()
        self.src=self.out/'总工程'
        self.lines=[dict(name=f'{n}集',id='line'+str(n)) for n in range(180,191)]
        sp.new_json(self.src/'Timelines/project.json',dict(timelines=self.lines))
        for line in self.lines:
            p=self.src/'Timelines'/line['id']/'draft_content.json'
            p.parent.mkdir()
            p.write_bytes(line['id'].encode()*64)
        self.parts=[sp.analyze(self.src,l,l['name'],mode='copy') for l in self.lines]
        self.calls=[]
    def fake(self,p,work,target):
        self.calls.append(p.title)
        if p.title=='189集' and self.calls.count(p.title)==1:
            work.mkdir()
            raise sn.LocalLinksMissing(sn.RELINK)
        meta=sp.write_line(p,work,target)
        meta.update(mode='copy',used=1,draft_timeline_materials_size_=20,tm_duration=9000,draft_cover='draft_cover.jpg')
        img=QImage(50,50,QImage.Format_RGB32);img.fill(0xff567877)
        assert img.save(str(work/'draft_cover.jpg'),'JPEG')
        import json
        (work/'draft_virtual_store.json').write_text(json.dumps(dict(draft_virtual_store=[dict(type=1,value=[dict(child_id='clip')])])))
        file=work/'Resources/local/a.mp4'
        file.parent.mkdir(parents=True);file.write_bytes(b'content')
        sp.new_json(work/sn.RECEIPT,dict(source=str(p.src),line=p.line['id'],revision=dr.revision(p.src),
            proof=sn.proof(work,p.line['id']),meta=meta,stamp=sp.digest(work/'draft_meta_info.json')))
        return meta
    def go(self,parts=None):
        with patch.object(sn,'collect',side_effect=self.fake),patch.object(dr,'jy_running',return_value=False):
            return sp.split_batch(parts or self.parts,self.out,lambda s:None)
    def test_fail_at_ten_then_resume_only_that_one(self):
        before=dr.revision(self.src)
        first=self.go()
        self.assertEqual(first.failed,{'189集':sn.RELINK})
        self.assertEqual(len(first.ready),10)
        self.assertTrue((self.out/'190集').is_dir())
        self.assertFalse((self.out/'189集').exists())
        second=self.go()
        self.assertEqual(second.failed,{})
        self.assertEqual(len(second.resumed),10)
        self.assertEqual(len(second.ready),11)
        self.assertEqual(self.calls,[l['name'] for l in self.lines]+['189集'])
        self.assertEqual(dr.revision(self.src),before)
    def test_existing_file_must_match(self):
        parts=self.parts[:1]
        self.go(parts)
        file=self.out/'180集'/'Resources/local/a.mp4'
        file.write_bytes(b'changed')
        self.assertIn('180集',self.go(parts).failed)
        self.assertEqual(self.calls,['180集'])
        self.assertEqual(file.read_bytes(),b'changed')
    def test_unrelated_output_untouched(self):
        d=self.out/'180集';d.mkdir()
        self.assertIn('180集',self.go(self.parts[:1]).failed)
        self.assertEqual(self.calls,[])
        self.assertEqual(list(d.iterdir()),[])
    def test_wrong_mode_or_source_blocked(self):
        part=self.parts[0];self.go([part])
        for src,mode in [(part.src,'keep'),(self.out/'other','copy')]:
            self.assertFalse(sn.same_job(self.out/part.title,src,part.line,mode))
        (part.folder/'draft_content.json').write_bytes(b'new'*100)
        new=sp.analyze(self.src,part.line,part.title,mode='copy')
        self.assertIn(part.title,self.go([new]).failed)
    def test_media_missing_detected_before_click(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        (self.out/'.locked').touch()
        ses=SimpleNamespace(folder=self.out,job=None,step=Mock(),verify=Mock(),click=Mock(),
                find=lambda kind,title:123 if title=='链接媒体' else None,wait=lambda fn,*a:fn())
        with patch.object(sn,'validate_request',return_value='copy'):
            with self.assertRaises(sn.LocalLinksMissing):sn.configure(ses,1)
        ses.click.assert_not_called()
    def test_only_observed_files_survive_discovery(self):
        from contextlib import contextmanager
        sp.new_json(self.src/'draft_meta_info.json',dict(draft_id='source-id'))
        paths=[]
        for n in range(4):
            p=self.src/'Resources/local'/('%032x.mp4'%n)
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(b'video'+bytes([n]))
            paths.append(p)
        used=paths[1:]
        part=sp.analyze(self.src,self.lines[9],'189集',mode='copy')
        for p in used:
            f=self.out/('origin-'+p.name)
            f.write_bytes(b'original-'+p.read_bytes())
            part.originals.restored[p]=f
        @contextmanager
        def snapshot(src,line,version,notify,stop,builder):
            with tempfile.TemporaryDirectory(dir=self.out) as t:
                dst=Path(t)/'tmp'
                builder(src,part.line,dst,dst,None,notify)
                yield dst
        def run(folder,notify,stop,mode):
            self.calls.append(mode)
            if mode=='copy':raise sn.LocalLinksMissing(sn.RELINK)
            if mode=='discover':
                self.assertEqual(len(sp.media_inputs(folder)),4)
                self.assertEqual(sn.media_ids(folder),[])
            else:
                self.assertEqual(len(sp.media_inputs(folder)),3)
                self.assertEqual(len(sn.media_ids(folder)),3)
                pic=QImage(50,50,QImage.Format_RGB32);pic.fill(0xff996670)
                self.assertTrue(pic.save(str(folder/'draft_cover.jpg'),'JPEG'))
            return [p.name for p in used]
        with patch.object(sn.pc,'snapshot',side_effect=snapshot),patch.object(sn,'run',side_effect=run),\
            patch.object(dr,'jy_running',return_value=False),patch('split_cover.native_summary',return_value=(3000000,100)):
            report=sp.split_batch([part],self.out,lambda *_:None)
        self.assertEqual(report.failed,{})
        self.assertEqual(self.calls,['copy','discover','confirm'])
        dst=self.out/part.title
        self.assertEqual({p.name for p in sp.media_inputs(dst)},{p.name for p in used})
        self.assertTrue(all((dst/p.relative_to(self.src)).read_bytes()==b'original-'+p.read_bytes() for p in used))
        self.assertEqual(len(sp.records(dst)),3)
        self.assertTrue(all(f.is_relative_to(dst) for f,_,_ in sp.records(dst)))
        self.assertEqual(sn.resume(part,dst)['restored'],3)
    def test_discovery_is_never_run_for_a_generic_error(self):
        with patch.object(sn,'collect_external',side_effect=ValueError('界面不匹配')),\
            patch.object(sn,'collect_local') as local:
            with self.assertRaisesRegex(ValueError,'界面不匹配'):
                sn.collect(self.parts[0],None,None)
            local.assert_not_called()
    def test_retry_before_publish_only(self):
        p=self.parts[2];work=self.out/'work';target=self.out/p.title
        with patch.object(sn,'collect_once',side_effect=[sn.WindowUnavailable('window'),dict(used=4)]) as call,\
                patch.object(dr,'jy_running',return_value=False),patch('builtins.print'):
            self.assertEqual(sn.collect(p,work,target),dict(used=4))
            self.assertEqual(call.call_count,2)
        for path in (work,target):
            with patch.object(sn,'collect_once',side_effect=sn.WindowUnavailable('window')) as call,\
                    patch.object(dr,'jy_running',return_value=False):
                path.mkdir()
                with self.assertRaises(sn.WindowUnavailable):sn.collect(p,work,target)
                self.assertEqual(call.call_count,1)
                path.rmdir()
    def test_retry_stops_at_two_attempts(self):
        p=self.parts[2]
        with patch.object(sn,'collect_once',side_effect=sn.WindowUnavailable('window')) as call,\
                patch.object(dr,'jy_running',return_value=False),patch('builtins.print'):
            with self.assertRaisesRegex(ValueError,'重试后'):sn.collect(p,self.out/'w',self.out/p.title)
            self.assertEqual(call.call_count,2)
    def test_retry_only_when_idle(self):
        p=self.parts[2]
        with patch.object(sn,'collect_once',side_effect=sn.WindowUnavailable('window')) as call,\
                patch.object(dr,'jy_running',return_value=True):
            with self.assertRaises(sn.WindowUnavailable):sn.collect(p,self.out/'w',self.out/p.title)
            self.assertEqual(call.call_count,1)
    def test_retry_stops_on_master_change(self):
        p=self.parts[2]
        with patch.object(sn,'collect_once',side_effect=sn.WindowUnavailable('window')) as call,\
                patch.object(dr,'jy_running',return_value=False),patch.object(dr,'revision',side_effect=['a','b']):
            with self.assertRaisesRegex(ValueError,'原工程或素材发生变化'):sn.collect(p,self.out/'w',self.out/p.title)
            self.assertEqual(call.call_count,1)
    def test_keep_does_not_turn_into_copy(self):
        p=sp.analyze(self.src,self.lines[0],'180集',mode='keep')
        with patch.object(sn,'collect_external',side_effect=sn.LocalLinksMissing(sn.RELINK)),\
            patch.object(sn,'collect_local') as local:
            with self.assertRaisesRegex(ValueError,'复制至草稿'):
                sn.collect(p,None,None)
            local.assert_not_called()

class CopyPreferenceTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        import jy_local_export as jy
        stack=ExitStack();self.addCleanup(stack.close)
        self.folder=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        (self.folder/'.locked').touch()
        self.job=None;self.mode='copy';self.selected=None
        self.files=[];self.ids=['a','b'];self.switches=[];self.change=False
        for module,name,func in (
            (sn,'validate_request',lambda *a:'copy'),(sn,'import_state',lambda im:self.mode),
            (sn,'media_ids',lambda folder:list(self.ids)),(sp,'media_inputs',lambda folder:self.files),
            (jy,'picture',lambda h:self),(jy,'sig',lambda im,x,*a:'a31c35f8b646b63991b6' if x==145 else 'f2478265ea97d1ada961'),
            (sn.time,'sleep',lambda *_:None)):
            stack.enter_context(patch.object(module,name,func))
    def step(self,msg):pass
    def verify(self,h):self.assertIn(h,(1,2))
    def width(self):return 344
    def height(self):return 792
    def pixelColor(self,x,y):
        from PySide6.QtGui import QColor
        return QColor(0,0,230 if (y==238)==(self.selected=='copy') else 50)
    def find(self,kind,title):
        return 2 if title=='草稿设置' and self.selected else None
    def click(self,h,x,y):
        if h==1:self.selected=self.mode
        elif y in (238,262):self.selected='copy' if y==238 else 'keep'
        else:
            self.mode=self.selected;self.selected=None;self.switches.append(self.mode)
            if self.change:self.ids=['a','c']
            if self.mode=='copy':self.files=['x','y']
    def wait(self,fn,n,msg):
        result=fn()
        if not result:raise ValueError(msg)
        return result
    def put(self,**kw):self.done=kw
    def test_inherited_preference_without_files(self):
        sn.configure(self,1)
        self.assertEqual(self.switches,['keep','copy'])
        self.assertEqual(self.done,dict(mode='copy',copied=self.ids))
    def test_already_complete_is_not_recopied(self):
        self.files=['x','y']
        sn.configure(self,1)
        self.assertEqual(self.switches,[])
        self.assertEqual(self.done['copied'],self.ids)
    def test_external_kept_files_copied_once(self):
        self.mode='keep'
        sn.configure(self,1)
        self.assertEqual(self.switches,['copy'])
    def test_incomplete_native_import_is_not_published(self):
        self.files=['x']
        with self.assertRaises(ValueError):sn.configure(self,1)
        self.assertEqual(self.switches,[])
        self.assertFalse(hasattr(self,'done'))
    def test_changed_ids_stop_before_second_switch(self):
        self.change=True
        with self.assertRaises(ValueError):sn.configure(self,1)
        self.assertEqual(self.switches,['keep'])
        self.assertFalse(hasattr(self,'done'))
