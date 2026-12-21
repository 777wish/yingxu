"""Offline tests, including an actual backup/swap/restore inside a fresh temp directory."""
import json,shutil,unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_auto_replace as support
import actual_refs as refs, result_index,auto_replace,workflows as flow
import swap,draft_render,render_evidence
from verify_media import digest

class References(unittest.TestCase):
    def setUp(self):
        f=self.f=support.AutoReplace()
        f.setUp();self.addCleanup(f.doCleanups)
        self.external=f.r/'downloads'/f.src.name
        self.external.parent.mkdir()
        shutil.copyfile(f.src,self.external)
        f.obj.update(found=str(self.external),source_candidates=[str(self.external)],
                     local_copies=[dict(project=str(f.d),file=f.target.name)])
        f.index()
        temporary=patch.object(refs,'ROOT',f.r/'checks')
        temporary.start();self.addCleanup(temporary.stop)
        self.out=f.out/'hd.mp4'
        shutil.copyfile(f.hd,self.out)
        self.row=SimpleNamespace(obj=f.obj,ep=181,a=f.src,b=self.out,name=f.src.name,state='待预检',valid=lambda:True)
    def write_track(self,*paths):
        self.f.draft.write_text(json.dumps(dict(materials=dict(videos=[dict(id=str(i),path=str(p)) for i,p in enumerate(paths)]),
            tracks=[dict(type='video',segments=[dict(material_id=str(i)) for i in range(len(paths))])])))
    def remember(self,path):
        f=self.f
        refs.store(f.d,f.obj,refs.version(f.d,''),path,refs.possible(f.d,f.obj))
    def paired(self):
        f=self.f
        return next(flow.master_items(f.root,f.d,181,[self.row],'low',master=False))
    def test_installed_hd_is_not_proof(self):
        f=self.f;shutil.copyfile(self.out,f.target)
        self.assertFalse(result_index.replaced(f.obj,self.out))
        self.assertEqual(self.paired().status,'需核对')
        self.assertFalse(f.bind().eligible())
    def test_verified_existing_result_backup_restore_and_cache(self):
        f=self.f;shutil.copyfile(self.out,f.target)
        self.remember(self.external)
        before=draft_render.revision(f.d)
        x=self.paired()
        self.assertEqual(x.status,'可回套',x.detail)
        self.assertEqual(x.target,self.external)
        self.assertEqual(flow.plan([x],None,'low',support.quiet),0)
        self.assertEqual(x.status,'可回套',x.detail)
        run=flow.Run([x],None,'low',0,True)
        run.cycle(support.quiet)
        self.assertEqual(x.status,'已回套',x.detail)
        self.assertEqual(digest(self.external),digest(self.out))
        self.assertEqual(digest(f.src),f.obj['archive'])
        self.assertTrue(result_index.replaced(f.obj,self.out))
        self.assertNotEqual(before,draft_render.revision(f.d))
        self.assertEqual(self.paired().status,'已回套')
        [(job,meta)]=swap.history(f.backups)
        swap.restore(job,meta)
        self.assertEqual(digest(self.external),f.obj['archive'])
        self.assertFalse(result_index.replaced(f.obj,self.out))
        f.upload.assert_not_called()
    def test_readable_relative_track_beats_external_file(self):
        f=self.f
        self.write_track(f.target.relative_to(f.d))
        self.assertEqual(f.bind().target,f.target)
        self.assertEqual(self.paired().evidence,'轨道副本')
    def test_readable_external_file_wins_and_only_that_file_changes(self):
        f=self.f;self.write_track(self.external)
        x=f.bind()
        self.assertEqual(x.target,self.external)
        self.assertEqual(f.finish(x).items[0].status,'已回套',x.detail)
        self.assertEqual(digest(f.target),f.obj['archive'])
        self.assertEqual(digest(self.external),digest(f.hd))
    def test_multiple_possible_paths_never_write(self):
        f=self.f;self.write_track(self.external,f.target)
        self.assertFalse(f.bind().eligible())
        self.assertEqual(self.paired().status,'需核对')
    def test_stale_cache_and_consent_invalidated(self):
        f=self.f;self.remember(self.external)
        x=self.paired()
        f.draft.write_bytes(b'changed')
        self.assertIsNone(refs.lookup(f.d,f.obj))
        with self.assertRaises(ValueError):x.confirm_source()
        self.assertFalse(f.backups.exists())
    def test_replaced_or_missing_file_invalidates_receipt(self):
        f=self.f;self.remember(self.external)
        self.external.rename(self.external.with_suffix('.moved'))
        self.assertIsNone(refs.lookup(f.d,f.obj))
        self.assertFalse(f.bind().eligible())
    def test_observation_must_come_from_one_service(self):
        f=self.f
        obs=render_evidence.Observation({f.target:f.target,self.external:self.external})
        obs.output=self.out
        obs.hits[self.external,1]=[1,2,3]
        obs.hits[f.target,1]=[1]
        self.assertEqual(obs.proven(self.out),{self.external})
        obs.hits[f.target,2]=[3,4,5]
        with self.assertRaises(ValueError):obs.proven(self.out)
    def test_desktop_export_rejected(self):
        with patch.object(draft_render,'CACHE',refs.Path.home()/'Desktop'/'test-do-not-create'):
            with self.assertRaises(ValueError):draft_render.preview_directory()
