"""C1 状态机测试：重点不是"能跑通"，而是"该拒绝时一定拒绝，且说清缺什么"。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import gate, schema
from receipt_kit.core.errors import Refused


def advance_to(events, cfg, upto, probe=support.always_exists):
    """把工单在内存里推进到 upto，返回事件列表。"""
    order = ["precheck", "backup", "ready", "executed", "verified", "ledgered", "closed"]
    steps = {
        "precheck": {
            "read_scope": "select id, seq from record where ticket='REC-0001'",
            "expected_hits": 0,
        },
        "backup": {"backup_path": "/tmp/synthetic-before-change.json"},
        "ready": {
            "change_plan": "交换两条记录的 seq",
            "rollback_plan": "改回原 seq 并用备份覆盖",
            "scope": "record-only",
        },
        "executed": {"executor": "ops", "executed_at": "2026-12-09T10:10:00+08:00"},
        "verified": {"verify_result": "回读 2 行，seq 已交换"},
        "ledgered": {"ledger_ref": "月报/2026-12/变更台账#L12"},
        "closed": {"result": "resolved"},
    }
    for target in order[: order.index(upto) + 1]:
        events = support.append_transition(events, cfg, target, steps[target], probe=probe)
    return events


class OpenTicketTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_missing_original_text_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            schema.open_ticket(self.cfg, "T-1", "data-change", "wechat", "   ")
        self.assertIn("没有原话不建档", str(ctx.exception))

    def test_unknown_kind_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            schema.open_ticket(self.cfg, "T-1", "magic", "wechat", support.SYNTHETIC_TEXT)
        self.assertIn("未知工单类型", str(ctx.exception))

    def test_unknown_source_is_refused(self):
        with self.assertRaises(Refused) as ctx:
            schema.open_ticket(self.cfg, "T-1", "data-change", "carrier-pigeon", support.SYNTHETIC_TEXT)
        self.assertIn("未知来源渠道", str(ctx.exception))

    def test_open_keeps_verbatim_text(self):
        event = support.opened(self.cfg)
        self.assertEqual(event["type"], "opened")
        self.assertEqual(event["data"]["kind"], "data-change")
        self.assertIn("记录 A", event["data"]["original_text"])


class StateMachineTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.events = [support.opened(self.cfg)]

    def test_intake_to_precheck_needs_evidence(self):
        with self.assertRaises(Refused) as ctx:
            support.append_transition(self.events, self.cfg, "precheck")
        message = str(ctx.exception)
        self.assertIn("read_scope", message)
        self.assertIn("expected_hits", message)

    def test_no_skipping(self):
        with self.assertRaises(Refused) as ctx:
            support.append_transition(self.events, self.cfg, "backup")
        self.assertIn("不可跳步", str(ctx.exception))

    def test_unknown_state_refused(self):
        with self.assertRaises(Refused) as ctx:
            support.append_transition(self.events, self.cfg, "done")
        self.assertIn("未知目标状态", str(ctx.exception))

    def test_scope_null_blocks_ready(self):
        events = advance_to(self.events, self.cfg, "backup")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(
                events,
                self.cfg,
                "ready",
                {"change_plan": "换 seq", "rollback_plan": "改回"},
            )
        self.assertIn("不许默认全改", str(ctx.exception))

    def test_unknown_scope_refused(self):
        events = advance_to(self.events, self.cfg, "backup")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(
                events,
                self.cfg,
                "ready",
                {"change_plan": "换 seq", "rollback_plan": "改回", "scope": "change-everything"},
            )
        self.assertIn("未知影响范围档位", str(ctx.exception))

    def test_backup_file_must_exist(self):
        events = advance_to(self.events, self.cfg, "backup")
        events = support.append_transition(
            events,
            self.cfg,
            "ready",
            {"change_plan": "换 seq", "rollback_plan": "改回", "scope": "record-only"},
            probe=support.always_exists,
        )
        with self.assertRaises(Refused) as ctx:
            support.append_transition(
                events,
                self.cfg,
                "executed",
                {"executor": "ops", "executed_at": "2026-12-09T10:10:00+08:00"},
                probe=support.never_exists,
            )
        self.assertIn("备份文件不存在", str(ctx.exception))
        self.assertIn("N6", str(ctx.exception))

    def test_executed_needs_executor_and_time(self):
        events = advance_to(self.events, self.cfg, "ready")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "executed")
        message = str(ctx.exception)
        self.assertIn("executor", message)
        self.assertIn("executed_at", message)

    def test_closed_needs_known_result(self):
        events = advance_to(self.events, self.cfg, "ledgered")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "closed", {"result": "whatever"})
        self.assertIn("未知处理结果", str(ctx.exception))

    def test_ledgered_needs_reference(self):
        events = advance_to(self.events, self.cfg, "verified")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "ledgered", {"ledger_ref": ""})
        self.assertIn("ledger_ref", str(ctx.exception))

    def test_full_chain_reaches_closed(self):
        events = advance_to(self.events, self.cfg, "closed")
        ticket = support.replay(events)
        self.assertEqual(ticket.status, "closed")
        self.assertTrue(ticket.closed)
        self.assertEqual([event["to"] for event in events if event["type"] == "transitioned"], [
            "precheck", "backup", "ready", "executed", "verified", "ledgered", "closed",
        ])

    def test_closed_cannot_advance(self):
        events = advance_to(self.events, self.cfg, "closed")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "closed")
        self.assertIn("主链已走完", str(ctx.exception))


class GateTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.events = [support.opened(self.cfg)]

    def _ready_with_gate(self):
        events = advance_to(self.events, self.cfg, "backup")
        return support.append_transition(
            events,
            self.cfg,
            "ready",
            {
                "change_plan": "换 seq",
                "rollback_plan": "改回",
                "scope": "record-only",
                "gates": ["data-write"],
            },
        )

    def test_pending_gate_blocks_execute(self):
        events = self._ready_with_gate()
        with self.assertRaises(Refused) as ctx:
            support.append_transition(
                events,
                self.cfg,
                "executed",
                {"executor": "ops", "executed_at": "2026-12-09T10:10:00+08:00"},
            )
        message = str(ctx.exception)
        self.assertIn("存在未批准的批准点", message)
        self.assertIn("生产数据写入", message)

    def test_can_only_enter_blocked(self):
        events = self._ready_with_gate()
        events = support.append_transition(events, self.cfg, "blocked")
        self.assertEqual(support.replay(events).status, "blocked")

    def test_blocked_cannot_jump_to_executed(self):
        events = self._ready_with_gate()
        events = support.append_transition(events, self.cfg, "blocked")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "executed")
        self.assertIn("只能回到", str(ctx.exception))

    def test_blocked_returns_to_ready_after_approval(self):
        events = self._ready_with_gate()
        events = support.append_transition(events, self.cfg, "blocked")
        ticket = support.replay(events)
        approval = support.normalize(
            gate.approval_event(self.cfg, ticket, "data-write", "王工", support.FIXED_AT),
            len(events) + 1,
        )
        events = events + [approval]
        events = support.append_transition(events, self.cfg, "ready")
        self.assertEqual(support.replay(events).status, "ready")
        events = support.append_transition(
            events,
            self.cfg,
            "executed",
            {"executor": "ops", "executed_at": "2026-12-09T10:10:00+08:00"},
        )
        self.assertEqual(support.replay(events).status, "executed")

    def test_blocked_requires_pending_gate(self):
        events = advance_to(self.events, self.cfg, "ready")
        with self.assertRaises(Refused) as ctx:
            support.append_transition(events, self.cfg, "blocked")
        self.assertIn("没有待批准的批准点", str(ctx.exception))


class ReplayTests(unittest.TestCase):
    def test_replay_rebuilds_state_and_gates(self):
        cfg = support.default_cfg()
        events = advance_to([support.opened(cfg)], cfg, "ready")
        ticket = support.replay(events)
        self.assertEqual(ticket.status, "ready")
        self.assertEqual(ticket.fields["scope"], "record-only")
        self.assertEqual(ticket.fields["expected_hits"], 0)

    def test_index_two_tickets(self):
        cfg = support.default_cfg()
        events = [support.opened(cfg, "T-0001"), support.opened(cfg, "T-0002")]
        tickets = schema.index(events)
        self.assertEqual(list(tickets), ["T-0001", "T-0002"])
        self.assertEqual(tickets["T-0002"].status, "intake")


if __name__ == "__main__":
    unittest.main()
