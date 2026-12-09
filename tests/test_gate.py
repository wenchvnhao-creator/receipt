"""C3 gate 测试：范围三档与人工批准点。"""

from __future__ import annotations

import unittest

import support
from receipt_kit.core import gate, schema
from receipt_kit.core.errors import Refused


def ready_with_gate(cfg, gates=None):
    events = [support.opened(cfg)]
    events = support.append_transition(
        events,
        cfg,
        "precheck",
        {"read_scope": "select 1", "expected_hits": 0},
    )
    events = support.append_transition(events, cfg, "backup", {"backup_path": "/tmp/b.json"})
    return support.append_transition(
        events,
        cfg,
        "ready",
        {
            "change_plan": "换 seq",
            "rollback_plan": "改回",
            "scope": "record-only",
            "gates": gates or [],
        },
    )


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_null_scope_is_refused(self):
        reasons = gate.validate_scope(self.cfg, None)
        self.assertTrue(reasons)
        self.assertIn("不许默认全改", reasons[0])

    def test_empty_string_is_refused(self):
        self.assertTrue(gate.validate_scope(self.cfg, "  "))

    def test_unknown_scope_is_refused(self):
        reasons = gate.validate_scope(self.cfg, "change-everything")
        self.assertIn("未知影响范围档位", reasons[0])

    def test_known_scope_passes(self):
        for scope_id in self.cfg.scope_ids():
            self.assertEqual(gate.validate_scope(self.cfg, scope_id), [], scope_id)

    def test_scope_levels_are_configurable(self):
        cleaning = support.cleaning_cfg()
        self.assertEqual(cleaning.scope_ids(), ("order-and-photo", "order-only", "no-change"))


class GateDeclarationTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()

    def test_normalize_comma_string(self):
        self.assertEqual(gate.normalize_gates("a, b ,a"), ["a", "b"])

    def test_normalize_none(self):
        self.assertEqual(gate.normalize_gates(None), [])

    def test_unknown_gate_declaration_refused(self):
        events = support.append_transition(
            [support.opened(self.cfg)],
            self.cfg,
            "precheck",
            {"read_scope": "select 1", "expected_hits": 0},
        )
        events = support.append_transition(events, self.cfg, "backup", {"backup_path": "/tmp/b.json"})
        with self.assertRaises(Refused) as ctx:
            support.append_transition(
                events,
                self.cfg,
                "ready",
                {"change_plan": "x", "rollback_plan": "y", "scope": "record-only", "gates": ["nope"]},
            )
        self.assertIn("未定义的批准点", str(ctx.exception))

    def test_pending_calculation(self):
        self.assertEqual(gate.pending(["a", "b"], {"a": {}}), ["b"])
        self.assertFalse(gate.approvals_complete(["a"], {}))
        self.assertTrue(gate.approvals_complete(["a"], {"a": {}}))


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.cfg = support.default_cfg()
        self.events = ready_with_gate(self.cfg, gates=["data-write"])
        self.ticket = support.replay(self.events)

    def test_approval_event_shape(self):
        event = gate.approval_event(self.cfg, self.ticket, "data-write", "王工", support.FIXED_AT)
        self.assertEqual(event["type"], "approved")
        self.assertEqual(event["gate"], "data-write")
        self.assertEqual(event["approver"], "王工")

    def test_unknown_gate_refused(self):
        with self.assertRaises(Refused):
            gate.approval_event(self.cfg, self.ticket, "no-such-gate", "王工", support.FIXED_AT)

    def test_undeclared_gate_refused(self):
        with self.assertRaises(Refused) as ctx:
            gate.approval_event(self.cfg, self.ticket, "customer-notify", "王工", support.FIXED_AT)
        self.assertIn("未在本工单声明过", str(ctx.exception))

    def test_empty_approver_refused(self):
        with self.assertRaises(Refused) as ctx:
            gate.approval_event(self.cfg, self.ticket, "data-write", "  ", support.FIXED_AT)
        self.assertIn("批准人不能为空", str(ctx.exception))

    def test_duplicate_approval_refused(self):
        approval = support.normalize(
            gate.approval_event(self.cfg, self.ticket, "data-write", "王工", support.FIXED_AT), 99
        )
        ticket = support.replay(self.events + [approval])
        with self.assertRaises(Refused) as ctx:
            gate.approval_event(self.cfg, ticket, "data-write", "李四", support.FIXED_AT)
        self.assertIn("已由", str(ctx.exception))

    def test_gate_rows_show_state(self):
        rows = gate.gate_rows(self.cfg, self.ticket.gates, self.ticket.approvals)
        self.assertEqual(len(rows), 1)
        self.assertIn("未批准", rows[0][2])
        self.assertIn("服务负责人", rows[0][2])


if __name__ == "__main__":
    unittest.main()
