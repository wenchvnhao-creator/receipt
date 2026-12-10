"""变更方案：只读预检 + 影响预览，产出一份给审批人看的 Markdown。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

import support
from receipt_kit.runner import plan
from receipt_kit.runner.types import EXIT_OK

CLI = os.path.join(support.ROOT, "cli.py")


def py(code: str):
    return [sys.executable, "-c", code]


def spec(tmp: str, **overrides) -> plan.PlanSpec:
    base = dict(
        intent="演示变更",
        precheck=py("print('hits=2')"),
        rollback="按备份 CSV 还原",
        scope="record-only",
        command=py("print('migrate')"),
        expect_hits=2,
        preview=py("print('row 1');print('row 2')"),
        by="ops",
        ticket_ref="JIRA-9",
        out=os.path.join(tmp, "plan.md"),
        log_dir=os.path.join(tmp, "logs"),
    )
    base.update(overrides)
    return plan.PlanSpec(**base)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def text(self):
        with open(os.path.join(self.dir, "plan.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_ready_plan_contains_evidence_and_preview(self):
        result = plan.build(spec(self.dir))
        self.assertEqual(result.exit_code, EXIT_OK, result.message)
        self.assertTrue(result.ready)
        self.assertEqual(result.observed_hits, 2)
        text = self.text()
        self.assertIn("可以提交审批", text)
        self.assertIn("期望 2 / 实际 2", text)
        self.assertIn("row 1", text)
        self.assertIn("JIRA-9", text)
        self.assertIn("按备份 CSV 还原", text)
        self.assertIn("审批检查清单", text)

    def test_hits_mismatch_blocks_approval(self):
        result = plan.build(spec(self.dir, expect_hits=3))
        self.assertEqual(result.exit_code, 1)
        self.assertFalse(result.ready)
        text = self.text()
        self.assertIn("不可提交", text)
        self.assertIn("命中数与期望不符", text)

    def test_missing_hits_marker_blocks(self):
        result = plan.build(spec(self.dir, precheck=py("print('ok')")))
        self.assertEqual(result.exit_code, 1)
        self.assertIn("未报告命中数", result.message)

    def test_failed_precheck_blocks(self):
        result = plan.build(spec(self.dir, precheck=py("import sys;sys.exit(3)")))
        self.assertEqual(result.exit_code, 1)
        self.assertIn("预检未通过", result.message)

    def test_failed_preview_blocks(self):
        result = plan.build(spec(self.dir, preview=py("import sys;sys.exit(2)")))
        self.assertEqual(result.exit_code, 1)
        self.assertIn("预览命令未通过", result.message)

    def test_does_not_write_fact_source(self):
        plan.build(spec(self.dir))
        self.assertEqual([name for name in os.listdir(self.dir) if name.endswith(".jsonl")], [])


class PlanCliTests(unittest.TestCase):
    def test_cli_writes_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "plan.md")
            result = subprocess_run(
                "plan", "--intent", "演示", "--precheck", f'{sys.executable} -c "print(\'hits=1\')"',
                "--expect-hits", "1", "--preview", f'{sys.executable} -c "print(\'r1\')"',
                "--rollback", "还原", "--scope", "record-only", "--out", out,
                "--", sys.executable, "-c", "print('m')",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(os.path.exists(out))

    def test_cli_returns_one_on_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "plan.md")
            result = subprocess_run(
                "plan", "--intent", "演示", "--precheck", f'{sys.executable} -c "print(\'hits=2\')"',
                "--expect-hits", "1", "--rollback", "还原", "--scope", "record-only", "--out", out,
                "--", sys.executable, "-c", "print('m')",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("不可提交", result.stderr)


def subprocess_run(*args):
    import subprocess

    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, timeout=60)


if __name__ == "__main__":
    unittest.main()
