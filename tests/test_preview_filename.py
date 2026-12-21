"""Checks using a test-only crop of the local export title (6459388295)."""
import base64,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtGui import QImage
import jy_local_export as j

FIELD="iVBORw0KGgoAAAANSUhEUgAAAK8AAAAWCAIAAAA5NVufAAAACXBIWXMAAA9hAAAPYQGoP6dpAAACYklEQVRoge2aMZKrMAyGtSbHSIGaHGErN8o9aHwPp4jv4YZ7oMbVu4S5xw7MK2wMIZCZ9yiyM9FXpPiRJQb/kZUMX5fLZRiGYRjGcRzHEYTPQymllKqq6jQMw8/Pj/jgkxknVOoK774f4f2M46jECkJB3CDMqHffgPCLEDcIM6/dgKYNIYQQWoOzSq4IJSCE4GhvDbmVMi/Li/5NmfJsVBeO8MoN5FriRmutdePjpKIxDw8++hSiLT+ssb25GwQActcu5YC0FM3d9DZJtXO0pQAR3HJaco42Mz9VF46x7wY0pva32QWTeif25cnXiH1chCDWkTkCAHDHiDUAsC07FWNfPpc8K8A+l875tzKvqwsH2XdDjdgDtQ+tmVxLvHJIPgZSSIw9EqVDBGuoEaE09Dvccotha8GFEEJL3FjeVCaQCLnj7cyr6sJBdt2AWJdunVszOQe2efACW50bde7ebG2fNx/7HJm7+Q3uadfQtCY2WmvdMLXppFgrCXKhRa8nw6wzP1UXjrHrhhj70q25Y8RvYyh/FR0BmvZhcCvdu2zRLdaQW3vO6D0j1oBE04XoPdOVnhVIHeXaLQeC3cyL6sIR9k+KPsa0LQB0pRj/TPOa1pYh+kZbRuOm3xaGHg9/MiZtWZoBFzHLnp+kZyXNJ83maFgyv6gu/Ben3SvRN9aFEAAA2Or1OJljOrMKIZd7xiSw7VwIbiFFa6+hDSZX8RHgSSGDSFkBiL5pfL3OvFFdOMTX+Xx+9z0IvwX5L1KYETcIM0opMYSQETcIM6qqKjGEAABKqVNVVQAgb8l+MuUt2b8Kgv1mRu9/7wAAAABJRU5ErkJggg=="
class NumericPreviewTitle(unittest.TestCase):
    def setUp(self):
        self.q=QImage.fromData(base64.b64decode(FIELD))
        self.label='6459388295'
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/(self.label+'.mp4')
    def test_previous_ocr_dropped_digits(self):
        self.assertEqual(j.read_numeric_field(self.q),self.label)
    def test_short_name(self):
        for x in range(63,70):
            for y in range(7,15):self.q.setPixel(x,y,self.q.pixel(100,10))
        self.assertNotEqual(j.read_numeric_field(self.q),self.label)
    def test_unknown_suffix(self):
        self.q.setPixel(77,10,0xffffffff)
        self.assertIsNone(j.read_numeric_field(self.q))
    def test_extra_digit(self):
        for x in range(9,15):
            for y in range(7,15):self.q.setPixel(x+60,y,self.q.pixel(x,y))
        self.assertEqual(j.read_numeric_field(self.q),self.label+'6')
    def test_unexpected_layout(self):
        self.assertIsNone(j.read_numeric_field(self.q.scaledToWidth(250)))
        self.assertIsNone(j.digits(self.q))
        self.assertIsNone(j.digits(QImage()))
    def test_stale_read(self):
        with patch.object(j,'digits',return_value='6459388296'):
            with self.assertRaises(ValueError):j.confirm_target(self.q,self.path)
    def test_handle_collisions(self):
        with patch.object(j,'digits',return_value=self.label):
            j.confirm_target(self.q,self.path)
            self.path.with_suffix('.mov').write_bytes(b"existing mov")
            with self.assertRaises(ValueError):j.confirm_target(self.q,self.path)
            self.path.write_bytes(b"existing mp4")
            with self.assertRaises(ValueError):j.confirm_target(self.q,self.path)
            self.assertEqual(self.path.read_bytes(),b"existing mp4")
    def test_reject_short_match(self):
        with patch.object(j,'digits',return_value='593885'):
            with self.assertRaises(ValueError):j.confirm_target(self.q,self.path.with_name("593885.mp4"))
