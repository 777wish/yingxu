import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from PySide6.QtGui import QImage
import split_cover as sc
import split_native as sn
import timeline_split as sp
from verify_media import digest
from test_auto_replace import video

class HomeCover(TestCase):
    def setUp(self):
        box=tempfile.TemporaryDirectory();self.addCleanup(box.cleanup)
        self.root=Path(box.name).resolve()
        self.src=self.root/'master'
        self.tmp=self.root/'JYP-case'
        self.owner=dict(id='id1',line='t2')
        self.line=dict(name='184集',id='t2')
        self.index=self.root/'home.json'
        sp.new_json(self.src/'Timelines/project.json',dict(timelines=[self.line]))
        self.doc=self.src/'Timelines/t2/draft_content.json'
        self.doc.parent.mkdir();self.doc.write_bytes(b'opaque'*120)
        self.tmp.mkdir()
    def cover(self,where,color=0xff7b5446):
        where.parent.mkdir(parents=True,exist_ok=True)
        im=QImage(70,120,QImage.Format_RGB32);im.fill(color)
        self.assertTrue(im.save(str(where),'JPEG',85))
    def home(self,duration=112200000):
        sp.new_json(self.index,dict(all_draft_store=[
            dict(draft_name=self.tmp.name,draft_id='other',draft_fold_path=str(self.root/'elsewhere'),tm_duration=234),
            dict(draft_name=self.tmp.name,draft_id='id1',draft_fold_path=str(self.tmp),tm_duration=duration,
                 draft_timeline_materials_size=216266007)]))
    def test_per_line_summary(self):
        self.cover(self.tmp/'Timelines/t2/draft_cover.jpg')
        self.home()
        self.assertEqual(sc.native_summary(self.tmp,self.owner,self.index),(112200000,216266007))
        self.assertEqual(digest(self.tmp/'draft_cover.jpg'),digest(self.tmp/'Timelines/t2/draft_cover.jpg'))
    def test_wrong_identity(self):
        self.home()
        self.cover(self.tmp/'draft_cover.jpg')
        with self.assertRaises(ValueError):sc.native_summary(self.tmp,dict(self.owner,id='other'),self.index)
    def test_no_black_card(self):
        self.home()
        with self.assertRaises(ValueError):sc.native_summary(self.tmp,self.owner,self.index)
        self.cover(self.tmp/'draft_cover.jpg',0xff000000)
        with self.assertRaises(ValueError):sc.native_summary(self.tmp,self.owner,self.index)
    def test_no_zero_duration(self):
        self.home(0)
        self.cover(self.tmp/'draft_cover.jpg')
        with self.assertRaises(ValueError):sc.native_summary(self.tmp,self.owner,self.index)
    def test_both_modes_prepare_natively(self):
        for mode in ('keep','copy'):
            part=sp.analyze(self.src,self.line,'test',mode=mode)
            with patch.object(sn,'collect') as collect:
                sp.build(part,self.tmp,self.root/'final')
                collect.assert_called_once_with(part,self.tmp,self.root/'final')
    def test_no_home_entry_without_cover(self):
        draft=self.tmp/'draft_meta_info.json'
        draft.write_bytes(b'opaque'*120)
        sp.new_json(self.tmp/'Timelines/project.json',dict(timelines=[self.line]))
        sp.new_json(self.tmp/'timeline_layout.json',dict(activeTimeline='t2'))
        sp.new_json(self.tmp/sn.RECEIPT,dict(meta=dict(draft_name=self.tmp.name,draft_fold_path=str(self.tmp),
            mode='copy',tm_duration=500000,draft_timeline_materials_size_=1234),line='t2',stamp=digest(draft)))
        with self.assertRaises(ValueError):sn.read_meta(self.tmp)
    def test_no_unrelated_picture_on_disk(self):
        self.cover(self.src/'draft_cover.jpg')
        self.home()
        with self.assertRaises(ValueError):sc.native_summary(self.tmp,self.owner,self.index)
    def test_black_intro_skipped(self):
        path=self.src/'one.mp4'
        video(path,light=16,count=25)
        self.doc.write_text('{"tracks":[]}',encoding='utf8')
        p=sp.analyze(self.src,self.line,'test',mode='copy')
        p.files={path:sp.Asset(path,'one.mp4','used',True)}
        p.doc=dict(materials=dict(videos=[dict(id='start',path=str(path))]),tracks=[
            dict(segments=[dict(material_id='start',source_timerange=dict(start=0,duration=900000))])])
        sc.readable_cover(p,self.tmp)
        sc.check_cover(self.tmp/'draft_cover.jpg')
