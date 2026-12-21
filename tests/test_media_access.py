"""在独立文件上模拟剪映的 Windows 文件占用和替换期间的状态变化。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import media_access
import studio
import swap
from verify_media import Pair, READY, digest


@unittest.skipUnless(os.name=="nt","Windows 文件共享测试")
class MediaLocks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.back=self.base/"backups"
        self.plans={}
        for i in range(2):
            folder=self.base/f"work-{i}"
            folder.mkdir()
            path=folder/"clip.mp4"
            hd=self.base/f"hd-{i}.mp4"
            path.write_bytes(b"old")
            hd.write_bytes(b"new")
            self.plans[folder]=[Pair(READY,path.name,"fixture",hd,digest(path),digest(hd))]
        self.a,self.b=media_access.targets(self.plans)

    def test_open_file_blocks_whole_plan(self):
        with self.b.open("rb"):
            lock=media_access.inspect_files([self.a,self.b],identify=False)
            self.assertEqual(lock.files,{self.b:"文件被占用"})
            with self.assertRaisesRegex(ValueError,"占用"):
                studio.commit(self.plans,True,self.back)
        self.assertFalse(self.back.exists())
        self.assertEqual(self.a.read_bytes(),b"old")
        self.assertFalse(media_access.inspect_files([self.a,self.b]).files)
        studio.commit(self.plans,True,self.back)
        self.assertEqual(self.b.read_bytes(),b"new")
        self.assertEqual(self.a.read_bytes(),b"new")

    def test_lock_during_backup_rolls_back_previous_batch(self):
        original=swap.backup_file
        handles=[]
        def hold(src,dst,sha):
            original(src,dst,sha)
            if src==self.b:handles.append(src.open("rb"))
        try:
            with patch.object(swap,"backup_file",hold),self.assertRaisesRegex(ValueError,"占用"):
                studio.commit(self.plans,True,self.back)
        finally:
            for handle in handles:handle.close()
        self.assertTrue(handles)
        self.assertTrue(all(p.read_bytes()==b"old" for p in (self.a,self.b)))
        self.assertTrue(all(m["state"]=="已还原" for _,m in swap.history(self.back)))

    def test_restore_waits_for_lock(self):
        job=swap.apply(self.a.parent,self.plans[self.a.parent],self.back)
        data=studio.plain_json(job/"manifest.json")
        with self.a.open("rb"),self.assertRaisesRegex(ValueError,"占用"):
            swap.restore(job,data)
        self.assertEqual(self.a.read_bytes(),b"new")
        self.assertEqual(studio.plain_json(job/"manifest.json")["state"],"已替换")
        swap.restore(job,data)
        self.assertEqual(self.a.read_bytes(),b"old")

    def test_permission_error_during_final_rename(self):
        pair=self.plans[self.a.parent][0]
        with patch("swap.os.replace",side_effect=PermissionError("WinError 5")),self.assertRaisesRegex(ValueError,"不允许替换"):
            swap.swap_file(pair.src,self.a,pair.old,pair.new)
        self.assertEqual(self.a.read_bytes(),b"old")
        self.assertFalse(list(self.a.parent.glob("*.part")))

    def test_missing_path(self):
        self.assertEqual(media_access.problem(self.base/"missing.mp4"),"文件已移动")


if __name__=="__main__":
    unittest.main()
