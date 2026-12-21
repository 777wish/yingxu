"""Regression fixtures for numeric series with old unassigned archives."""
import os
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import draft_render as dr
import project_index as pi
import split_ui
import timeline_split as sp


class NumericEpisodes(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.src = self.base / "46-48-1211"
        self.src.mkdir()
        (self.src/"draft_content.json").write_bytes(b"opaque")
        self.lines = [{"id":f"L{i}", "name":name} for i,name in enumerate(["46","47","时间线04"])]
        self.timeline = self.src/"Timelines"
        for item in self.lines:
            folder = self.timeline/item["id"]
            (folder/"common_attachment").mkdir(parents=True)
            (folder/"draft_content.json").write_bytes(b"opaque")
            sp.new_json(folder/"common_attachment/attachment_id_mapping.json",
                        {"id_mapping":{"mapping":[{"uuid":item["id"]+"-seg"}]}})
        sp.new_json(self.timeline/"project.json",{"timelines":self.lines})
        sp.new_json(self.src/"key_value.json",{
            "L1-seg":{"materialName":"47.mp4"}, "another":{"materialName":"46.mp4"},
            "external":{"materialName":"48.mp4"}})
        self.media = [(n,self.base/f"{n}.mp4") for n in range(46,49)]
        for n,path in self.media:
            path.write_bytes(str(n).encode())

    def test_names(self):
        for text,n in [("046",46),("第47集",47),("48集",48),("时间线04",0),("46-48集",0),("46-48-1211",0)]:
            self.assertEqual(sp.number(text),n)
        self.assertEqual(sp.file_ep("046.mp4"),46)
        self.assertEqual(sp.file_ep("04.wav"),0)

    def test_view_preserves_old_index_and_ignores_unmatched(self):
        raw = {"projects":[str(self.src)],"rows":[{"ep":0,"name":p.name} for _,p in self.media]}
        view = pi.episode_view(raw)
        self.assertEqual([r["ep"] for r in view["rows"]],[46,47,0])
        self.assertEqual(view["rows"][0]["_archive_ep"],0)
        self.assertEqual([r["ep"] for r in raw["rows"]],[0,0,0])
        raw["rows"][0]["source_projects"] = [str(self.base/"different")]
        self.assertEqual(pi.episode_view(raw)["rows"][0]["ep"],0)

    def test_repeated_numbers_ambiguous_and_deleted_skipped(self):
        other=self.base/"other"
        (other/"Timelines").mkdir(parents=True)
        sp.new_json(other/"Timelines/project.json",{"timelines":self.lines+[
            {"name":"第46集"},{"name":"47集","is_marked_delete":True}]})
        self.assertEqual(pi.numbered_lines(other),{47})

    def test_current_project_wins_even_when_other_draft_live(self):
        other = self.base/"12月11日"
        w=SimpleNamespace(meta={"projects":[str(self.src)]}, ep=None)
        with patch.object(sp,"drafts",return_value=[other,self.src]), \
             patch.object(sp,"active_lines",return_value=self.lines), \
             patch.object(dr,"editor_start",return_value=1), \
             patch.object(dr,"editing",side_effect=lambda p,s:p==other):
            projects,bound,live=split_ui.sources(w)
        self.assertEqual(projects,[self.src,other])
        self.assertEqual(bound,{self.src})
        self.assertEqual(live,{other})

    def test_stale_lock_does_not_imply_editing(self):
        lock=self.src/".locked"
        lock.touch()
        os.utime(lock,(1000,1000))
        with patch.object(dr,"opened",return_value=True):
            self.assertFalse(dr.editing(self.src,None))
            self.assertFalse(dr.editing(self.src,2000))
            self.assertTrue(dr.editing(self.src,999))

    def test_evidence_and_manual_map(self):
        parts=[sp.analyze(self.src,line,line["name"],{},self.media) for line in self.lines]
        self.assertEqual([a.title for a in parts[0].choices()],["46.mp4"])
        self.assertIn("同名集数",parts[0].choices()[0].reason)
        self.assertEqual([a.title for a in parts[1].choices()],["47.mp4"])
        self.assertIn("片段编号",parts[1].choices()[0].reason)
        self.assertFalse(parts[2].ready())
        manual=sp.analyze(self.src,self.lines[2],"48集",{},self.media,assigned=48)
        self.assertEqual([a.title for a in manual.choices()],["48.mp4"])

    def test_duplicate_candidates_are_not_selected(self):
        duplicate=self.base/"duplicate"/"47.mp4"
        duplicate.parent.mkdir()
        duplicate.write_bytes(b"second version")
        part=sp.analyze(self.src,self.lines[1],"47集",{},self.media+[(47,duplicate)])
        self.assertEqual(len(part.files),2)
        self.assertFalse(part.ready())
