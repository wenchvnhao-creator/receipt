"""C8 classifier 测试：没有原话不建档、拿不准记 other、我方发言不成单。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core.classifier import classify_message, draft_messages
from receipt_kit.core.parser import parse_messages


def make_messages(text, **kwargs):
    return parse_messages(text, **kwargs)


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_keyword_maps_to_kind(self):
        message = make_messages("2026-12-09 10:02 客户：条目顺序错了，麻烦改一下")[0]
        draft, reason = classify_message(self.cfg, message)
        self.assertIsNotNone(draft)
        self.assertEqual(draft.kind, "data-change")
        self.assertEqual(reason, "")

    def test_incident_keywords(self):
        message = make_messages("2026-12-09 10:02 客户：登录不了，一直报错")[0]
        draft, _ = classify_message(self.cfg, message)
        self.assertEqual(draft.kind, "incident")

    def test_first_matching_rule_wins(self):
        message = make_messages("2026-12-09 10:02 客户：条目打不开，麻烦改一下")[0]
        draft, _ = classify_message(self.cfg, message)
        self.assertEqual(draft.kind, "data-change")

    def test_ours_is_not_a_ticket_source(self):
        message = make_messages("2026-12-09 10:02 运维：收到，马上处理")[0]
        draft, reason = classify_message(self.cfg, message)
        self.assertIsNone(draft)
        self.assertIn("我方发言", reason)

    def test_empty_text_is_refused(self):
        message = make_messages("2026-12-09 10:02 客户：")[0]
        draft, reason = classify_message(self.cfg, message)
        self.assertIsNone(draft)
        self.assertIn("宁缺勿造", reason)

    def test_unknown_kind_with_object_falls_back_to_other(self):
        message = make_messages("2026-12-09 10:02 客户：记录号 REC-0009 的事你看下")[0]
        draft, _ = classify_message(self.cfg, message)
        self.assertEqual(draft.kind, "other")
        self.assertEqual(draft.object_id, "REC-0009")

    def test_unknown_kind_without_object_is_skipped(self):
        message = make_messages("2026-12-09 10:02 客户：谢谢")[0]
        draft, reason = classify_message(self.cfg, message)
        self.assertIsNone(draft)
        self.assertIn("不猜", reason)

    def test_object_id_is_extracted(self):
        message = make_messages("2026-12-09 10:02 客户：记录号 REC-0001 条目要换")[0]
        draft, _ = classify_message(self.cfg, message)
        self.assertEqual(draft.object_id, "REC-0001")

    def test_original_text_is_verbatim(self):
        text = "记录 A 的条目顺序错了，麻烦改一下（记录号 REC-0001）"
        message = make_messages(f"2026-12-09 10:02 客户：{text}")[0]
        draft, _ = classify_message(self.cfg, message)
        self.assertEqual(draft.original_text, text)
        self.assertEqual(draft.asked_at, "2026-12-09T10:02:00+08:00")

    def test_batch_keeps_skipped_reasons(self):
        messages = make_messages(
            "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下\n"
            "2026-12-09 10:03 运维：收到\n"
            "2026-12-09 10:04 客户：谢谢"
        )
        drafts, skipped = draft_messages(self.cfg, messages)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(len(skipped), 2)
        self.assertTrue(all(item.reason for item in skipped))


class ConfigDrivenTests(unittest.TestCase):
    def test_cleaning_rules(self):
        cfg = support.cleaning_cfg()
        messages = make_messages("2026-12-09 10:02 客户：油烟机太脏了，要深度保洁（工单号 S-778）")
        drafts, _ = draft_messages(cfg, messages)
        self.assertEqual(drafts[0].kind, "deep-clean")
        self.assertEqual(drafts[0].object_id, "S-778")

    def test_same_text_different_industry(self):
        default = support.default_cfg()
        cleaning = support.cleaning_cfg()
        text = "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下"
        default_draft, _ = draft_messages(default, make_messages(text))
        cleaning_drafts, cleaning_skipped = draft_messages(cleaning, make_messages(text))
        self.assertEqual(default_draft[0].kind, "data-change")
        self.assertEqual(cleaning_drafts, [])
        self.assertIn("不猜", cleaning_skipped[0].reason)


if __name__ == "__main__":
    unittest.main()
