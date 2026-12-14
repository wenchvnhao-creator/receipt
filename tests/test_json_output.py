"""M0：receipt 的 --json 机器可读契约（run / plan / show）。

验收点：stdout 必须是可整体 json.loads 的严格 JSON，且退出码契约不变。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

import support

CLI = os.path.join(support.ROOT, "cli.py")
RUN = os.path.join(support.ROOT, "examples", "run")


def py_script(name: str, *args: str):
    return [sys.executable, os.path.join(RUN, name), *args]


def invoke(*args, timeout=60):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, timeout=timeout)


class JsonContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.data = os.path.join(self.dir, "data.json")
        with open(self.data, "w", encoding="utf-8") as handle:
            json.dump({"items": [{"id": 1, "name": "bad name"}]}, handle)
        self.store = os.path.join(self.dir, "receipts.jsonl")
        self.backup = os.path.join(self.dir, "backup.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_args(self, *extra):
        return (
            "run", "--json",
            "--store", self.store,
            "--receipt-dir", os.path.join(self.dir, "receipts"),
            "--log-dir", os.path.join(self.dir, "logs"),
            "--intent", "JSON 契约验证",
            "--precheck", " ".join(py_script("precheck.py", self.data)),
            "--expect-hits", "1",
            "--backup", " ".join(py_script("backup.py", self.data, self.backup)),
            "--backup-to", self.backup,
            "--verify", " ".join(py_script("verify.py", self.data)),
            "--rollback", "按备份还原",
            "--scope", "record-only",
            "--by", "ops",
            *extra,
            "--", *py_script("migrate.py", self.data),
        )

    def test_run_dry_run_json_is_strict_and_complete(self):
        result = invoke(*self.run_args())
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)  # 严格 JSON，不能混入人话
        self.assertEqual(payload["status"], "ready")
        self.assertFalse(payload["executed"])
        self.assertEqual(payload["expected_hits"], 1)
        self.assertEqual(payload["observed_hits"], 1)
        self.assertGreaterEqual(len(payload["stages"]), 2)
        self.assertTrue(payload["receipt_path"].endswith(".md"))

    def test_run_refusal_json_keeps_process_exit_code(self):
        args = list(self.run_args())
        # 去掉备份证据 → 流水线拒绝，退出码 1，但仍输出 JSON
        backup_at = args.index("--backup")
        del args[backup_at:backup_at + 2]
        backup_to_at = args.index("--backup-to")
        del args[backup_to_at:backup_to_at + 2]
        result = invoke(*args)
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["status"], "intake")
        self.assertIn("缺少", payload["message"])

    def test_plan_json(self):
        out = os.path.join(self.dir, "plan.md")
        result = invoke(
            "plan", "--json",
            "--intent", "JSON 方案",
            "--precheck", f"{sys.executable} -c \"print('hits=2')\"",
            "--expect-hits", "2",
            "--preview", f"{sys.executable} -c \"print('row')\"",
            "--rollback", "还原",
            "--scope", "record-only",
            "--out", out,
            "--", sys.executable, "-c", "print('m')",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["ready"])
        self.assertEqual(payload["observed_hits"], 2)
        self.assertEqual(payload["command"][:2], [sys.executable, "-c"])
        self.assertTrue(os.path.isfile(out))

    def test_show_json_and_html_conflict(self):
        self.assertEqual(invoke(*self.run_args()).returncode, 0)
        # 取事实源里的工单号
        with open(self.store, encoding="utf-8") as handle:
            first = json.loads(handle.readline())
        ticket_id = first["ticket"]
        shown = invoke("show", "--json", "--store", self.store, "--id", ticket_id)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        payload = json.loads(shown.stdout)
        self.assertEqual(payload["ticket"], ticket_id)
        self.assertGreaterEqual(len(payload["history"]), 1)
        self.assertIsInstance(payload["fields"], list)
        conflict = invoke("show", "--json", "--html", "--store", self.store, "--id", ticket_id)
        self.assertEqual(conflict.returncode, 2)


if __name__ == "__main__":
    unittest.main()
