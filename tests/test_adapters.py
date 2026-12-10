"""A1 adapters 测试：导出格式 → 统一聊天文本，且产出必须能被 parser 读懂。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.adapters import AdapterError, convert
from receipt_kit.core.parser import ParseError, parse_messages


class CsvTests(unittest.TestCase):
    CSV = (
        "时间,说话人,内容\n"
        '2026-12-09 10:02,客户,"条目顺序错了，麻烦改一下（记录号 REC-0001）"\n'
        "2026-12-09 10:05,运维,收到\n"
    )

    def test_chinese_headers(self):
        unified = convert(self.CSV, "csv")
        messages = parse_messages(unified)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].speaker, "客户")
        self.assertIn("条目顺序错了", messages[0].text)

    def test_english_headers(self):
        csv_text = (
            "time,speaker,text\n"
            "2026-12-09 10:02,客户,条目顺序错了\n"
        )
        messages = parse_messages(convert(csv_text, "csv"))
        self.assertEqual(messages[0].speaker, "客户")

    def test_quoted_comma_is_kept(self):
        csv_text = 'time,speaker,text\n2026-12-09 10:02,客户,"条目 2,3 段顺序错了"\n'
        messages = parse_messages(convert(csv_text, "csv"))
        self.assertIn("2,3", messages[0].text)

    def test_missing_column_is_reported(self):
        with self.assertRaises(AdapterError) as ctx:
            convert("time,text\n2026-12-09 10:02,x\n", "csv")
        self.assertIn("缺少说话人列", str(ctx.exception))

    def test_empty_csv_is_reported(self):
        with self.assertRaises(AdapterError):
            convert("time,speaker,text\n", "csv")

    def test_header_only_word(self):
        with self.assertRaises(AdapterError):
            convert("", "csv")


class JsonlTests(unittest.TestCase):
    JSONL = (
        '{"at": "2026-12-09 10:02", "speaker": "客户", "text": "条目顺序错了"}\n'
        '{"time": "2026-12-09 10:05", "from": "运维", "content": "收到"}\n'
    )

    def test_alias_keys(self):
        messages = parse_messages(convert(self.JSONL, "jsonl"))
        self.assertEqual([message.speaker for message in messages], ["客户", "运维"])

    def test_bad_json_reports_line(self):
        good = '{"at": "2026-12-09 10:02", "speaker": "客户", "text": "条目顺序错了"}\n'
        with self.assertRaises(AdapterError) as ctx:
            convert(good + "{oops}\n", "jsonl")
        self.assertIn("第 2 行", str(ctx.exception))

    def test_missing_key_reports_line(self):
        with self.assertRaises(AdapterError) as ctx:
            convert('{"speaker": "a", "text": "b"}\n', "jsonl")
        self.assertIn("第 1 行", str(ctx.exception))

    def test_non_object_line(self):
        with self.assertRaises(AdapterError):
            convert('["not", "object"]\n', "jsonl")


class GuardTests(unittest.TestCase):
    def test_unknown_format(self):
        with self.assertRaises(AdapterError) as ctx:
            convert("x", "xml")
        self.assertIn("未知导出格式", str(ctx.exception))

    def test_month_day_without_year_is_rejected(self):
        csv_text = "time,speaker,text\n12-09 10:02,客户,条目顺序错了\n"
        with self.assertRaises(ParseError):
            convert(csv_text, "csv")

    def test_month_day_with_year_passes(self):
        csv_text = "time,speaker,text\n12-09 10:02,客户,条目顺序错了\n"
        unified = convert(csv_text, "csv", assume_year=2026)
        self.assertIn("2026-12-09T10:02:00+08:00", unified)
        messages = parse_messages(unified)  # 产物自包含，不再需要 --year
        self.assertEqual(messages[0].at, "2026-12-09T10:02:00+08:00")

    def test_output_is_parseable_by_parser(self):
        unified = convert(CsvTests.CSV, "csv")
        self.assertEqual(len(parse_messages(unified)), 2)


if __name__ == "__main__":
    unittest.main()
