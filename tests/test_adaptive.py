import os,json,shutil,tempfile,contextlib,io
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import project_index as pi,media_search as ms,actual_refs
from draft_links import contexts,timelines
from verify_media import digest
from test_auto_replace import video

class AutoSearch(TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.disk=self.root/'本机'
        self.d=self.disk/'Users'/'wzY'/'AppData'/'Local'/'JianyingPro'/'User Data'/'Projects'/'com.lveditor.draft'/'1-9'
        self.local=self.d/'Resources'/'local'
        self.local.mkdir(parents=True)
        self.out=self.disk/'归档'
        self.ext=self.disk/'素材中心'/'雪城'
        self.ext.mkdir(parents=True)
        self.names=[f'1-第1集-分镜{i}-{v}.mp4' for i,v in enumerate([2,2,1,3,2,2],1)]
        self.namesfile(self.names)
        (self.d/'draft_content.json').write_bytes(b'opaque')
        self.labels=['9','4-1','5-1','6','7-1','8','悬疑','搞笑','1','2+3','7-2','5-2','4-2','抽象','时间线01']
        (self.d/'Timelines').mkdir()
        self.write('Timelines/project.json',dict(timelines=[dict(name=n,id=f'ln{x}') for x,n in enumerate(self.labels)]))
        self.clip=self.root/'sample.mp4'
        video(self.clip,1,count=12)
        for p in (patch.object(ms,'fixed_drives',return_value=[self.disk]),
                  patch.object(pi,'default_roots',return_value=[self.disk/'下载'])):
            p.start();self.addCleanup(p.stop)
    def write(self,n,data):
        (self.d/n).write_text(json.dumps(data),encoding='utf-8')
    def namesfile(self,ns):
        self.write('key_value.json',{str(k):{'materialName':n} for k,n in enumerate(ns)})
    def runsearch(self,old=None,searcher=None):
        q=searcher or ms.Search()
        before={x:digest(x) for x in self.d.rglob('*') if x.is_file()}
        with contextlib.redirect_stdout(io.StringIO()):
            r=pi.refresh_index(self.out,old,searcher=q) if old else pi.collect([self.d],self.out,searcher=q)
        self.assertEqual(before,{x:digest(x) for x in self.d.rglob('*') if x.is_file()})
        return r
    def test_screenshot_upgrade_6(self):
        for n in self.names:shutil.copy(self.clip,self.ext/n)
        with contextlib.redirect_stdout(io.StringIO()):old=pi.collect([self.d],self.out)
        self.assertEqual(6,sum(not x['archive'] for x in old['rows']))
        r=self.runsearch(old)
        self.assertEqual(6,len(r['rows']))
        self.assertTrue(r['expanded_scan'])
        for x in r['rows']:
            self.assertEqual(x['ep'],1)
            self.assertTrue(x['archive'] and not x['blocked'])
            self.assertEqual(x['target'],'')
            self.assertEqual(x['found'],str(self.ext/x['name']))
            self.assertIsNone(actual_refs.lookup(self.d,x))
    def test_screenshot_5_missing_one(self):
        for i,n in enumerate(self.names):
            if i!=4:shutil.copy(self.clip,self.ext/n)
        r=self.runsearch()
        self.assertEqual([self.names[4]],[x['name'] for x in r['rows'] if x['blocked']])
        shutil.copy(self.clip,self.ext/self.names[4])
        r=self.runsearch(r)
        self.assertTrue(all(x['archive'] and not x['blocked'] for x in r['rows']))
    def test_internal_only_no_search(self):
        for n in self.names:shutil.copy(self.clip,self.local/n)
        with patch.object(ms,'fixed_drives',side_effect=AssertionError('scan forbidden')):
            r=self.runsearch()
        for x in r['rows']:
            self.assertTrue(x['archive'] and not x['blocked'])
            self.assertEqual(x['local_copies'],[dict(project=str(self.d),file=x['name'])])
            self.assertEqual(x['found'],str(self.local/x['name']))
    def test_paths_and_ids(self):
        entries=[]
        for j,n in enumerate(self.names):
            id0=f'{j+1:032x}'
            p=self.local/(id0+'.mp4')
            shutil.copy(self.clip,p)
            val=[p.as_uri(),'##_draftpath_placeholder_ABC_##/Resources/local/'+p.name,
                 'Resources/local/'+p.name,str(p),None,None][j]
            entries.append(dict(extra_info=n,file_Path=val,**({'id':id0} if j==4 else {'local_material_id':id0} if j==5 else {})))
        self.write('draft_meta_info.json',dict(draft_materials=[dict(type=0,value=entries)]))
        self.write('draft_agency_config.json',{'marterials':[{'source_path':str(f)} for f in self.local.iterdir()]})
        r=self.runsearch()
        self.assertFalse(r['expanded_scan'])
        self.assertEqual(self.names,[x['name'] for x in r['rows']])
        for x in r['rows']:
            self.assertTrue(x['archive'] and not x['blocked'])
            self.assertEqual(len(x['local_copies']),1)
    def test_external_offline_old_record(self):
        n=self.names[0]
        self.namesfile([n])
        self.write('draft_agency_config.json',dict(marterials=[dict(source_path=str(self.disk/'旧位置'/n))]))
        shutil.copy(self.clip,self.local/n)
        r=self.runsearch()['rows'][0]
        self.assertTrue(r['archive'] and not r['blocked'])
        self.assertIn('原路径缺失',r['note'])
    def test_versions_different(self):
        n=self.names[0];self.namesfile([n])
        shutil.copy(self.clip,self.ext/n)
        (self.disk/n).write_bytes(b'other')
        r=self.runsearch()['rows'][0]
        self.assertTrue(r['blocked'] and not r['archive'])
        self.assertIn('同名文件内容不同',r['note'])
    def test_versions_equal(self):
        n=self.names[0];self.namesfile([n])
        shutil.copy(self.clip,self.ext/n);shutil.copy(self.clip,self.disk/n)
        r=self.runsearch()['rows'][0]
        self.assertTrue(r['archive'] and not r['blocked'])
    def test_missing_real_only(self):
        for folder in ['另一个草稿','超分素材/素材','缓存','代理视频/proxy','Users/other','备份','别的映序归档']:
            d=self.disk/folder;d.mkdir(parents=True)
            if folder=='另一个草稿':(d/'draft_content.json').write_bytes(b'opaque')
            if folder=='别的映序归档':(d/pi.HERE).write_text('{}')
            for n in self.names:shutil.copy(self.clip,d/n)
        r=self.runsearch()
        self.assertTrue(all(x['blocked'] and not x['archive'] for x in r['rows']))
    def test_invalid_relative_and_uri(self):
        for v in ['file://other/path/a.mp4','file:///C:/temp/../p.mp4','http://foo/bar.mp4',
                  'Resources/local/../../foo.mp4','/foo.mp4','//some-host/media/1.mp4','C:foo.mp4']:
            self.assertIsNone(ms.original_path(self.d,v))
    def test_unrelated_id_no_guess(self):
        n=self.names[0];self.namesfile([n])
        shutil.copy(self.clip,self.local/('b'*32+'.mp4'))
        r=self.runsearch()['rows'][0]
        self.assertTrue(r['blocked'] and not r['archive'])
    def test_prior_content(self):
        n=self.names[0];self.namesfile([n])
        shutil.copy(self.clip,self.ext/n)
        old=self.runsearch()
        (self.ext/n).rename(self.local/('f'*32+'.mp4'))
        original=pi.group(self.out,1)/n
        original.rename(self.root/'preserved.mp4')
        r=self.runsearch(old)['rows'][0]
        self.assertTrue(not r['blocked'] and original.exists())
        self.assertEqual(digest(original),digest(self.clip))
    def test_record_mismatch(self):
        n=self.names[0]
        self.write('key_value.json',{'a':dict(materialName=n,width=3000,height=4800)})
        shutil.copy(self.clip,self.ext/n)
        r=self.runsearch()['rows'][0]
        self.assertTrue(r['blocked'] and not r['archive'])
    def test_disk_skipped(self):
        s=ms.Search();s.stop.set()
        shutil.copy(self.clip,self.local/self.names[0])
        for n in self.names:shutil.copy(self.clip,self.ext/n)
        r=self.runsearch(searcher=s)
        self.assertTrue(r['scan_skipped'])
        self.assertEqual(1,sum(bool(x['archive']) for x in r['rows']))
    def test_no_records_named_local(self):
        self.namesfile([])
        for n in self.names:shutil.copy(self.clip,self.local/n)
        r=self.runsearch()
        self.assertEqual(self.names,[x['name'] for x in r['rows'] if x['archive']])
    def test_corrupt(self):
        (self.ext/self.names[0]).write_bytes(b'unplayable')
        shutil.copy(self.clip,self.ext/self.names[1])
        r=self.runsearch()
        self.assertIn('无法读取',r['rows'][0]['note'])
        self.assertTrue(r['rows'][1]['archive'])
    def test_timeline(self):
        self.assertEqual(pi.numbered_lines(self.d),set(range(1,10)))
        self.assertEqual(pi.timeline_number('4-1'),4)
        self.assertEqual(pi.timeline_number('4-2'),4)
        self.assertEqual(pi.timeline_number('2+3'),0)
        self.assertEqual(pi.combined('2+3'),(2,3))
        self.assertEqual(pi.timeline_number('时间线01'),0)
        refs=contexts(dict(rows=[dict(name=str(n)+'.mp4',ep=n) for n in range(1,10)],projects=[self.d]),{self.d:set()},[])
        self.assertIn('2+3',refs[3].tip)
        self.assertIn('4-2',refs[4].tip)
        self.assertRaises(ValueError,actual_refs.line_for,self.d,4)
