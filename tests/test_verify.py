"""C5 verify 测试：用源敏感集合回扫产物，表格与正文分开算。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import redact, verify
from receipt_kit.core.errors import Refused

VALID_ID = "110101199001011237"
PHONE = "13800138000"


class RescanTests(unittest.TestCase):
    def setUp(self):
        self.sensitive = redact.collect_sensitive(
            f"示例甲 身份证 {VALID_ID} 电话 {PHONE}", ["示例甲"]
        )

    def test_clean_product_has_no_hits(self):
        product = "# 报告\n\n本期共处理 6262 条工单，记录整理协调 3 次。"
        self.assertEqual(verify.rescan(product, self.sensitive), [])

    def test_masked_product_is_clean(self):
        result = redact.redact_text(f"身份证 {VALID_ID} 电话 {PHONE}", names=["示例甲"])
        self.assertEqual(verify.rescan(result.text, self.sensitive), [])

    def test_leaked_id_is_found_in_body(self):
        product = "第一行\n\n第三行里有 身份证 110101199001011237 没脱"
        hits = verify.rescan(product, self.sensitive)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].kind, "id_card")
        self.assertEqual(hits[0].line, 3)
        self.assertEqual(hits[0].region, "正文")

    def test_leak_in_table_is_marked_as_table(self):
        product = "| 项目 | 值 |\n|---|---|\n| 电话 | 13800138000 |"
        hits = verify.rescan(product, self.sensitive)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].region, "表格")
        self.assertEqual(hits[0].line, 3)

    def test_whitespace_variants_are_detected(self):
        product = "身份证 110101 19900101 1237"
        hits = verify.rescan(product, self.sensitive)
        self.assertEqual(len(hits), 1)

    def test_name_leak_is_reported_with_masked_preview(self):
        product = "记录示例甲的成绩已更正"
        hits = verify.rescan(product, self.sensitive)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].kind, "name")
        self.assertNotIn("示例甲", hits[0].masked)

    def test_empty_sensitive_set(self):
        self.assertEqual(verify.rescan("任何正文", []), [])

    def test_plain_list_input(self):
        hits = verify.rescan("这里有 13800138000", [PHONE])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].kind, "custom")

    def test_short_values_are_skipped(self):
        hits = verify.rescan("abc", ["a"])
        self.assertEqual(hits, [])


class ReportTests(unittest.TestCase):
    def test_report_wording_when_clean(self):
        self.assertIn("命中 0", verify.report([]))

    def test_report_lists_hits(self):
        hits = verify.rescan("110101199001011237", [VALID_ID])
        text = verify.report(hits)
        self.assertIn("未通过", text)
        self.assertIn("第 1 行", text)

    def test_require_clean_raises_with_hits(self):
        hits = verify.rescan("110101199001011237", [VALID_ID])
        with self.assertRaises(Refused) as ctx:
            verify.require_clean(hits)
        self.assertIn("反向核查", str(ctx.exception))

    def test_require_clean_passes_when_empty(self):
        verify.require_clean([])


class PairTests(unittest.TestCase):
    def test_verify_pair_end_to_end(self):
        raw = f"示例甲 电话 {PHONE}"
        leaked = "| 联系人 | 电话 |\n|---|---|\n| 示例甲 | 13800138000 |"
        sensitive, hits = verify.verify_pair(raw, leaked, ["示例甲"])
        self.assertEqual(sensitive.count(), 2)
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(hit.region == "表格" for hit in hits))

    def test_verify_pair_clean(self):
        raw = f"示例甲 电话 {PHONE}"
        product = "联系人：对象A　电话：138****8000"
        _sensitive, hits = verify.verify_pair(raw, product, ["示例甲"])
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
