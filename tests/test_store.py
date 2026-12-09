"""C2 store 测试：只追加、写前备份、写后行数校验、可回滚。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

import support
from receipt_kit.core.clock import require_iso
from receipt_kit.core.errors import StoreError
from receipt_kit.core.store import Store, StoreIntegrityError


def event(kind="note", ticket="T-0001", at="2026-12-09T10:00:00+08:00", **extra):
    payload = {"type": kind, "ticket": ticket, "at": at}
    payload.update(extra)
    return payload


class AppendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "tickets.jsonl")
        self.store = Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_append_has_no_backup(self):
        result = self.store.append(event())
        self.assertIsNone(result.backup_path)
        self.assertEqual(result.line_no, 1)
        self.assertEqual(len(self.store.read_raw_lines()), 1)

    def test_second_append_backs_up_before_write(self):
        self.store.append(event())
        with open(self.path, encoding="utf-8") as handle:
            before_content = handle.read()
        result = self.store.append(event("approved"))
        self.assertIsNotNone(result.backup_path)
        self.assertTrue(os.path.exists(result.backup_path))
        with open(result.backup_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before_content)
        self.assertEqual(result.line_no, 2)

    def test_append_is_append_only(self):
        self.store.append(event())
        first_line = self.store.read_raw_lines()[0]
        self.store.append(event("approved"))
        self.assertEqual(self.store.read_raw_lines()[0], first_line)

    def test_seq_is_assigned_by_store(self):
        self.store.append(event())
        second = self.store.append(event())
        self.assertEqual(second.event["seq"], 2)
        self.assertEqual(second.event["v"], 1)

    def test_seq_cannot_be_forged(self):
        with self.assertRaises(StoreError):
            self.store.append({"type": "x", "seq": 9})

    def test_date_without_year_is_rejected(self):
        with self.assertRaises(StoreError) as ctx:
            self.store.append(event(at="12-09"))
        self.assertIn("年份", str(ctx.exception))
        self.assertFalse(os.path.exists(self.path))

    def test_naive_timestamp_is_rejected(self):
        with self.assertRaises(StoreError):
            self.store.append(event(at="2026-12-09T10:00:00"))
        self.assertFalse(os.path.exists(self.path))

    def test_iso_roundtrip(self):
        self.assertEqual(require_iso("2026-12-09T10:00:00+08:00"), "2026-12-09T10:00:00+08:00")

    def test_integrity_ok(self):
        self.store.append(event())
        self.store.append(event("approved"))
        self.assertEqual(self.store.integrity(), [])

    def test_integrity_detects_broken_line(self):
        self.store.append(event())
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("{not json}\n")
        events = None
        with self.assertRaises(StoreError):
            events = self.store.read_events()
        self.assertIsNone(events)

    def test_integrity_detects_seq_gap(self):
        self.store.append(event())
        data = json.loads(self.store.read_raw_lines()[0])
        data["seq"] = 7
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False) + "\n")
        problems = self.store.integrity()
        self.assertTrue(any("seq" in item for item in problems))

    def test_rollback_restores_backup(self):
        self.store.append(event())
        original = self.store.read_raw_lines()
        result = self.store.append(event("approved"))
        self.assertEqual(len(self.store.read_raw_lines()), 2)
        count = self.store.restore(result.backup_path)
        self.assertEqual(count, 1)
        self.assertEqual(self.store.read_raw_lines(), original)

    def test_restore_rejects_non_backup_path(self):
        self.store.append(event())
        with self.assertRaises(StoreError):
            self.store.restore(self.path)

    def test_restore_missing_file(self):
        with self.assertRaises(StoreError):
            self.store.restore(os.path.join(self.tmp.name, "nope.bak"))

    def test_store_creates_parent_dir(self):
        nested = os.path.join(self.tmp.name, "a", "b", "tickets.jsonl")
        Store(nested).append(event())
        self.assertTrue(os.path.exists(nested))

    def test_chain_links_events(self):
        self.store.append(event())
        self.store.append(event("approved"))
        events = self.store.read_events()
        self.assertEqual(events[0]["prev"], "")
        self.assertEqual(events[1]["prev"], events[0]["h"])
        self.assertEqual(self.store.integrity(), [])

    def test_tampering_is_detected(self):
        self.store.append(event())
        self.store.append(event("approved"))
        lines = self.store.read_raw_lines()
        tampered = json.loads(lines[0])
        tampered["type"] = "approved"  # 改内容但不重算 h
        lines[0] = json.dumps(tampered, ensure_ascii=False, sort_keys=True)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        problems = self.store.integrity()
        self.assertTrue(any("哈希" in item for item in problems), problems)

    def test_deleted_line_breaks_chain(self):
        self.store.append(event())
        self.store.append(event("approved"))
        self.store.append(event("note"))
        lines = self.store.read_raw_lines()
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("\n".join([lines[0], lines[2]]) + "\n")
        problems = self.store.integrity()
        self.assertTrue(any("链断裂" in item for item in problems), problems)

    def test_concurrent_appends_are_serialized(self):
        script = (
            "import sys;"
            f"sys.path.insert(0, {support.SRC!r});"
            "from receipt_kit.core.store import Store;"
            "s = Store(sys.argv[1]);"
            "[s.append({'type': 'note', 'ticket': 'T', 'n': i}) for i in range(5)]"
        )
        procs = [
            subprocess.Popen([sys.executable, "-c", script, self.path])
            for _ in range(4)
        ]
        for proc in procs:
            self.assertEqual(proc.wait(timeout=60), 0)
        events = self.store.read_events()
        self.assertEqual(len(events), 20)
        self.assertEqual([item["seq"] for item in events], list(range(1, 21)))
        self.assertEqual(self.store.integrity(), [])

    def test_lock_timeout_raises(self):
        store = Store(self.path, lock_timeout=0.1)
        with store._locked():
            with self.assertRaises(StoreError) as ctx:
                store.append(event())
        self.assertIn("超时", str(ctx.exception))

    def test_integrity_error_carries_backup_path(self):
        store = Store(self.path)
        store.append(event())
        original_read = store.read_raw_lines

        # 模拟写后行数异常：让第二次回读少一行
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            lines = original_read()
            return lines[:-1] if calls["n"] >= 3 else lines

        store.read_raw_lines = flaky  # type: ignore[assignment]
        with self.assertRaises(StoreIntegrityError) as ctx:
            store.append(event("approved"))
        self.assertIsNotNone(ctx.exception.backup_path)


if __name__ == "__main__":
    unittest.main()
