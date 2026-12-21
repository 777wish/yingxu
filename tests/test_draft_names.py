"""Rename tests use synthetic home indexes and never alter a Jianying project."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import draft_links
import draft_names as dn
import draft_render as dr


class HomeNames(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.a=self.root/'12月20日'
        self.b=self.root/'其他目录'/'12月20日'
        self.a.mkdir();self.b.mkdir(parents=True)
        self.registry=self.root/'root_meta_info.json'
        mock=patch.object(dn,'REGISTRY',self.registry)
        mock.start();self.addCleanup(mock.stop)

    def row(self,path,name,**extra):
        return dict(draft_fold_path=path.as_posix(),draft_name=name,**extra)

    def write(self,*rows):
        self.registry.write_text(json.dumps(dict(all_draft_store=rows),ensure_ascii=False),encoding='utf-8-sig')

    def test_home_takes_priority_over_old_meta(self):
        (self.a/'draft_meta_info.json').write_text(json.dumps({'draft_name':'旧草稿名'}))
        self.write(self.row(self.a,'180-190集'))
        self.assertEqual(dn.draft_name(self.a),'180-190集')
        self.assertEqual(dn.suggested_name(self.a),'180-190集')
        self.assertEqual(self.a.name,'12月20日')

    def test_same_directory_leaf_cannot_redirect(self):
        self.write(self.row(self.a,'甲'),self.row(self.b,'乙'))
        self.assertEqual(dn.draft_name(self.a),'甲')
        self.assertEqual(dn.draft_name(self.b),'乙')
        with patch.object(dr,'drafts',return_value=[self.a,self.b]):
            self.assertTrue(dr.unique_title(self.a))

    def test_duplicates_rejected_by_preview(self):
        self.write(self.row(self.a,'同名项目'),self.row(self.b,'同名项目'))
        with patch.object(dr,'drafts',return_value=[self.a,self.b]):
            self.assertFalse(dr.unique_title(self.a))
            self.assertFalse(dr.unique_title(self.b))

    def test_existing_context_receives_new_name_while_preserving_paths(self):
        self.write(self.row(self.a,'之前'))
        meta=dict(projects=[str(self.a)],rows=[dict(ep=180,name='180.mp4',source_projects=[str(self.a)])])
        view=draft_links.contexts(meta,{self.a:{'180.mp4'}},[self.a])
        self.assertEqual(view[180].label,'之前')
        self.write(self.row(self.a,'180-190集'))
        self.assertEqual(view[180].label,'180-190集')
        self.assertIn('180-190集',view[None].label)
        self.assertEqual(view[180].refs[0].folder,self.a)
        self.assertIn(str(self.a),view[180].tip)

    def test_deleted_invisible_and_older_entries_ignored(self):
        self.write(self.row(self.a,'当前名称',tm_draft_modified=52),
                   self.row(self.a,'过期',tm_draft_modified=40),
                   self.row(self.a,'隐藏',draft_is_invisible=True,tm_draft_modified=105),
                   self.row(self.b,'回收站',tm_draft_removed=991))
        self.assertEqual(dn.draft_name(self.a),'当前名称')
        self.assertEqual(dn.draft_name(self.b),self.b.name)

    def test_no_readable_index(self):
        self.registry.write_bytes(b'{')
        (self.a/'draft_meta_info.json').write_bytes(b'opaque')
        self.assertEqual(dn.draft_name(self.a),self.a.name)
        (self.b/'draft_meta_info.json').write_text(json.dumps({'draft_name':'来自本地记录'}))
        self.assertEqual(dn.draft_name(self.b),'来自本地记录')

    def test_title_cannot_supply_an_output_path(self):
        for bad in ('../elsewhere','C:/other','..',r'..\escape','CON','a:b','测试.'):
            self.write(self.row(self.a,bad))
            self.assertEqual(dn.suggested_name(self.a),self.a.name)

    def test_index_can_be_saved_after_dialog_open(self):
        self.assertEqual(dn.draft_name(self.a),self.a.name)
        self.write(self.row(self.a,'新名字'))
        self.assertEqual(dn.draft_name(self.a),'新名字')
