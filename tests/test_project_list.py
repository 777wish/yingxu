"""Menu actions only write UI preferences. Tests use an isolated settings file."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import desktop as d

class ProjectMenu(TestCase):
    def setUp(self):
        scratch=TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base=Path(scratch.name).resolve()
        self.projects=self.base/'分集'
        override=patch.object(d,'BASIC',self.projects)
        override.start();self.addCleanup(override.stop)
        self.a=self.projects/'名下项目'
        self.b=self.projects/'其他项目'
        self.c=self.base/'外部'/'名下项目'
        for path in (self.a,self.b,self.c):
            path.mkdir(parents=True)
            (path/d.HERE).write_bytes(b'original')
        self.ini=str(self.base/'test.ini')
        self.w=self.window()
    def window(self):
        settings=d.QSettings(self.ini,d.QSettings.IniFormat)
        w=SimpleNamespace(settings=settings,folder=None)
        for method in ('saved_paths','listed_projects','set_listed'):
            setattr(w,method,getattr(d.Main,method).__get__(w))
        return w
    def test_removal_survives_restart(self):
        self.w.settings.setValue('recent',str(self.a))
        self.w.set_listed(self.a,False)
        self.assertEqual(self.window().listed_projects(),[self.b])
        self.assertFalse(self.window().saved_paths('recent'))
        self.assertEqual((self.a/d.HERE).read_bytes(),b'original')
        self.w.set_listed(self.a,True)
        self.assertEqual(set(self.window().listed_projects()),{self.a,self.b})
    def test_same_name_in_another_path_is_independent(self):
        self.w.set_listed(self.c,True)
        self.w.set_listed(self.a,False)
        self.assertEqual(set(self.window().listed_projects()),{self.b,self.c})
        self.w.set_listed(self.c,False)
        self.assertEqual(self.window().listed_projects(),[self.b])
        self.w.set_listed(self.c,True)
        self.assertEqual(set(self.window().listed_projects()),{self.b,self.c})
    def test_empty_list_keeps_files(self):
        for path in (self.a,self.b):self.w.set_listed(path,False)
        self.assertEqual(self.window().listed_projects(),[])
        for path in (self.a,self.b):
            self.assertEqual((path/d.HERE).read_bytes(),b'original')
        self.assertEqual(self.window().saved_paths('hiddenProjects'),{self.a,self.b})
