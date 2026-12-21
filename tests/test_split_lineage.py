import os,json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import project_index as pi
import split_lineage as sl
import timeline_split as sp
import verify_media as vm

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data),encoding='utf8')

class Recovered(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        self.base=base
        self.old=base/'old'
        self.root=base/'new'
        self.f=base/'剪映分集素材'/'my media'
        self.output=base/'output';self.output.mkdir()
        self.lines=[dict(id=f'id-{n}',name=f'{n}集') for n in [1,2]]
        write(self.root/'Timelines/project.json',dict(id='project',timelines=self.lines))
        for l in self.lines:
            doc=self.root/'Timelines'/l['id']/'draft_content.json'
            doc.parent.mkdir();doc.write_bytes(b'opaque')
        (self.root/'draft_content.json').write_bytes(b'opaque')
        self.resources=self.root/'Resources/local'
        self.resources.mkdir(parents=True)
        self.idx=self.f/pi.HERE
        self.log=base/'剪映超分替换助手'/'备份'/'job'/'manifest.json'
        self.m=dict(version=1,projects=[str(self.old)],rows=[])
        self.record=dict(version=1,state='已替换',folder=str(self.resources),files=[])
        self.copies=[];self.originals=[]
        for n in [1,2]:
            orig=pi.group(self.f,n)/f'第{n}集-A.mp4'
            orig.parent.mkdir(parents=True);orig.write_bytes(f'original-{n}'.encode())
            self.originals.append(orig)
            row=dict(name=orig.name,ep=n,archive=vm.digest(orig),source_projects=[str(self.old)],local_copies=[])
            for ident in ([10,11] if n==1 else [20]):
                local=self.resources/(f'{ident:032x}.mp4');self.copies.append(local)
                local.write_bytes(f'new-{n}'.encode())
                row['local_copies'].append(dict(file=local.name,project=str(self.old)))
                self.record['files'].append(dict(name=local.name,old=vm.digest(orig),new=vm.digest(local)))
            self.m['rows'].append(row)
        write(self.idx,self.m);write(self.log,self.record)
        mock=patch.object(vm,'BACKUPS',base/'prefs'/'v6'/'备份')
        mock.start();self.addCleanup(mock.stop)
    def get(self):
        index=sp.original_index(self.root,None,others=[self.f])
        return [sp.analyze(self.root,l,l['name'],archive=index) for l in self.lines]
    def test_renamed_and_replaced(self):
        prev=[vm.digest(p) for p in [*self.copies,self.idx,self.log]]
        parts=self.get()
        self.assertEqual([len(p.choices()) for p in parts],[2,1])
        self.assertEqual([len({a.content for a in p.choices()}) for p in parts],[1,1])
        # An archive identifies original bytes, not use on an opaque timeline.
        with self.assertRaisesRegex(ValueError,'不能作为拆分依据'):
            sp.split(parts,self.output,lambda *_:None)
        self.assertFalse(list(self.output.iterdir()))
        for i,p in enumerate(parts):
            self.assertTrue(all(vm.digest(x.content)==vm.digest(self.originals[i]) for x in p.choices()))
        self.assertEqual(prev,[vm.digest(p) for p in [*self.copies,self.idx,self.log]])

    def after_rescan(self):
        # Previously the rescan lost the link to the archive, then catalogued
        # each enhanced GUID as if it were an additional original.
        items=[dict(r,source_projects=[],local_copies=[],blocked=True) for r in self.m['rows']]
        for p in self.copies:
            items.append(dict(ep=0,name=p.name,archive=vm.digest(p),asset_path=str(p),
                              source_projects=[str(self.root)],local_copies=[dict(project=str(self.root),file=p.name)]))
        from timeline_catalog import scan
        return dict(projects=[str(self.root)],rows=items,timeline_catalog=dict(schema=1,tabs=list(scan(self.root))))

    def test_recover_copies_without_proving_playback(self):
        import timeline_catalog as tc
        doc=self.after_rescan()
        restored=tc.project(doc,history_root=self.f)
        self.assertEqual(len(restored['rows']),2)
        self.assertEqual([len(r['local_copies']) for r in restored['rows']],[2,1])
        self.assertTrue(all(r['_copy_confirmed'] and not r.get('_proven') and not r.get('target')
                            for r in restored['rows']))
        self.assertEqual(len(doc['rows']),5)
        write(self.idx,doc)
        self.assertEqual([len(p.choices()) for p in self.get()],[2,1])

    def test_identical_download_not_a_second_billable_job(self):
        import timeline_catalog as tc
        doc=self.after_rescan()
        row=doc['rows'][0]
        twin=self.originals[0].with_name(self.originals[0].stem+' (2).mp4')
        twin.write_bytes(self.originals[0].read_bytes())
        doc['rows'].append(dict(row,name=twin.name,source_projects=[str(self.root)],blocked=False))
        restored=tc.project(doc,history_root=self.f)
        self.assertEqual(len(restored['rows']),2)
        self.assertTrue(all(r['_copy_confirmed'] for r in restored['rows']))

    def test_do_not_claim_replacement_when_one_copy_changed(self):
        self.copies[1].write_bytes(b'new footage')
        doc=sl.replacement_inventory(self.f,self.after_rescan())
        self.assertEqual([r['ep'] for r in doc['rows'] if r.get('_copy_confirmed')],[2])

    def test_rescan_excludes_only_verified_replacements(self):
        from types import SimpleNamespace
        self.copies[1].write_bytes(b'new footage')
        search=SimpleNamespace(unknown=set(self.copies))
        sl.exclude_swapped_inputs(self.f,[self.root],search,{}, {})
        self.assertEqual(search.unknown,{self.copies[1]})
    def test_refresh_after_replacement(self):
        updated=dict(projects=[str(self.root)],rows=[dict(r,blocked=True,local_copies=[]) for r in self.m['rows']])
        sl.preserve(self.m,updated)
        write(self.idx,updated)
        self.assertTrue(all(p.ready() for p in self.get()))
    def test_wrong_path(self):
        write(self.log,dict(self.record,folder=str(self.base/'wrong')))
        self.assertFalse(any(p.ready() for p in self.get()))
    def test_renamed_after_replacement_requires_identity_and_bytes(self):
        import draft_paths
        key=draft_paths.identity(self.root)
        self.m['draft_keys']={str(self.old):key}
        write(self.idx,self.m)
        write(self.log,dict(self.record,folder=str(self.old/'Resources/local')))
        index=sp.original_index(self.root,self.f)
        self.assertEqual(set(index.restored),set(self.copies))
        self.copies[0].write_bytes(b'changed')
        self.assertNotIn(self.copies[0],sp.original_index(self.root,self.f).restored)
        self.old.mkdir()
        self.assertFalse(sp.original_index(self.root,self.f).restored)
    def test_same_name_other_folder_is_not_an_identity(self):
        import draft_paths
        self.m['draft_keys']={str(self.old):dict(draft_paths.identity(self.root),file='different')}
        write(self.idx,self.m)
        write(self.log,dict(self.record,folder=str(self.old/'Resources/local')))
        self.assertFalse(sp.original_index(self.root,self.f).restored)
    def test_rolled_back_job(self):
        write(self.log,dict(self.record,state='已还原'))
        self.assertFalse(any(p.ready() for p in self.get()))
    def test_conflicting_lineage(self):
        item=dict(self.record['files'][0],old='f'*64)
        write(self.log,dict(self.record,files=self.record['files']+[item]))
        self.assertFalse(self.get()[0].ready())
    def test_tampered_archive(self):
        self.originals[0].write_bytes(b'wrong')
        parts=self.get()
        self.assertFalse(parts[0].ready())
        self.assertTrue(parts[1].ready())
    def test_changed_after_preview(self):
        parts=self.get()
        p=self.originals[0];st=p.stat()
        p.write_bytes(b'x'*st.st_size);os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
        with self.assertRaises(ValueError):sp.split(parts,self.output,lambda *_:None)
        self.assertFalse(list(self.output.iterdir()))
    def test_same_local_names_other_project(self):
        import shutil
        shutil.copytree(self.root,self.base/'twin')
        self.assertFalse(any(p.ready() for p in self.get()))
    def test_plain_track_uses_restored_resource(self):
        local=self.copies[0]
        write(self.root/'Timelines/id-1/draft_content.json',dict(tracks=[dict(type='video',segments=[dict(material_id='v')])],
              materials=dict(videos=[dict(id='v',path=str(local))])))
        parts=self.get()
        sp.split(parts[:1],self.output,lambda *_:None)
        dst=self.output/parts[0].title
        source=Path(pi.plain_json(dst/'draft_content.json')['materials']['videos'][0]['path'])
        self.assertEqual(source,dst/'Resources'/'local'/local.name)
        self.assertEqual(vm.digest(source),vm.digest(self.originals[0]))
