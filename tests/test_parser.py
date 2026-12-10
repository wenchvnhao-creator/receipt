"""C7 parser 测试：三种时间戳格式、缺年份即拒绝、续行与未知说话人不猜。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core.parser import UNKNOWN_SPEAKER, ParseError, parse_messages, extract_object


class FormatTests(unittest.TestCase):
    def test_bracketed_iso_with_seconds(self):
        messages = parse_messages("[2026-12-09 10:02:11] 客户：条目顺序错了")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].at, "2026-12-09T10:02:11+08:00")
        self.assertEqual(messages[0].speaker, "客户")
        self.assertEqual(messages[0].text, "条目顺序错了")

    def test_plain_iso_date(self):
        messages = parse_messages("2026-12-09 10:02 客户：x")
        self.assertEqual(messages[0].at, "2026-12-09T10:02:00+08:00")

    def test_chinese_date(self):
        messages = parse_messages("2026年12月9日 10:05 运维：收到")
        self.assertEqual(messages[0].at, "2026-12-09T10:05:00+08:00")
        self.assertEqual(messages[0].speaker, "运维")

    def test_month_day_with_assumed_year(self):
        messages = parse_messages("12-09 10:20 客服：已处理", assume_year=2026)
        self.assertEqual(messages[0].at, "2026-12-09T10:20:00+08:00")

    def test_month_day_without_year_is_refused(self):
        with self.assertRaises(ParseError) as ctx:
            parse_messages("12-09 10:20 客服：已处理")
        self.assertIn("没有年份", str(ctx.exception))

    def test_invalid_date_is_refused(self):
        with self.assertRaises(ParseError) as ctx:
            parse_messages("2026-02-30 10:00 客户：x")
        self.assertIn("不合法", str(ctx.exception))

    def test_tz_suffix_is_honored(self):
        messages = parse_messages("[2026-12-09T10:02:00Z] 客户：x")
        self.assertEqual(messages[0].at, "2026-12-09T10:02:00+00:00")

    def test_custom_offset(self):
        messages = parse_messages("2026-12-09 10:02 客户：x", tz_offset="+00:00")
        self.assertEqual(messages[0].at, "2026-12-09T10:02:00+00:00")


class StructureTests(unittest.TestCase):
    def test_continuation_lines_join_previous_message(self):
        text = "2026-12-09 10:02 客户：条目顺序错了\n补充：是第 2 段和第 3 段\n2026-12-09 10:05 运维：收到"
        messages = parse_messages(text)
        self.assertEqual(len(messages), 2)
        self.assertIn("补充：是第 2 段和第 3 段", messages[0].text)
        self.assertEqual(messages[0].line, 1)

    def test_stray_line_before_first_message_is_refused(self):
        with self.assertRaises(ParseError) as ctx:
            parse_messages("没有时间戳的一行\n2026-12-09 10:00 客户：x")
        self.assertIn("第 1 行", str(ctx.exception))

    def test_unknown_speaker_is_not_guessed(self):
        messages = parse_messages("2026-12-09 10:02 条目顺序错了")
        self.assertEqual(messages[0].speaker, UNKNOWN_SPEAKER)
        self.assertEqual(messages[0].text, "条目顺序错了")

    def test_colon_inside_text_is_kept(self):
        messages = parse_messages("2026-12-09 10:02 客户：注意：明天停机")
        self.assertEqual(messages[0].speaker, "客户")
        self.assertEqual(messages[0].text, "注意：明天停机")

    def test_blank_input(self):
        self.assertEqual(parse_messages(""), [])
        self.assertEqual(parse_messages("\n\n  \n"), [])

    def test_non_text_input(self):
        with self.assertRaises(ParseError):
            parse_messages(None)  # type: ignore[arg-type]

    def test_indexes_are_sequential(self):
        messages = parse_messages("2026-12-09 10:02 a：1\n2026-12-09 10:03 b：2")
        self.assertEqual([message.index for message in messages], [1, 2])


class ObjectExtractionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_extract_exam_number(self):
        self.assertEqual(extract_object(self.cfg, "记录号 REC-0001 需要改"), "REC-0001")

    def test_extract_with_colon(self):
        self.assertEqual(extract_object(self.cfg, "记录号：REC-0001"), "REC-0001")

    def test_no_object_returns_empty(self):
        self.assertEqual(extract_object(self.cfg, "麻烦看一下条目"), "")

    def test_cleaning_config_uses_ticket_number(self):
        cfg = support.cleaning_cfg()
        self.assertEqual(extract_object(cfg, "工单号 S-778 改约"), "S-778")


if __name__ == "__main__":
    unittest.main()
