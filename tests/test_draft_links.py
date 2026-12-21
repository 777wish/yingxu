"""Test identification using small local timeline indexes, never a working draft."""
import json, tempfile, unittest
from pathlib import Path
from draft_links import contexts
from project_index import live_targets

class DraftLinks(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.rows=[dict(ep=e,name=f"第{e}集-样片.mp4") for e in (45,46)]
        self.master=self.draft("总稿",("a","45集"),("b","46集"))
        self.meta=dict(projects=[str(self.master)],rows=self.rows)
    def draft(self,name,*entries):
        p=self.root/name
        (p/"Timelines").mkdir(parents=True)
        (p/"Timelines"/"project.json").write_text(json.dumps({"timelines":[dict(id=k,name=n,is_marked_delete=bool(deleted)) for k,n,*deleted in entries]}))
        (p/"key_value.json").write_text(json.dumps([{"materialName":r["name"]} for r in self.rows]))
        return p
    def resolve(self,*extra):
        refs={}
        old=live_targets(self.meta)
        new=live_targets(self.meta,refs)
        self.assertEqual(old,new)
        return contexts(self.meta,refs,[self.master,*extra])
    def test_identify_unlabelled_copy_and_ignore_shared_filenames(self):
        a=self.draft("副本二",("A","45集"),("u","时间线02"))
        b=self.draft("副本",("b","46集"))
        wrong=self.draft("第45集-副本",("z","45集"))
        view=self.resolve(a,b,wrong)
        self.assertEqual(view[45].label,"副本二")
        self.assertEqual(view[46].label,"副本")
        self.assertIn(str(self.master),view[45].tip)
        self.assertIn(str(a),view[45].tip)
        self.assertNotIn(str(wrong),view[45].tip)
        self.assertEqual(len(view[None].refs),1)
    def test_multiple_matches_must_not_guess(self):
        a=self.draft("第一版",("a","45集"))
        b=self.draft("第二版",("a","45集"))
        view=self.resolve(a,b)
        self.assertTrue(view[45].uncertain)
        self.assertEqual(view[45].label,"2 个分集工程")
        self.assertEqual({r.folder for r in view[45].refs},{a,b,self.master})
    def test_deleted_or_conflicting_timeline(self):
        a=self.draft("删除",("a","45集",True))
        b=self.draft("改名",("a","46集"))
        view=self.resolve(a,b)
        self.assertEqual(view[45].label,self.master.name)
        self.assertEqual(view[46].label,self.master.name)
    def test_offline_sources_and_unreadable_metadata(self):
        gone=self.root/"离线"
        self.meta["projects"].append(str(gone))
        self.rows[0]["source_projects"]=[str(gone)]
        (self.master/"Timelines"/"project.json").write_bytes(b"\xff")
        view=self.resolve()
        self.assertEqual(view[45].label,self.master.name)
        self.assertIn(str(gone),view[None].tip)
        self.assertIn(str(gone),view[45].tip)
        self.assertNotIn(str(gone),view[46].tip)
        self.assertTrue(view[45].refs[-1].offline)
    def test_reopen_after_rename(self):
        a=self.draft("原名字",("a","45集"))
        self.assertEqual(self.resolve(a)[45].label,"原名字")
        a=a.rename(self.root/"改名后")
        self.assertEqual(self.resolve(a)[45].label,"改名后")
    def test_missing_indexed_project(self):
        self.meta["projects"]=[str(self.root/"不存在")]
        v=self.resolve()
        self.assertTrue(v[45].uncertain)
        self.assertIn("离线",v[45].label)
        self.assertIn("原路径不可用",v[45].tip)

if __name__=="__main__":unittest.main()
