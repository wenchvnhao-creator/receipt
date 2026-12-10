"""C6 provenance 测试：每个数字都能沿"事件 → 建档事件 → 原始消息"展开。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import provenance as prov


def opened(seq, ticket, at="2026-12-09T10:02:00+08:00", text="条目顺序错了", asked="2026-12-09T10:02:00+08:00"):
    return {
        "v": 1,
        "seq": seq,
        "type": "opened",
        "ticket": ticket,
        "at": at,
        "data": {"kind": "data-change", "source": "wechat", "original_text": text, "asked_at": asked},
    }


def transition(seq, ticket, at, to="precheck"):
    return {"v": 1, "seq": seq, "type": "transitioned", "ticket": ticket, "at": at, "from": "intake", "to": to}


class CitationTests(unittest.TestCase):
    def test_opened_citation_carries_original_message(self):
        event = opened(1, "T-1", text="记录条目顺序错了")
        citation = prov.cite(event)
        self.assertEqual(citation.ticket, "T-1")
        self.assertEqual(citation.original_at, "2026-12-09T10:02:00+08:00")
        self.assertIn("记录条目顺序错了", citation.excerpt)
        self.assertIn("建档", citation.describe())

    def test_transition_citation_points_back_to_opened(self):
        events = [opened(1, "T-1"), transition(2, "T-1", "2026-12-09T10:05:00+08:00")]
        chain = prov.chain_for_seq(events, 2)
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[0].seq, 2)
        self.assertEqual(chain[1].seq, 1)
        self.assertEqual(chain[0].original_at, "2026-12-09T10:02:00+08:00")

    def test_unknown_seq_returns_empty(self):
        self.assertEqual(prov.chain_for_seq([opened(1, "T-1")], 99), [])

    def test_excerpt_is_single_line_and_bounded(self):
        long_text = "第一行\n第二行 " + "x" * 200
        self.assertLessEqual(len(prov.excerpt(long_text, limit=60)), 60)
        self.assertNotIn("\n", prov.excerpt(long_text, limit=60))

    def test_citations_for_events(self):
        events = [opened(1, "T-1"), opened(2, "T-2", at="2026-12-09T11:00:00+08:00")]
        grouped = prov.index_events(events)
        citations = prov.citations_for_events(events, grouped)
        self.assertEqual([citation.seq for citation in citations], [1, 2])


class SmokeTests(unittest.TestCase):
    def test_healthy_store_passes(self):
        events = [opened(1, "T-1"), transition(2, "T-1", "2026-12-09T10:05:00+08:00")]
        self.assertEqual(prov.smoke_citations(events), [])

    def test_event_without_opened_is_reported(self):
        events = [transition(2, "T-1", "2026-12-09T10:05:00+08:00")]
        problems = prov.smoke_citations(events)
        self.assertTrue(problems)
        self.assertIn("没有建档事件", problems[0])

    def test_event_without_ticket_is_reported(self):
        problems = prov.smoke_citations([{"v": 1, "seq": 1, "type": "opened", "at": "x"}])
        self.assertTrue(problems)

    def test_opened_without_text_is_reported(self):
        event = opened(1, "T-1", text="")
        event["data"]["asked_at"] = ""
        problems = prov.smoke_citations([event])
        self.assertTrue(problems)


if __name__ == "__main__":
    unittest.main()
