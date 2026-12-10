"""事实源检索：关键词 / 执行人 / 工单 / 类型 / 时间 / 条数。"""

from __future__ import annotations

import json
import unittest

import support

from receipt_kit.report import search

EVENTS = [
    {
        "seq": 1, "at": "2026-12-01T10:00:00+08:00", "ticket": "T-1", "type": "opened",
        "by": "ops", "data": {"original_text": "migrate users table", "ticket_ref": "JIRA-7"},
    },
    {
        "seq": 2, "at": "2026-12-02T10:00:00+08:00", "ticket": "T-1", "type": "transitioned",
        "by": "ops", "from": "intake", "to": "precheck",
        "evidence": {"read_scope": "select id from users where status='old'"},
    },
    {
        "seq": 3, "at": "2026-12-03T10:00:00+08:00", "ticket": "T-2", "type": "note",
        "by": "carol", "note": "failed: timeout",
    },
]


class SearchTests(unittest.TestCase):
    def test_term_matches_json_payload(self):
        hits = search.search(EVENTS, term="users")
        self.assertEqual([hit.seq for hit in hits], [1, 2])
        self.assertIn("[JIRA-7]", hits[0].summary)

    def test_by_and_ticket_filters(self):
        self.assertEqual([hit.seq for hit in search.search(EVENTS, by="carol")], [3])
        self.assertEqual([hit.seq for hit in search.search(EVENTS, ticket="T-1")], [1, 2])
        # 外部工单号（opened 事件里的 ticket_ref）也要能按 --ticket 查到
        self.assertEqual([hit.seq for hit in search.search(EVENTS, ticket="JIRA-7")], [1])

    def test_kind_filter(self):
        hits = search.search(EVENTS, kind="note")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].kind, "note")

    def test_time_window(self):
        hits = search.search(EVENTS, since="2026-12-02T00:00:00+08:00", until="2026-12-03T23:59:00+08:00")
        self.assertEqual([hit.seq for hit in hits], [2, 3])
        self.assertEqual(search.search(EVENTS, until="2026-12-01T23:00:00+08:00")[0].seq, 1)

    def test_limit_keeps_latest(self):
        hits = search.search(EVENTS, limit=1)
        self.assertEqual([hit.seq for hit in hits], [3])

    def test_render_table_has_labels(self):
        table = search.render_table(search.search(EVENTS))
        self.assertIn("建档", table)
        self.assertIn("流转", table)
        self.assertIn("备注", table)
        self.assertIn("| 时间 | 工单 |", table)

    def test_as_dict_is_json_serializable(self):
        payload = [hit.as_dict() for hit in search.search(EVENTS, term="timeout")]
        self.assertEqual(json.loads(json.dumps(payload, ensure_ascii=False))[0]["ticket"], "T-2")


if __name__ == "__main__":
    unittest.main()
