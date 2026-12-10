"""docx 渲染测试：标准库生成、XML 合法、与 Markdown 同源、敏感内容不落地。"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

import support
from receipt_kit.report import docx, render

PHONE = "13800138000"


def events(text="记录 A 条目顺序错了，电话 " + PHONE):
    return [
        {
            "v": 1,
            "seq": 1,
            "type": "opened",
            "ticket": "T-1",
            "at": "2026-12-09T10:02:00+08:00",
            "data": {
                "kind": "data-change",
                "source": "wechat",
                "original_text": text,
                "asked_at": "2026-12-09T10:02:00+08:00",
                "replied_at": "2026-12-09T10:05:00+08:00",
            },
        },
        {
            "v": 1,
            "seq": 2,
            "type": "transitioned",
            "ticket": "T-1",
            "at": "2026-12-09T10:30:00+08:00",
            "from": "ledgered",
            "to": "closed",
        },
    ]


class DocxTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.model = render.build_model(
            self.cfg, events(), month="2026-12", generated_at="2026-12-09T12:00:00+08:00"
        )
        self.payload = docx.build_docx(self.model)

    def test_parts(self):
        with zipfile.ZipFile(io.BytesIO(self.payload)) as archive:
            names = archive.namelist()
        self.assertIn("[Content_Types].xml", names)
        self.assertIn("_rels/.rels", names)
        self.assertIn("word/document.xml", names)

    def test_zip_is_intact(self):
        with zipfile.ZipFile(io.BytesIO(self.payload)) as archive:
            self.assertIsNone(archive.testzip())

    def test_xml_is_well_formed(self):
        with zipfile.ZipFile(io.BytesIO(self.payload)) as archive:
            xml = archive.read("word/document.xml")
        ET.fromstring(xml)  # 抛异常即失败

    def test_text_contains_title_and_metrics(self):
        text = docx.extract_text(self.payload)
        self.assertIn(self.model.title, text)
        self.assertIn("一、概览", text)
        self.assertIn("二、工单明细", text)
        self.assertIn("四、数字出处", text)
        for metric in self.model.metrics:
            self.assertIn(metric.label, text)

    def test_numbers_match_markdown_view(self):
        markdown = render.render_markdown(self.model)
        text = docx.extract_text(self.payload)
        for metric in self.model.metrics:
            self.assertIn(metric.display(), text, metric.key)
            self.assertIn(metric.display(), markdown, metric.key)

    def test_masked_pii_not_written(self):
        text = docx.extract_text(self.payload)
        self.assertNotIn(PHONE, text)
        self.assertIn("138****8000", text)

    def test_special_characters_are_escaped_and_restored(self):
        tricky = '引用 <b>&"quoted"</b> 以及 \x07 控制符'
        model = render.build_model(support.default_cfg(), events(tricky), generated_at="x")
        payload = docx.build_docx(model)
        text = docx.extract_text(payload)
        self.assertIn("<b>&\"quoted\"</b>", text)

    def test_deterministic_output(self):
        self.assertEqual(docx.build_docx(self.model), docx.build_docx(self.model))

    def test_bad_bytes_raise(self):
        with self.assertRaises(docx.DocxError):
            docx.extract_text(b"not a zip file")

    def test_write_docx(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "月报.docx")
            size = docx.write_docx(path, self.model)
            self.assertTrue(os.path.exists(path))
            self.assertEqual(os.path.getsize(path), size)


if __name__ == "__main__":
    unittest.main()
