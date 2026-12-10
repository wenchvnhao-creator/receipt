"""C9 sla 测试：时长必须由原始时间戳算，阈值边界与"未见首响"都要说清楚。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import classifier, sla
from receipt_kit.core.parser import parse_messages
from receipt_kit.core.sla import SlaError

CHAT = (
    "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下（记录号 REC-0001）\n"
    "2026-12-09 10:05 运维：收到，马上处理\n"
    "2026-12-09 10:30 运维：已处理完\n"
)


class MinutesTests(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(
            sla.minutes_between("2026-12-09T10:00:00+08:00", "2026-12-09T10:10:00+08:00"), 10
        )

    def test_rounding(self):
        self.assertEqual(
            sla.minutes_between("2026-12-09T10:00:00+08:00", "2026-12-09T10:00:31+08:00"), 1
        )

    def test_missing_side(self):
        self.assertIsNone(sla.minutes_between("", "2026-12-09T10:00:00+08:00"))

    def test_naive_timestamp_is_refused(self):
        with self.assertRaises(SlaError):
            sla.minutes_between("2026-12-09T10:00:00", "2026-12-09T10:10:00+08:00")

    def test_bad_timestamp_is_refused(self):
        with self.assertRaises(SlaError):
            sla.minutes_between("昨天", "2026-12-09T10:10:00+08:00")


class VerdictTests(unittest.TestCase):
    def test_exactly_threshold_is_met(self):
        self.assertEqual(sla.verdict_for(10, 10), sla.VERDICT_MET)

    def test_over_threshold_is_missed(self):
        self.assertEqual(sla.verdict_for(11, 10), sla.VERDICT_MISSED)

    def test_no_reply(self):
        self.assertEqual(sla.verdict_for(None, 10), sla.VERDICT_NO_REPLY)


class RecomputeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_met(self):
        metrics = sla.recompute(self.cfg, "2026-12-09T10:02:00+08:00", "2026-12-09T10:05:00+08:00")
        self.assertEqual(metrics.reply_minutes, 3)
        self.assertEqual(metrics.verdict, sla.VERDICT_MET)
        self.assertIn("达标", metrics.describe())

    def test_missed(self):
        metrics = sla.recompute(self.cfg, "2026-12-09T10:02:00+08:00", "2026-12-09T10:20:00+08:00")
        self.assertEqual(metrics.verdict, sla.VERDICT_MISSED)

    def test_no_reply(self):
        metrics = sla.recompute(self.cfg, "2026-12-09T10:02:00+08:00")
        self.assertEqual(metrics.verdict, sla.VERDICT_NO_REPLY)
        self.assertIsNone(metrics.reply_minutes)

    def test_total_minutes_with_closed_at(self):
        metrics = sla.recompute(
            self.cfg,
            "2026-12-09T10:02:00+08:00",
            "2026-12-09T10:05:00+08:00",
            "2026-12-09T10:30:00+08:00",
        )
        self.assertEqual(metrics.total_minutes, 28)
        self.assertIn("闭环", metrics.describe())

    def test_missing_asked_is_refused(self):
        with self.assertRaises(SlaError):
            sla.recompute(self.cfg, "")

    def test_threshold_comes_from_config(self):
        cleaning = support.cleaning_cfg()
        metrics = sla.recompute(cleaning, "2026-12-09T10:00:00+08:00", "2026-12-09T10:20:00+08:00")
        self.assertEqual(metrics.threshold_minutes, 30)
        self.assertEqual(metrics.verdict, sla.VERDICT_MET)


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_first_customer_then_our_reply(self):
        metrics = sla.conversation_sla(self.cfg, parse_messages(CHAT))
        self.assertEqual(metrics.asked_at, "2026-12-09T10:02:00+08:00")
        self.assertEqual(metrics.replied_at, "2026-12-09T10:05:00+08:00")
        self.assertEqual(metrics.reply_minutes, 3)

    def test_our_message_first_is_not_a_question(self):
        chat = (
            "2026-12-09 09:58 运维：系统巡检完成\n"
            "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下\n"
            "2026-12-09 10:40 客服：已处理\n"
        )
        metrics = sla.conversation_sla(self.cfg, parse_messages(chat))
        self.assertEqual(metrics.asked_at, "2026-12-09T10:02:00+08:00")
        self.assertEqual(metrics.reply_minutes, 38)

    def test_no_customer_message(self):
        chat = "2026-12-09 10:00 运维：巡检完成"
        metrics = sla.conversation_sla(self.cfg, parse_messages(chat))
        self.assertEqual(metrics.verdict, sla.VERDICT_UNKNOWN)
        self.assertIn("无法判定", metrics.describe())

    def test_draft_sla_uses_reply_after_the_draft(self):
        messages = parse_messages(CHAT)
        drafts, _ = classifier.draft_messages(self.cfg, messages)
        metrics = sla.draft_sla(self.cfg, messages, drafts[0])
        self.assertEqual(metrics.reply_minutes, 3)
        self.assertEqual(metrics.verdict, sla.VERDICT_MET)

    def test_draft_sla_ignores_replies_before_the_draft(self):
        chat = (
            "2026-12-09 09:00 运维：早上好\n"
            "2026-12-09 10:00 客户：条目顺序错了，麻烦改一下\n"
            "2026-12-09 10:20 运维：收到\n"
        )
        messages = parse_messages(chat)
        drafts, _ = classifier.draft_messages(self.cfg, messages)
        metrics = sla.draft_sla(self.cfg, messages, drafts[0])
        self.assertEqual(metrics.reply_minutes, 20)


if __name__ == "__main__":
    unittest.main()
