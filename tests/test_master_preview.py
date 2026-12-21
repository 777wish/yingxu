"""Local-only fixtures. Never launch an editor or contact a service."""
import json,shutil,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import preview_copy as pc, draft_render as dr, timeline_split as sp
import workflows as wf, draft_links as dl, project_index as pi
from test_auto_replace import video,quiet
from verify_media import digest

class MasterProject(unittest.TestCase):
    def setUp(self):
        box=tempfile.TemporaryDirectory();self.addCleanup(box.cleanup)
        self.tmp=Path(box.name).resolve()
        self.src=self.tmp/'master'
        self.reg=self.tmp/'home.json'
        self.arc=self.tmp/'archive'
        self.cache=self.tmp/'cache'
        self.local=self.src/'Resources'/'local'
        self.local.mkdir(parents=True)
        self.stop=threading.Event()
        self.tl=self.src/'Timelines'
        self.lines=[dict(id=sp.uid(),name=str(n)+'集') for n in (180,190)]
        self.first,self.other=[row['id'] for row in self.lines]
        sp.new_json(self.tl/'project.json',dict(timelines=self.lines,main_timeline_id=self.first))
        sp.new_json(self.src/'timeline_layout.json',dict(activeTimeline=self.first))
        for line in self.lines:
            p=self.tl/line['id'];p.mkdir()
            (p/'draft_content.json').write_bytes(line['name'].encode())
        sp.new_json(self.src/'draft_content.json',dict(tracks=[]))
        self.home=dict(draft_ids=1,all_draft_store=[dict(draft_name="orig",draft_fold_path=self.src.as_posix(),draft_id="abc")])
        self.reg.write_text(json.dumps(self.home,indent=3))
        self.initial=self.reg.read_bytes()
        self.rows=[]
        for ep in (180,190):
            src=pi.group(self.arc,ep)/(str(ep)+'-A.mp4')
            src.parent.mkdir(parents=True);pi.group(self.arc,ep,True).mkdir()
            video(src,light=ep-150)
            row=dict(ep=ep,name=src.name,archive=digest(src),blocked=False,source_projects=[str(self.src)],local_copies=[])
            for i in range(2 if ep==180 else 1):
                dst=self.local/f'{ep}_{i}.mp4'
                shutil.copyfile(src,dst)
                row['local_copies'].append(dict(project=str(self.src),file=dst.name))
            self.rows.append(SimpleNamespace(obj=row,a=src,b=None,name=src.name,ep=ep,state=wf.MISSING,valid=lambda:True))
        self.data=dict(projects=[str(self.src)],version=1,rows=[r.obj for r in self.rows])
        sp.new_json(self.arc/pi.HERE,self.data)
        self.version=dr.revision(self.src)
        for p in (patch.object(sp,'ROOT_META',self.reg),patch.object(dr,'find_exe',return_value=True),
                  patch.object(dr,'jy_running',return_value=False),patch.object(dr,'isolated',side_effect=AssertionError("no launch"))):
            p.start();self.addCleanup(p.stop)
    def items(self,*eps):
        views=dl.contexts(self.data,{self.src:set()},[self.src])
        return wf.inventory(self.arc,views,self.rows,set(eps),quiet)
    def test_master_smart_only_selected(self):
        selected=self.items(190)
        self.assertEqual(len(selected),1)
        x=selected[0]
        self.assertEqual((x.ep,x.folder,x.status,x.evidence),(190,self.src,'待超分','总工程匹配'),x.detail)
        x.confirm_source()
        a,b=self.items(180,190)
        self.assertEqual(len(a.replacement.paths),2)
        self.assertEqual(a.evidence,'总工程匹配 × 2')
        self.assertEqual(b.replacement.paths,(self.local/'190_0.mp4',))
        self.assertEqual(dr.revision(self.src),self.version)
    def test_existing_result_and_changed_duplicate(self):
        row=self.rows[0];row.b=pi.group(self.arc,180,True)/'result.mp4'
        video(row.b,2)
        x,=self.items(180)
        self.assertEqual(x.status,'可回套',x.detail)
        self.assertEqual(len(x.replacement.paths),2)
        x.confirm_source()
        (self.local/'180_1.mp4').write_bytes(b'changed')
        with self.assertRaises(ValueError):x.confirm_source()
        self.assertEqual(self.items(180)[0].status,'需核对')
    def test_readable_timeline_excludes_unused(self):
        (self.tl/self.other/'draft_content.json').write_text('{"tracks":[]}')
        self.assertEqual(self.items(190)[0].status,'未在时间线')
    def test_copy_cache_is_per_line_and_cleanup(self):
        result=self.tmp/'out.mp4';video(result)
        dr.save_preview(self.src,self.version,result,self.cache)
        def export(draft,notify,stop,root,ver,lineid):
            self.assertEqual(dr.current_line(draft),self.lines[1])
            self.assertEqual(sp.active_lines(draft),[self.lines[1]])
            self.assertEqual((draft/'draft_content.json').read_bytes(),'190集'.encode())
            self.assertEqual(pi.plain_json(self.reg)['draft_ids'],2)
            self.assertEqual(len(list((draft/'Resources/local').glob('*.mp4'))),3)
            return result,ver
        with patch.object(dr,'export_saved',side_effect=export) as m:
            path,ver=dr.render(self.src,quiet,self.stop,self.cache,lineid=self.other.lower())
            self.assertTrue(path.is_relative_to(pc.scope(self.cache,self.other)))
            self.assertEqual(dr.render(self.src,quiet,self.stop,self.cache,lineid=self.other),(path,ver))
            self.assertEqual(m.call_count,1)
        self.assertEqual(self.reg.read_bytes(),self.initial)
        self.assertEqual(dr.revision(self.src),self.version)
        self.assertFalse(list(self.tmp.glob('JYP*')))
    def test_cancel_while_waiting(self):
        self.stop.set()
        with patch.object(dr,'jy_running',return_value=True),self.assertRaisesRegex(ValueError,'取消'):
            dr.render(self.src,quiet,self.stop,self.cache,lineid=self.other)
        self.assertEqual(self.reg.read_bytes(),self.initial)
    def test_failed_export_keeps_other_updates(self):
        with self.assertRaisesRegex(ValueError,'cancel'):
            with pc.snapshot(self.src,self.other,self.version,quiet,self.stop) as dst:
                reg=pi.plain_json(self.reg);reg['user_update']='keep'
                self.reg.write_text(json.dumps(reg))
                raise ValueError('cancel')
        self.assertFalse(dst.exists())
        self.assertEqual(pi.plain_json(self.reg),dict(self.home,user_update='keep'))
        self.assertEqual(dr.revision(self.src),self.version)

    def test_cache_survives_tab_switch_and_other_edit_but_not_selected_edit(self):
        result=self.tmp/'native.mp4';video(result)
        with patch.object(dr,'export_saved',return_value=(result,'ok')):
            path,ver=dr.render(self.src,quiet,self.stop,self.cache,lineid=self.other,copy_line=True)
        (self.src/'timeline_layout.json').write_text(json.dumps(dict(activeTimeline=self.other)))
        (self.tl/self.first/'draft_content.json').write_bytes(b'another timeline edit')
        hit,newver=pc.lookup(self.src,self.other,self.cache)
        self.assertEqual(hit,path)
        self.assertNotEqual(newver,ver)
        self.assertIsNone(pc.lookup(self.src,self.first,self.cache)[0])
        (self.tl/self.other/'draft_content.json').write_bytes(b'edited')
        self.assertIsNone(pc.lookup(self.src,self.other,self.cache)[0])

    def test_cache_rejects_changed_media_and_changed_movie(self):
        result=self.tmp/'native.mp4';video(result)
        with patch.object(dr,'export_saved',return_value=(result,'ok')):
            path,ver=dr.render(self.src,quiet,self.stop,self.cache,lineid=self.other,copy_line=True)
        path.write_bytes(b'truncated')
        self.assertIsNone(pc.lookup(self.src,self.other,self.cache)[0])
        shutil.copyfile(result,path)
        self.assertEqual(pc.lookup(self.src,self.other,self.cache)[0],path)
        (self.local/'190_0.mp4').write_bytes(b'changed')
        self.assertIsNone(pc.lookup(self.src,self.other,self.cache)[0])

    def test_renamed_with_id_ignores_similar_copy(self):
        import draft_paths as dp
        manifest=pi.plain_json(self.tl/'project.json')
        manifest['id']=sp.uid()
        (self.tl/'project.json').write_text(json.dumps(manifest))
        data=dp.remember(self.data)
        shutil.copytree(self.src,self.tmp/'other')
        moved=self.src.rename(self.tmp/'180-190集')
        found=dp.reconnect(data)
        self.assertEqual(found['projects'],[str(moved)])
        self.assertEqual(found['rows'][0]['source_projects'],[str(moved)])
        self.assertEqual(found['rows'][0]['local_copies'][0]['project'],str(moved))
        self.assertEqual(self.data['projects'],[str(self.src)])

    def old_names(self):
        for r in self.rows:
            for copy in r.obj['local_copies']:
                new=sp.uid().replace('-','')+'.mp4'
                (self.local/copy['file']).rename(self.local/new)
                copy['file']=new
        (self.arc/pi.HERE).write_text(json.dumps(self.data))

    def test_old_index_reconnect_and_smart(self):
        import studio
        self.old_names()
        before=digest(self.arc/pi.HERE)
        moved=self.src.rename(self.tmp/'180-190集')
        data=studio.load_project(self.arc)
        self.assertEqual(data['projects'],[str(moved)])
        self.assertEqual(digest(self.arc/pi.HERE),before)
        for obj,r in zip(data['rows'],self.rows):r.obj=obj
        ctx=dl.contexts(data,{moved:set()},[moved])
        item,=wf.inventory(self.arc,ctx,self.rows,{190},quiet)
        self.assertEqual(item.status,'待超分',item.detail)
        self.assertEqual(item.folder,moved)
        item.confirm_source()

    def test_ambiguous_legacy_and_unrelated_content_stay_offline(self):
        import draft_paths as dp
        self.old_names()
        shutil.copytree(self.src,self.tmp/'copy')
        moved=self.src.rename(self.tmp/'new')
        self.assertIs(dp.reconnect(self.data),self.data)
        (self.tmp/'copy'/'Resources').rename(self.tmp/'other_media')
        for p in (moved/'Resources/local').glob('*.mp4'):p.write_bytes(b'not the same')
        self.assertIs(dp.reconnect(self.data),self.data)

    def test_no_snapshot_when_cancelled(self):
        self.stop.set()
        with patch.object(dr,'export_saved',side_effect=AssertionError('unexpected export')):
            with self.assertRaisesRegex(ValueError,'取消'):
                dr.render(self.src,quiet,self.stop,self.cache,lineid=self.first,copy_line=True)
        self.assertEqual(self.reg.read_bytes(),self.initial)
        self.assertFalse(list(self.tmp.glob('JYP*')))
