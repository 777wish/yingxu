"""Cloud admission, editable limits, and at-most-once offline queue tests."""
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
import dreama_c as c, queue_ui as ui, workflows as flow, test_workbench as tf

def quiet(*a):pass

class Admission(unittest.TestCase):
    def setUp(self):
        self.f=f=tf.TestFlow();self.addCleanup(f.doCleanups);f.setUp()
        self.book=f.q
        self.book.refresh_one=lambda *args:None
        self.items=[f.sample(i) for i in range(45)]
        self.run=flow.Run(self.items,self.book,'low',450)
    def test_all_45_before_first_completion(self):
        for _ in range(45):self.run.pump(quiet)
        self.assertEqual(self.run.in_flight(),45)
        self.assertEqual(self.run.reserved,450)
        self.assertEqual(len(set(self.book.sent)),45)
        self.assertEqual(len(self.book.sent),45)
    def test_limit_changed_while_running(self):
        self.run.set_limit(8)
        self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),8)
        self.run.set_limit(3)
        self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),8)
        self.run.set_limit(19)
        self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),19)
        self.run.set_limit(0)
        self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),45)
    def test_fill_only_freed_slots(self):
        self.run.set_limit(9)
        self.run.cycle(quiet)
        self.items[0].status='已保存'
        self.items[1].status='已保存'
        self.run.cycle(quiet)
        self.assertEqual(self.run.in_flight(),9)
        self.assertEqual(len(self.book.sent),11)
    def test_hold_before_charge_then_resume(self):
        for exc in (c.QueueFull('full'),c.Network('wait')):
            with patch.object(self.book,'submit',side_effect=exc):
                self.run.pump(quiet)
            self.assertTrue(self.run.wait_reason)
            self.assertEqual(self.items[0].status,'待提交')
            self.assertFalse(self.run.reserved)
        self.run.pump(quiet)
        self.assertFalse(self.run.wait_reason)
        self.assertEqual(self.run.reserved,10)
        self.assertEqual(len(self.book.sent),1)
    def test_limit_reduced_during_upload(self):
        self.run.pump(quiet)
        def hold(*args,precharge=None):
            self.run.set_limit(1)
            precharge()
            raise AssertionError('should not charge')
        with patch.object(self.book,'submit',side_effect=hold):
            self.run.pump(quiet)
        self.assertEqual(self.run.reserved,10)
        self.assertEqual(self.items[1].status,'待提交')
        self.run.set_limit(2)
        self.run.pump(quiet)
        self.assertEqual(len(self.book.sent),2)
    def test_server_lane_and_overrides(self):
        lo=c.TYPE+'-leisure';hi=c.TYPE+'-priority'
        data={'counts':{lo:48,hi:0,c.TYPE_A:6},'limits':{lo:50,hi:100,c.TYPE_A:6}}
        self.assertEqual(c.queue_room(data,'low'),2)
        self.assertEqual(c.queue_room(data,'high'),100)
        self.assertEqual(c.queue_room(data,'a2k'),0)
        data['remaining']={lo:1}
        self.assertEqual(c.queue_room(data,'low'),1)
        self.assertEqual(c.queue_room({c.TYPE_A:200},'a1k'),0)
        with self.assertRaises(c.Issue):c.queue_room({lo:'bad'},'low')
    def test_unknown_receipt_never_sends_again(self):
        submit=self.book.submit
        def uncertain(*args,**kw):
            submit(*args,**kw)
            self.book.history[-1].update(state='待确认',task='')
            raise c.Network('response lost')
        with patch.object(self.book,'submit',side_effect=uncertain):self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),1)
        self.assertEqual(self.items[0].status,'跟踪原任务')
        self.run.cycle(quiet)
        self.assertEqual(len(self.book.sent),45)
        self.assertEqual(len(set(self.book.sent)),45)
    def test_ui_auto_and_custom(self):
        app=QApplication.instance() or QApplication([])
        values=[]
        control=ui.Submission(0,values.append)
        self.assertEqual(control.value(),0)
        control.policy.setCurrentIndex(1);control.limit.setValue(28)
        self.assertFalse(values)
        control.apply.click()
        self.assertEqual(values,[28])
        control.policy.setCurrentIndex(0);control.apply.click()
        self.assertEqual(values,[28,0])
        control.deleteLater()
