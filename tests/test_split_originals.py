from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
import timeline_split as sp
from project_index import group,HERE
from verify_media import digest

class OriginalOnly(TestCase):
    def setUp(self):
        td=TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base=Path(td.name).resolve()
        self.src=self.base/'总工程'
        self.out=self.base/'out';self.out.mkdir()
        self.line=dict(id='s41',name='41集')
        self.timeline=self.src/'Timelines/s41'
        self.timeline.mkdir(parents=True)
        (self.timeline/'draft_content.json').write_bytes(b'opaque')
        sp.new_json(self.src/'Timelines/project.json',dict(timelines=[self.line]))
        sp.new_json(self.timeline/'common_attachment/attachment_id_mapping.json',
                    dict(id_mapping=dict(mapping=[dict(uuid='anchor')])))
        self.o=self.base/'第41集-41-4 追问下落-1.mp4'
        self.o.write_bytes(b'original')
        self.h=self.base/'第41集-41-4_追问下落-1_视频增强C.mp4'
        self.h.write_bytes(b'enhanced')
        self.arch=self.base/'归档'
        self.copy=group(self.arch,41)/self.o.name
        self.copy.parent.mkdir(parents=True)
        self.copy.write_bytes(self.o.read_bytes())
        self.peer=self.base/'其他分集'
        self.high=self.peer/'Resources/local/91aaabbbcccc4444.mp4'
        self.high.parent.mkdir(parents=True)
        (self.peer/'draft_content.json').write_bytes(b'peer')
        self.high.write_bytes(self.h.read_bytes())
        sp.new_json(self.peer/'Timelines/project.json',dict(timelines=[self.line]))
        sp.new_json(self.peer/'Timelines/s41/common_attachment/attachment_id_mapping.json',
                    dict(id_mapping=dict(mapping=[dict(uuid='anchor')])))

    def keys(self):
        sp.new_json(self.src/'key_value.json',{'anchor':dict(materialName=self.o.name)})

    def manifest(self,*paths):
        sp.new_json(self.src/'draft_meta_info.json',dict(draft_materials=[dict(type=0,value=[
          dict(extra_info=f.name,file_Path=str(f)) for f in paths])]))

    def lib(self,other=False):
        row=dict(ep=41,name=self.o.name,archive=digest(self.copy),hd=str(self.h),found=str(self.o),
                 source_projects=[str(self.peer if other else self.src)])
        sp.new_json(self.arch/HERE,dict(rows=[row],projects=[str(self.src)]))
        return sp.original_index(self.src,self.arch)

    def analyze(self,lib=()):
        return sp.analyze(self.src,self.line,'41集',{'s41':[self.peer]},lib)

    def test_same_timeline_does_not_authorize_another_draft(self):
        self.manifest(self.o)
        p=self.analyze(self.lib())
        self.assertEqual([a.path for a in p.choices()],[self.o])
        with self.assertRaisesRegex(ValueError,'不能作为拆分依据'):
            sp.split([p],self.out,lambda *_:None)
        self.assertFalse((self.out/'41集').exists())

    def test_only_enhanced_available(self):
        self.keys()
        p=self.analyze([(41,self.high),(41,self.h)])
        self.assertFalse(p.ready())
        self.assertFalse(p.files)

    def test_original_and_hd_both_in_source(self):
        self.manifest(self.o,self.h)
        p=self.analyze(self.lib())
        self.assertEqual(set(p.files),{self.o})

    def test_empty_material_manifest_does_not_fall_back_to_import_history(self):
        self.keys()
        self.manifest()
        self.assertFalse(self.analyze(self.lib()).ready())

    def test_resolution_mismatch_blocks_even_an_original_filename(self):
        from unittest.mock import patch
        self.manifest(self.o)
        with patch("split_sources.resolution_matches",return_value=False):
            p=self.analyze()
        self.assertTrue(any('分辨率' in note for note in p.problems))
        self.assertFalse(p.ready())

    def test_unconfirmed_retake_versions_are_not_both_selected(self):
        other=self.base/'第41集-41-4 追问下落-2.mp4'
        other.write_bytes(b'version 2')
        self.manifest(self.o,other)
        p=self.analyze()
        self.assertFalse(p.choices())
        self.assertEqual(len(p.files),2)
        self.assertFalse(p.ready())

    def test_no_archived_match_if_bound_elsewhere(self):
        self.keys()
        self.assertFalse(self.analyze(self.lib(other=True)).ready())

    def test_hash_aliases_are_rejected(self):
        self.keys()
        self.o.write_bytes(self.h.read_bytes())
        self.copy.write_bytes(self.o.read_bytes())
        self.assertFalse(self.analyze(self.lib()).ready())

    def test_missing_direct_source_cannot_be_replaced_by_a_namesake(self):
        self.manifest(self.o)
        lib=self.lib()
        self.o.rename(self.base/'moved.mp4')
        part=self.analyze(lib)
        self.assertFalse(part.ready())
        self.assertTrue(part.problems)
        self.assertFalse(part.files)

    def test_source_archive_was_changed(self):
        self.keys()
        self.copy.write_bytes(b'new footage')
        self.assertFalse(self.analyze(self.lib()).ready())

    def test_no_manual_additions_after_review(self):
        self.manifest(self.o)
        p=self.analyze()
        with self.assertRaises(ValueError):p.add(self.h,'manual')
        extra=self.base/'extra.mp4'
        extra.write_bytes(b'extra')
        p.files[extra]=sp.Asset(extra,extra.name,'manual',True)
        with self.assertRaises(ValueError):sp.split([p],self.out)
        self.assertFalse((self.out/'41集').exists())

    def test_same_stat_content_change_before_copy(self):
        self.manifest(self.o)
        p=self.analyze()
        stat=self.o.stat()
        self.o.write_bytes(self.h.read_bytes())
        os.utime(self.o,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        with self.assertRaises(ValueError):sp.split([p],self.out,lambda *_:None)
        self.assertFalse((self.out/'41集').exists())

    def test_proxy_and_unreferenced_metadata_ignored(self):
        sp.new_json(self.src/'Timelines/s41/doc',dict(
            tracks=[dict(segments=[dict(material_id='use')])],
            materials=dict(videos=[dict(id='use',path=str(self.o),proxy={'path':str(self.h)}),
                                   dict(id='unused',path=str(self.h))]),
            other={'path':str(self.h)}))
        (self.timeline/'draft_content.json').write_bytes((self.timeline/'doc').read_bytes())
        p=self.analyze()
        self.assertEqual([a.path for a in p.choices()],[self.o])
        self.assertTrue(p.ready())

    def test_plain_timeline_points_to_enhancement(self):
        doc=dict(tracks=[dict(segments=[dict(material_id='use')])],
                 materials=dict(videos=[dict(id='use',path=str(self.h))]))
        sp.new_json(self.timeline/'doc',doc)
        (self.timeline/'draft_content.json').write_bytes((self.timeline/'doc').read_bytes())
        self.assertFalse(self.analyze().ready())

    def test_transient_directory_lock_and_no_overwrite(self):
        from unittest.mock import patch
        old=self.out/'stage'
        new=self.out/'final'
        old.mkdir()
        blocked=PermissionError("short lock")
        blocked.winerror=5
        rename=os.rename
        attempts=[]
        def transient(a,b):
            attempts.append(a)
            if len(attempts)<3:raise blocked
            rename(a,b)
        with patch.object(sp.os,"rename",side_effect=transient),patch.object(sp.time,"sleep"):
            sp.publish_directory(old,new)
        self.assertTrue(new.is_dir())
        self.assertEqual(len(attempts),3)
        old.mkdir()
        with self.assertRaises(ValueError):sp.publish_directory(old,new)
        self.assertTrue(old.is_dir())
        self.assertTrue(new.is_dir())

    def test_same_name_appears_while_waiting(self):
        from unittest.mock import patch
        old=self.out/'stage';old.mkdir()
        new=self.out/'final'
        blocked=PermissionError("short lock");blocked.winerror=32
        with patch.object(sp.os,"rename",side_effect=blocked) as rename, \
             patch.object(sp.time,'sleep',side_effect=lambda _:new.mkdir()):
            with self.assertRaises(ValueError):sp.publish_directory(old,new)
        self.assertEqual(rename.call_count,1)
        self.assertTrue(old.is_dir())
        self.assertTrue(new.is_dir())
