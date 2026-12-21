"""回归测试只在系统临时目录内读写模拟工程，禁用真实素材搜索。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import project_index as index
import studio
from verify_media import digest, READY, STOP, DONE


class DraftPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old = self.root / "已移动-副本"
        self.draft = self.root / "39-46"
        self.packed = self.root / "第41集-副本"
        self.local = self.packed / "Resources" / "local"
        self.folder = self.root / "分集"
        self.work = self.root / "Downloads"
        self.name = "示例剧-第41集-41-1 夜归-1.mp4"
        self.src = self.work / self.name
        self.archive = index.group(self.folder,41) / self.name
        self.high = index.group(self.folder,41,True) / self.name
        for p in (self.draft,self.work,self.local,self.archive.parent,self.high.parent):
            p.mkdir(parents=True)
        self.src.write_bytes(b"original")
        self.archive.write_bytes(b"original")
        self.high.write_bytes(b"upscale")
        self.asset = self.local / "97770abca445.mp4"
        self.asset.write_bytes(b"original")
        for draft in (self.draft,self.packed):
            (draft / "key_value.json").write_text(json.dumps({"materialName":self.name}))
        self.row = dict(ep=41,name=self.name,archive=digest(self.archive),target=str(self.src),
                        found=str(self.src),note="",blocked=False)
        self.data = dict(projects=[str(self.draft),str(self.old)],rows=[self.row],
                         version=1,eps="41",prefix="",suffix="",roots=[])
        index.save_meta(self.folder/index.HERE,self.data)
        for target,kw in (("project_index.default_roots",dict(return_value=[self.work])),
                          ("verify_media.compare",dict(return_value="视频测试桩")),
                          ("studio.emit",{}),("project_index.emit",{})):
            mock=patch(target,**kw)
            mock.start()
            self.addCleanup(mock.stop)

    def plan(self,**kwargs):
        return studio.print_plan(self.folder,**kwargs)

    def test_refresh_missing_draft(self):
        data=index.refresh_index(self.folder,self.data)
        self.assertEqual(data["rows"][0]["archive"],self.row["archive"])
        self.assertEqual(data["rows"][0]["target"],"")
        self.assertEqual(self.plan()[0],{})
        self.assertEqual(self.plan(fallback=True)[0][self.work][0].name,self.name)

    def test_all_missing_and_only_archive(self):
        self.draft.rename(self.root/"renamed")
        self.work.rename(self.root/"unavailable")
        data=index.refresh_index(self.folder,self.data)
        self.assertFalse(data["rows"][0]["blocked"])
        self.assertFalse(self.plan()[0])
        self.assertEqual(self.plan(work=self.packed)[0][self.local][0].name,self.asset.name)

    def test_renamed_draft_local_roundtrip(self):
        plans,_,report=self.plan(work=self.local)
        self.assertEqual(report[0][2],READY)
        self.assertEqual(Path(report[0][3]),self.asset)
        base=self.root/"backups"
        studio.commit(plans,True,base)
        self.assertEqual(self.asset.read_bytes(),b"upscale")
        self.assertEqual(self.plan(work=self.packed)[2][0][2],DONE)
        self.assertEqual(self.src.read_bytes(),b"original")
        self.assertEqual(self.archive.read_bytes(),b"original")
        studio.restore(*studio.history(base)[0])
        self.assertEqual(self.asset.read_bytes(),b"original")

    def test_different_or_ambiguous_content(self):
        (self.local/"another.mp4").write_bytes(b"original")
        self.assertFalse(self.plan(work=self.local)[0])
        self.src.write_bytes(b"modified")
        self.assertEqual(self.plan(fallback=True)[2][0][2],STOP)
        self.assertFalse(self.plan(work=self.archive.parent)[0])

    def test_preserve_expected_digest(self):
        self.archive.write_bytes(b"untrusted")
        data=index.refresh_index(self.folder,self.data)
        self.assertTrue(data["rows"][0]["blocked"])
        self.assertEqual(data["rows"][0]["archive"],self.row["archive"])
        self.assertFalse(self.plan(work=self.local)[0])

    def test_moved_between_selection_and_check(self):
        self.packed.rename(self.root/"renamed")
        with self.assertRaisesRegex(ValueError,"工作目录"):
            self.plan(work=self.local)

    def test_live_reference_priority(self):
        (self.draft/"key_value.json").write_text(json.dumps({"file_path":str(self.src)}))
        self.assertEqual(self.plan()[0][self.work][0].name,self.name)
        (self.draft/"draft_meta_info.json").write_text(json.dumps({"file_path":str(self.root/self.name)}))
        self.assertFalse(self.plan(fallback=True)[0])


if __name__=="__main__":
    unittest.main()
