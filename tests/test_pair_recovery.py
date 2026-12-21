"""All replacement tests use throwaway originals, projects, and backups."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import pair_recovery as recovery
import project_index as index
import studio
import swap
from verify_media import digest,READY,DONE,STOP

class PairRecovery(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.folder=self.root/"分集"
        self.draft=self.root/"单集"
        self.local=self.draft/"Resources"/"local"
        self.name="第12集-场次-1.mp4"
        self.arc=index.group(self.folder,12)/self.name
        self.high=index.group(self.folder,12,True)/"第12集-场次-1_视频增强C.mp4"
        self.real=self.local/"0123456789abcdef.mp4"
        self.src=self.root/"download"/self.name
        self.high_bytes=b"final-hd-file"
        for p in (self.arc,self.high,self.real,self.src):
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(self.high_bytes if p in (self.arc,self.high) else b"original")
        (self.draft/"key_value.json").write_text("{}",encoding="utf-8")
        self.obj=dict(name=self.name,ep=12,archive=digest(self.arc),blocked=True,note="已有同名文件内容不同，未覆盖",
                      found=str(self.src),source_candidates=[str(self.src)],enhanced_candidates=[str(self.high)],target="")
        self.data=dict(version=1,projects=[str(self.draft)],rows=[self.obj])
        index.save_meta(self.folder/index.HERE,self.data)
        self.mock("pair_recovery.profile",return_value=(1088,1920,24,24.04,577))
        self.mock("pair_recovery.candidate_profile",return_value=True)
        self.compare=self.mock("pair_recovery.film.compare",return_value="逐帧、音频一致")
        self.mock("studio.emit")
        self.mock("swap.emit")
    def mock(self,target,**kwargs):
        p=patch(target,**kwargs)
        self.addCleanup(p.stop)
        return p.start()
    def find(self,**kw):
        return recovery.resolve(self.obj,self.arc,self.high,[self.draft],**kw)
    def plan(self,work=None):
        return studio.print_plan(self.folder,work=work or self.draft,save_report=False)
    def test_recover_select_backup_restore(self):
        view=self.find()
        self.assertEqual(view.pair.status,READY)
        self.assertEqual(view.original,self.real)
        self.compare.assert_called_once_with(self.real,self.high,all_frames=True)
        plans,_,report=self.plan()
        self.assertEqual(report[0][2],READY)
        self.assertEqual(plans[self.local][0].name,self.real.name)
        self.assertEqual(plans[self.local][0].old,digest(self.real))
        self.assertEqual(self.arc.read_bytes(),self.high_bytes)
        self.assertEqual(self.real.read_bytes(),b"original")
        backup=self.root/"backups"
        studio.commit(plans,True,backup)
        self.assertEqual(self.real.read_bytes(),self.high_bytes)
        self.assertEqual(self.src.read_bytes(),b"original")
        self.assertEqual(self.plan()[2][0][2],DONE)
        self.assertEqual(self.find().pair.status,DONE)
        swap.restore(*swap.history(backup)[0])
        self.assertEqual(self.real.read_bytes(),b"original")
        self.assertEqual(self.plan()[2][0][2],READY)
    def test_wrong_draft_never_falls_back_to_downloads(self):
        wrong=self.root/"other"
        (wrong/"Resources"/"local").mkdir(parents=True)
        (wrong/"key_value.json").write_text("{}")
        self.assertFalse(self.plan(wrong)[0])
    def test_verification_cannot_override_changed_archive(self):
        self.arc.write_bytes(b"new-data")
        self.high.write_bytes(b"new-data")
        self.assertFalse(self.plan()[0])
        self.assertEqual(self.find().pair.status,STOP)
    def test_different_audio_rejected(self):
        self.compare.side_effect=ValueError("音轨不一致")
        self.assertFalse(self.plan()[0])
        self.assertIn("音轨不一致",self.find().pair.info)
    def test_duplicate_files_rejected(self):
        (self.local/"duplicate.mp4").write_bytes(b"original")
        self.assertFalse(self.plan()[0])
        self.assertEqual(self.find().pair.status,STOP)
    def test_two_viable_versions_rejected(self):
        (self.local/"different.mp4").write_bytes(b"different")
        self.assertFalse(self.plan()[0])
        self.assertEqual(self.find().pair.status,STOP)
    def test_known_other_version_rejected(self):
        self.obj["source_candidates"]=[]
        self.assertEqual(self.find(other={digest(self.real)}).pair.status,STOP)
        self.compare.assert_not_called()
    def test_hd_conflict_rejected(self):
        hd2=self.root/self.high.name
        hd2.write_bytes(b"other_hd")
        self.obj["enhanced_candidates"].append(str(hd2))
        self.assertEqual(self.find().pair.status,STOP)
        self.assertFalse(studio.print_plan(self.folder,self.data,work=self.draft,save_report=False)[0])
    def test_explicit_external_work(self):
        plans,_,_=self.plan(self.src.parent)
        self.assertEqual(plans[self.src.parent][0].name,self.name)
        self.assertNotIn(self.local,plans)
    def test_work_changed_after_preflight(self):
        plans,_,_=self.plan()
        self.real.write_bytes(b"someone-else-edited-this")
        with self.assertRaises(ValueError):studio.commit(plans,True,self.root/"backups")
        self.assertEqual(self.real.read_bytes(),b"someone-else-edited-this")
    def test_version_detection_is_content_based(self):
        v2=self.src.with_name("第12集-场次-2.mp4")
        v2.write_bytes(self.real.read_bytes())
        pairs=[(self.name,self.arc,self.high),(v2.name,v2,None)]
        mapping=recovery.version_map(pairs,self.local)
        self.assertEqual(mapping[self.name],(v2.name,"2"))
        (self.local/"other.mp4").write_bytes(self.high_bytes)
        self.assertEqual(recovery.version_map(pairs,self.local),{})
