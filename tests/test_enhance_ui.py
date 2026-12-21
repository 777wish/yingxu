"""Offline checks for visible login feedback. Never read real verification data."""
import os,threading,time,unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QWidget,QDialog
from PySide6.QtCore import Qt
from enhance_ui import Gate
import dreama_c as c

class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.parent=QWidget()
    def setUp(self):
        self.identity={"userId":71,"userName":"演示用户","teamId":17,"teamName":"测试团队"}
        self.saved=self.start_patch("dreama_c.Ticket.save")
        self.cached=self.start_patch("dreama_c.Ticket.load",return_value=None)
        self.start_patch("dreama_c.cli",return_value=self.identity)
        self.req=self.start_patch("dreama_c.request",return_value=self.identity)
        self.noupload=self.start_patch("dreama_c.upload",side_effect=AssertionError("unexpected upload"))
        self.field="local-test-only-2026"
    def start_patch(self,*a,**kw):
        p=patch(*a,**kw)
        self.addCleanup(p.stop)
        return p.start()
    def gate(self):
        g=Gate(self.parent)
        g.setAttribute(Qt.WA_DontShowOnScreen)
        g.show()
        self.app.processEvents()
        self.addCleanup(g.deleteLater)
        self.addCleanup(g.close)
        return g
    def wait(self,g):
        for _ in range(300):
            self.app.processEvents()
            if not g.busy:return
            time.sleep(.01)
        self.fail("dialog did not report a result")
    def fire(self,g):
        g.field_token.setText(self.field)
        g.ok.click()
        self.wait(g)
        self.assertNotIn(self.field,g.info.text())
        self.noupload.assert_not_called()
    def test_click_feedback_success_persists(self):
        gate=self.gate()
        hold=threading.Event()
        self.req.side_effect=lambda *_: (hold.wait(2),self.identity)[1]
        gate.field_token.setText(self.field)
        gate.ok.click()
        self.assertTrue(gate.loader.isVisible())
        self.assertIn("正在验证",gate.head.text())
        self.assertFalse(gate.ok.isEnabled())
        gate.ok.click()
        hold.set()
        self.wait(gate)
        self.saved.assert_called_once()
        self.assertIn("验证成功",gate.head.text())
        self.assertIn("有效期至",gate.info.text())
        self.assertIn("演示用户",gate.info.text())
        self.assertTrue(gate.isVisible())
        self.assertEqual(gate.ok.text(),"进入视频超分")
        self.assertFalse(gate.loader.isVisible())
        gate.ok.click()
        self.assertEqual(gate.result(),QDialog.Accepted)
    def test_invalid_and_retry(self):
        g=self.gate()
        g.ok.click()
        self.assertIn("没有输入",g.head.text())
        self.req.assert_not_called()
        self.req.side_effect=c.Verify("令牌无效或已过期")
        self.fire(g)
        self.assertIn("验证失败",g.head.text())
        self.assertIn("过期",g.info.text())
        self.assertTrue(g.ok.isEnabled())
        self.saved.assert_not_called()
        self.req.side_effect=None
        self.fire(g)
        self.assertIn("验证成功",g.head.text())
    def test_web_login_after_validation(self):
        g=self.gate()
        self.start_patch("dreama_c.Service.connect",side_effect=c.WebNeeded("web"))
        self.start_patch("dreama_c.Service.login",return_value=None)
        self.fire(g)
        self.assertIn("验证成功",g.head.text())
        self.assertIn("登录官网",g.head.text())
        self.assertEqual(g.ok.text(),"登录剧梦官网")
        g.ok.click()
        self.wait(g)
        self.assertIn("已连接",g.head.text())
        self.saved.assert_called_once()
    def test_reconnect_does_not_renew(self):
        g=self.gate()
        self.start_patch("dreama_c.Service.connect",side_effect=[c.Network("超时"),None])
        self.fire(g)
        self.assertIn("验证成功",g.head.text())
        self.assertIn("连接失败",g.head.text())
        self.assertEqual(g.ok.text(),"重试连接")
        g.ok.click()
        self.wait(g)
        self.assertIn("已连接",g.head.text())
        self.saved.assert_called_once()
    def test_offline(self):
        g=self.gate()
        self.req.side_effect=c.Network("网络超时")
        self.fire(g)
        self.assertIn("暂时无法验证",g.head.text())
        self.assertIn("超时",g.info.text())
        self.saved.assert_not_called()
    def test_packaging_missing_tls_policy(self):
        # The failure precedes the first HTTP request, so don't reject the user's token.
        g=self.gate()
        import importlib
        transport=importlib.import_module("http.client")
        with patch.object(transport,"HTTPSConnection",side_effect=FileNotFoundError()):
            with self.assertRaises(c.Network) as raised:c.secure_connection(c.HOST,10)
        self.req.side_effect=raised.exception
        self.fire(g)
        self.assertIn("暂时无法验证",g.head.text())
        self.assertIn("证书文件",g.info.text())
        self.assertNotIn("路径已变化",g.info.text())
        self.saved.assert_not_called()
    def test_auto_from_existing_ticket(self):
        self.cached.return_value=c.Ticket(self.field,time.time()-200,c.identities(self.identity))
        g=self.gate()
        self.wait(g)
        self.assertEqual(g.result(),QDialog.Accepted)
        self.saved.assert_not_called()

if __name__=="__main__":unittest.main()
