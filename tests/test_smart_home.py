"""Offline homepage tests. No network, jobs, or live draft writes."""
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch,MagicMock
from PySide6.QtWidgets import QApplication,QWidget
import atelier,bench,queue_ui,workflows as flow
from desktop import Row


class SmartHome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.pending=Row(ep=180,name="h.mp4",state=bench.MISSING,b=None,obj={},a=Path('h.mp4'))
        self.hd=Row(ep=180,name="hd.mp4",state='可回套',b=Path('hd.mp4'),obj={},a=Path('o.mp4'))
        self.other=Row(ep=189,name="other.mp4",state=bench.MISSING,b=None,obj={},a=Path('other.mp4'))
        self.main=NS(episode_picks={180},rows=[self.pending,self.hd,self.other],prices={'h.mp4':(35.3,24,2400)},
                     preset='low',folder=Path('test'),draft_views={},job=lambda title,work,done:done(work()))
        self.x=flow.Item(180,'h.mp4',target=Path('h.mp4'),status='待超分')
        self.y=flow.Item(180,'hd.mp4',target=Path('o.mp4'),status='可回套')
        self.z=flow.Item(180,'bad.mp4',status='需核对')

    def test_cost_only_new_and_selected(self):
        rows,quote=atelier.scope_estimate(self.main)
        self.assertEqual(rows,[self.pending])
        self.assertEqual(quote,(35.3,35,0,0))
        self.main.preset='high'
        self.assertEqual(atelier.scope_estimate(self.main)[1][1],70)
        self.pending.obj['blocked']=True
        self.assertEqual(atelier.scope_estimate(self.main)[1][1],0)

    def test_selection_does_not_expand(self):
        self.main.only_pending=False
        with patch.object(atelier,'set_picks') as picks:
            atelier.select_raw(self.main)
            picks.assert_called_once_with(self.main,{180},True)
            self.main.episode_picks.clear()
            atelier.select_raw(self.main)
            self.assertEqual(picks.call_args.args[1],{180,189})

    def test_home_skips_repeated_selector(self):
        self.main.refresh_draft_names=MagicMock()
        with patch.object(queue_ui,'active',return_value=False), patch.object(queue_ui,'scan_selected') as scan:
            queue_ui.smart(self.main,{180},auto=False,only_pending=True)
            scan.assert_called_once_with(self.main,{180},'low',auto=False,only_pending=True)

    def test_pending_only_excludes_hd_and_unrelated(self):
        with patch.object(flow,'inventory',return_value=[self.x,self.y,self.z]) as inv,patch.object(queue_ui,'Select') as picker,patch.object(queue_ui.ui,'Gate') as login:
            picker.return_value.exec.return_value=0
            queue_ui.scan_selected(self.main,{180},'low',auto=True,only_pending=True)
            self.assertEqual(inv.call_args.args[2],[self.pending,self.hd])
            picker.assert_called_once_with(self.main,[self.x],True)
            login.assert_not_called()

    def test_check_all_skips_unresolved(self):
        parent=QWidget()
        dlg=queue_ui.Select(parent,[self.x,self.y,self.z],False)
        self.assertFalse(dlg.picked)
        dlg.all_btn.click()
        self.assertEqual(dlg.picked,[self.x,self.y])
        dlg.choose('待超分')
        self.assertEqual(dlg.picked,[self.x])
        dlg.choose('可回套')
        self.assertEqual(dlg.picked,[self.y])
        dlg.choose(None)
        self.assertFalse(dlg.ok.isEnabled())
        dlg.reject()

    def test_no_replace_without_final_confirmation(self):
        parent=QWidget()
        for intent in (True,False):
            def inspect(bill):
                self.assertEqual(bill.auto.isChecked(),intent)
                self.assertEqual(bill.path.isHidden(),not intent)
                if intent:self.assertIn('o.mp4',bill.path.toPlainText())
                return 0
            with patch.object(queue_ui.Bill,'exec',inspect),patch.object(queue_ui,'launch') as launch:
                self.assertFalse(queue_ui.review(parent,[self.y],None,'low',{},auto=intent))
                launch.assert_not_called()
        parent.deleteLater()
