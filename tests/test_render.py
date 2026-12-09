"""C10 render 测试：多视图同源、数字带出处、摘录先脱敏、月份可筛。"""

from __future__ import annotations

import json
import unittest

import support
from receipt_kit.report import render

PHONE = "13800138000"
ID_CARD = "110101199001011237"


def opened(seq, ticket, at, text, asked, replied="", kind="data-change"):
    return {
        "v": 1,
        "seq": seq,
        "type": "opened",
        "ticket": ticket,
        "at": at,
        "data": {
            "kind": kind,
            "source": "wechat",
            "original_text": text,
            "asked_at": asked,
            "replied_at": replied,
        },
    }


def closed(seq, ticket, at):
    return {
        "v": 1,
        "seq": seq,
        "type": "transitioned",
        "ticket": ticket,
        "at": at,
        "from": "ledgered",
        "to": "closed",
    }


def sample_events():
    return [
        opened(
            1,
            "T-1",
            "2026-12-09T10:02:00+08:00",
            f"考生甲视频顺序错了，电话 {PHONE}",
            "2026-12-09T10:02:00+08:00",
            "2026-12-09T10:05:00+08:00",
        ),
        closed(2, "T-1", "2026-12-09T10:30:00+08:00"),
        opened(
            3,
            "T-2",
            "2026-11-30T09:00:00+08:00",
            f"准考证号 KD-0002，身份证 {ID_CARD} 要更正",
            "2026-11-30T09:00:00+08:00",
            "2026-11-30T09:20:00+08:00",
        ),
    ]


def metric_map(model):
    return {metric.key: metric for metric in model.metrics}


class BuildModelTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.events = sample_events()
        self.model = render.build_model(self.cfg, self.events, generated_at="2026-12-09T12:00:00+08:00")

    def test_counts(self):
        metrics = metric_map(self.model)
        self.assertEqual(metrics["total"].value, 2)
        self.assertEqual(metrics["closed"].value, 1)
        self.assertEqual(metrics["kind:data-change"].value, 2)

    def test_sla_buckets(self):
        metrics = metric_map(self.model)
        self.assertEqual(metrics["sla:met"].value, 1)
        self.assertEqual(metrics["sla:missed"].value, 1)
        self.assertEqual(metrics["sla:no-reply"].value, 0)
        self.assertEqual(metrics["sla:average"].value, 11.5)

    def test_every_nonzero_metric_has_citations(self):
        for metric in self.model.metrics:
            if metric.value:
                self.assertTrue(metric.citations, f"{metric.key} 缺引用")

    def test_zero_metric_has_no_citations(self):
        metrics = metric_map(self.model)
        self.assertEqual(metrics["sla:no-reply"].citations, ())

    def test_closed_metric_points_to_closed_event(self):
        metrics = metric_map(self.model)
        self.assertEqual(metrics["closed"].citations[0].seq, 2)
        self.assertEqual(metrics["closed"].citations[0].original_at, "2026-12-09T10:02:00+08:00")

    def test_ticket_rows(self):
        rows = {row.ticket: row for row in self.model.tickets}
        self.assertEqual(rows["T-1"].reply_minutes, 3)
        self.assertEqual(rows["T-1"].verdict_label, "达标")
        self.assertEqual(rows["T-2"].verdict_label, "超时")
        self.assertEqual(rows["T-1"].closed_at, "2026-12-09T10:30:00+08:00")


class MaskingTests(unittest.TestCase):
    def test_excerpts_are_masked(self):
        cfg = support.default_cfg()
        model = render.build_model(cfg, sample_events(), generated_at="x")
        payload = render.render_json(model)
        self.assertNotIn(PHONE, payload)
        self.assertNotIn(ID_CARD, payload)

    def test_markdown_has_no_phone(self):
        cfg = support.default_cfg()
        model = render.build_model(cfg, sample_events(), generated_at="x")
        markdown = render.render_markdown(model)
        self.assertNotIn(PHONE, markdown)
        self.assertNotIn(ID_CARD, markdown)


class ViewConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.model = render.build_model(
            self.cfg, sample_events(), generated_at="2026-12-09T12:00:00+08:00"
        )

    def test_markdown_and_text_agree_on_numbers(self):
        markdown = render.render_markdown(self.model)
        text = render.render_text(self.model)
        for metric in self.model.metrics:
            self.assertIn(metric.display(), markdown, metric.key)
            self.assertIn(f"{metric.label}：{metric.display()}", text, metric.key)

    def test_json_matches_model(self):
        payload = json.loads(render.render_json(self.model))
        self.assertEqual(payload["ticket_count"], self.model.ticket_count)
        self.assertEqual(
            [item["value"] for item in payload["metrics"]],
            [metric.value for metric in self.model.metrics],
        )

    def test_markdown_lists_provenance_appendix(self):
        markdown = render.render_markdown(self.model)
        self.assertIn("## 四、数字出处", markdown)
        self.assertIn("原始消息", markdown)
        self.assertIn("## 二、工单明细", markdown)

    def test_provenance_can_be_omitted(self):
        markdown = render.render_markdown(self.model, include_provenance=False)
        self.assertNotIn("数字出处", markdown)
        self.assertIn("## 二、工单明细", markdown)


class MonthFilterTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_month_filter_drops_other_months(self):
        model = render.build_model(self.cfg, sample_events(), month="2026-12", generated_at="x")
        self.assertEqual([row.ticket for row in model.tickets], ["T-1"])
        self.assertEqual(metric_map(model)["total"].value, 1)

    def test_period_label(self):
        model = render.build_model(self.cfg, sample_events(), month="2026-12", generated_at="x")
        self.assertEqual(model.period, "2026 年 12 月")
        self.assertIn("2026 年 12 月", render.render_markdown(model))


class EdgeTests(unittest.TestCase):
    def test_empty_events(self):
        cfg = support.default_cfg()
        model = render.build_model(cfg, [], generated_at="x")
        self.assertEqual(model.ticket_count, 0)
        self.assertEqual(metric_map(model)["total"].value, 0)
        self.assertIn("工单明细", render.render_markdown(model))

    def test_ticket_without_asked_at_is_unknown(self):
        cfg = support.default_cfg()
        event = opened(1, "T-9", "2026-12-09T10:00:00+08:00", "没有时间信息", "")
        model = render.build_model(cfg, [event], generated_at="x")
        row = model.tickets[0]
        self.assertEqual(row.verdict_label, "无法判定")
        self.assertIsNone(row.reply_minutes)


if __name__ == "__main__":
    unittest.main()
