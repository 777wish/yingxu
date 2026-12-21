"""Tests for partial project indexes and opaque file names. Synthetic media only."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import project_index as projects
import timeline_split as split
from verify_media import digest


class PackedMedia(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.src=self.base/"原工程"
        self.local=self.src/"Resources/local"
        self.raw=self.base/"下载"
        self.archive=self.base/"整理"
        self.local.mkdir(parents=True)
        self.raw.mkdir()
        self.line=dict(name='181集',id='timeline-181')
        split.new_json(self.src/'Timelines/project.json',dict(timelines=[self.line,dict(name='182集',id='timeline-182')]))
        (self.src/'Timelines/timeline-181').mkdir()
        (self.src/'Timelines/timeline-181/draft_content.json').write_bytes(b'opaque')
        split.new_json(self.src/'key_value.json',{'x':dict(materialName='第182集-B.mp4')})
        self.original=self.raw/'第181集-A-1.mp4'
        self.original.write_bytes(b'video 181')
        self.media=self.local/('b'*32+'.mp4')
        self.media.write_bytes(self.original.read_bytes())
        (self.raw/'第182集-B.mp4').write_bytes(b'video 182')
        for target,kwargs in [('project_index.emit',{}),('project_index.default_roots',dict(return_value=[self.raw]))]:
            m=patch(target,**kwargs);m.start();self.addCleanup(m.stop)

    def collect(self,ep=""):
        return projects.collect([self.src],self.archive,eps=ep)

    def test_opaque_missing_episode(self):
        data=self.collect()
        self.assertEqual([r['ep'] for r in data['rows']],[181,182])
        first=data['rows'][0]
        self.assertEqual(first['name'],self.original.name)
        self.assertEqual(first['archive'],digest(self.media))
        self.assertEqual(first['source_projects'],[str(self.src)])
        self.assertEqual(first['target'],'')
        self.assertEqual(first['local_copies'][0]['file'],self.media.name)
        self.assertFalse(projects.live_targets(data)[self.original.name])
        self.assertEqual(projects.refresh_index(self.archive,data)['rows'][0]['archive'],digest(self.media))

    def test_only_selected_when_no_title_in_index(self):
        data=self.collect('181')
        self.assertEqual([r['ep'] for r in data['rows']],[181])

    def test_omitted_episode_not_reintroduced(self):
        self.assertEqual([r['ep'] for r in self.collect('182')['rows']],[182])

    def test_same_size_wrong_bytes(self):
        self.original.write_bytes(b'video ABC')
        self.assertEqual([r['ep'] for r in self.collect()['rows']],[182])

    def test_download_aliases_and_local_identity(self):
        second=self.local/('a'*32+'.mp4')
        second.write_bytes(self.media.read_bytes())
        (self.raw/'第181集-A-1 (1).mp4').write_bytes(self.media.read_bytes())
        data=self.collect()
        self.assertEqual(len(data['rows']),2)
        self.assertEqual(len(data['rows'][0]['local_copies']),2)
        lib=split.original_index(self.src,self.archive)
        result=split.analyze(self.src,self.line,'181集',archive=lib)
        self.assertEqual({a.path for a in result.choices()},{self.media,second})
        self.assertEqual(len({digest(a.path) for a in result.choices()}),1)

    def test_retake_bytes_not_collapsed(self):
        (self.raw/'第181集-A-2.mp4').write_bytes(b'different')
        (self.local/('3'*32+'.mp4')).write_bytes(b'different')
        self.assertEqual(len(self.collect('181')['rows']),2)

    def test_contradictory_episodes_not_guessed(self):
        (self.raw/'第182集-A-1.mp4').write_bytes(self.media.read_bytes())
        data=self.collect()
        self.assertEqual([r['ep'] for r in data['rows']],[182])
        self.assertEqual(data['local_inventory']['conflicts'],1)

    def test_changed_local_file_is_blocked_in_split(self):
        self.collect()
        self.media.write_bytes(b'changed')
        result=split.analyze(self.src,self.line,'181集',archive=split.original_index(self.src,self.archive))
        self.assertFalse(result.ready())
        self.assertFalse(result.choices())

    def test_no_enhanced_or_other_project_inputs(self):
        self.original.rename(self.raw/'第181集-A-1_视频增强C.mp4')
        for path in [self.raw/'超分素材',self.raw/'另一个草稿']:
            path.mkdir()
            (path/'第181集-A-1.mp4').write_bytes(self.media.read_bytes())
        (self.raw/'另一个草稿/draft_content.json').write_bytes(b'opaque')
        self.assertEqual([r['ep'] for r in self.collect()['rows']],[182])

    def test_explicit_manifest_precedes_packed_discovery(self):
        split.new_json(self.src/'draft_meta_info.json',{'draft_materials':[]})
        self.assertEqual([r['ep'] for r in self.collect()['rows']],[182])

    def test_only_own_episodes(self):
        self.original.rename(self.raw/'第183集-另一个项目.mp4')
        self.assertEqual([r['ep'] for r in self.collect()['rows']],[182])
