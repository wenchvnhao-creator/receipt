"""run 命令测试：四段编排的四条拒绝路径、失败留痕、干跑默认、回执与台账。

这些测试刻意全部用真实子进程（python -c 小脚本），因为 run 的价值就在"真的执行并留证"。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

import support
from receipt_kit.core.config import load_config
from receipt_kit.core.store import Store
from receipt_kit.report import ledger as ledger_mod
from receipt_kit.runner import pipeline
from receipt_kit.runner.types import EXIT_COMMAND, EXIT_OK, EXIT_REFUSED, RunSpec

GENERIC = os.path.join(support.ROOT, "config", "generic.zh-CN.json")


def py(code: str):
    return [sys.executable, "-c", code]


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.cfg = load_config(GENERIC)
        self.store = Store(os.path.join(self.dir, "receipts.jsonl"))
        self.data = os.path.join(self.dir, "data.json")
        with open(self.data, "w", encoding="utf-8") as handle:
            json.dump({"items": [{"id": 1, "name": "bad name"}]}, handle)
        self.backup = os.path.join(self.dir, "backup.json")
        self.executed_marker = os.path.join(self.dir, "executed.txt")
        self.verified_marker = os.path.join(self.dir, "verified.txt")
        self.receipts = os.path.join(self.dir, "receipts")
        self.logs = os.path.join(self.dir, "logs")

    def tearDown(self):
        self.tmp.cleanup()

    def spec(self, **overrides) -> RunSpec:
        base = {
            "intent": "规范化示例数据",
            "command": py(
                "import json;"
                f"d=json.load(open({self.data!r}));"
                "d['items'][0]['name']='GOOD';"
                f"json.dump(d,open({self.data!r},'w'));"
                f"open({self.executed_marker!r},'w').write('x')"
            ),
            "rollback": "按备份文件复制回去",
            "scope": "record-only",
            "precheck": py("print('hits=1')"),
            "expect_hits": 1,
            "backup_command": py(f"import shutil;shutil.copy({self.data!r},{self.backup!r})"),
            "backup_to": self.backup,
            "verify_command": py(
                "import json,sys;"
                f"d=json.load(open({self.data!r}));"
                f"open({self.verified_marker!r},'w').write('x');"
                "sys.exit(0 if d['items'][0]['name']=='GOOD' else 1)"
            ),
            "gates": ("write",),
            "approved_by": "王工",
            "by": "ops",
            "timeout": 10,
            "execute": True,
            "receipt_dir": self.receipts,
            "log_dir": self.logs,
        }
        base.update(overrides)
        return RunSpec(**base)

    def name(self) -> str:
        with open(self.data, encoding="utf-8") as handle:
            return json.load(handle)["items"][0]["name"]

    def receipt_text(self, outcome) -> str:
        with open(outcome.receipt_path, encoding="utf-8") as handle:
            return handle.read()

    # ── 成功路径 ────────────────────────────────────────────
    def test_success_closes_the_chain(self):
        outcome = pipeline.run(self.spec(), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertEqual(outcome.status, "closed")
        self.assertEqual(outcome.conclusion, "成功闭环")
        self.assertEqual(self.name(), "GOOD")
        self.assertTrue(os.path.exists(self.executed_marker))
        self.assertTrue(os.path.exists(self.verified_marker))
        self.assertTrue(os.path.exists(outcome.receipt_path))
        self.assertEqual(len(outcome.backup_sha256), 64)

    def test_success_receipt_contains_ledger_row(self):
        outcome = pipeline.run(self.spec(), self.cfg, self.store)
        text = self.receipt_text(outcome)
        self.assertIn("成功闭环", text)
        self.assertIn("| 12-", text)
        self.assertIn("命令行", text)
        self.assertIn("台账行", text)

    def test_ticket_ref_is_recorded_and_searchable(self):
        outcome = pipeline.run(self.spec(ticket_ref="JIRA-42"), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertIn("JIRA-42", self.receipt_text(outcome))
        events = self.store.read_events()
        opened = next(event for event in events if event.get("type") == "opened")
        self.assertEqual(opened["data"]["ticket_ref"], "JIRA-42")
        from receipt_kit.report import search as search_mod

        hits = search_mod.search(events, term="JIRA-42")
        self.assertTrue(hits, "外部工单号应能被检索到")

    def test_events_are_append_only_and_intact(self):
        pipeline.run(self.spec(), self.cfg, self.store)
        events = self.store.read_events()
        tos = [event.get("to") for event in events if event.get("type") == "transitioned"]
        self.assertEqual(tos, ["precheck", "backup", "ready", "executed", "verified", "ledgered", "closed"])
        self.assertEqual(self.store.integrity(), [])

    def test_hits_mismatch_is_refused(self):
        outcome = pipeline.run(self.spec(expect_hits=2), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertEqual(outcome.status, "intake")
        self.assertIn("命中数与期望不符", outcome.message)
        self.assertEqual(outcome.observed_hits, 1)
        self.assertFalse(os.path.exists(self.executed_marker))

    def test_missing_hits_marker_is_refused(self):
        outcome = pipeline.run(self.spec(precheck=py("print('预检通过')")), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertEqual(outcome.status, "intake")
        self.assertIn("未报告命中数", outcome.message)
        self.assertFalse(os.path.exists(self.executed_marker))

    def test_success_receipt_shows_expected_and_observed_hits(self):
        outcome = pipeline.run(self.spec(), self.cfg, self.store)
        text = self.receipt_text(outcome)
        self.assertIn("期望 1 / 实际 1", text)

    # ── 拒绝路径 ────────────────────────────────────────────
    def test_dry_run_does_not_execute(self):
        outcome = pipeline.run(self.spec(execute=False), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK)
        self.assertEqual(outcome.status, "ready")
        self.assertIn("干跑", outcome.conclusion)
        self.assertEqual(self.name(), "bad name")
        self.assertFalse(os.path.exists(self.executed_marker))
        self.assertIn("干跑", self.receipt_text(outcome))

    def test_missing_backup_and_verify_is_refused(self):
        outcome = pipeline.run(
            self.spec(backup_command=None, backup_to=None, verify_command=None), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertEqual(outcome.status, "intake")
        self.assertIn("缺少必要证据", outcome.message)
        self.assertEqual(self.name(), "bad name")
        self.assertFalse(os.path.exists(self.executed_marker))
        self.assertTrue(os.path.exists(outcome.receipt_path))

    def test_precheck_failure_stops_before_backup(self):
        outcome = pipeline.run(
            self.spec(precheck=py("import sys;sys.exit(2)")), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertIn("预检未通过", outcome.conclusion)
        self.assertFalse(os.path.exists(self.backup))
        self.assertEqual(self.name(), "bad name")

    def test_backup_command_failure_is_refused(self):
        outcome = pipeline.run(
            self.spec(backup_command=py("import sys;sys.exit(3)")), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertIn("备份失败", outcome.conclusion)
        self.assertEqual(self.name(), "bad name")
        self.assertFalse(os.path.exists(self.executed_marker))

    def test_backup_file_missing_is_refused(self):
        outcome = pipeline.run(
            self.spec(backup_command=py("print('假装备份了')")), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertIn("备份未成功", outcome.message)
        self.assertEqual(self.name(), "bad name")

    def test_unknown_scope_is_refused(self):
        outcome = pipeline.run(self.spec(scope="nope"), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertIn("影响范围", outcome.message)
        self.assertEqual(self.name(), "bad name")

    def test_gate_without_approval_waits(self):
        outcome = pipeline.run(self.spec(approved_by=""), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_REFUSED)
        self.assertEqual(outcome.status, "ready")
        self.assertIn("待批准", outcome.conclusion)
        self.assertEqual(self.name(), "bad name")
        self.assertFalse(os.path.exists(self.executed_marker))

    # ── 失败路径 ────────────────────────────────────────────
    def test_execute_failure_is_recorded_but_not_closed(self):
        outcome = pipeline.run(
            self.spec(command=py(f"open({self.executed_marker!r},'w').write('x');import sys;sys.exit(5)")),
            self.cfg,
            self.store,
        )
        self.assertEqual(outcome.exit_code, EXIT_COMMAND)
        self.assertEqual(outcome.status, "executed")
        self.assertIn("执行失败", outcome.conclusion)
        self.assertFalse(os.path.exists(self.verified_marker))
        self.assertIn("执行失败", self.receipt_text(outcome))

    def test_verify_failure_is_not_closed(self):
        outcome = pipeline.run(
            self.spec(verify_command=py("import sys;sys.exit(1)")), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_COMMAND)
        self.assertEqual(outcome.status, "executed")
        self.assertIn("回读未通过", outcome.conclusion)
        self.assertEqual(self.name(), "GOOD")  # 命令确实执行了，只是回读没过

    def test_timeout_is_reported(self):
        outcome = pipeline.run(
            self.spec(command=py("import time;time.sleep(5)"), timeout=1), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_COMMAND)
        self.assertIn("超时", outcome.conclusion)
        self.assertIn("超时", self.receipt_text(outcome))

    # ── 台账视图 ────────────────────────────────────────────
    def test_ledger_row_after_success(self):
        pipeline.run(self.spec(), self.cfg, self.store)
        rows = ledger_mod.build_rows(self.cfg, self.store.read_events())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].result, "已完成")
        self.assertEqual(rows[0].changed, "是")
        self.assertTrue(rows[0].hours.endswith("h"))
        self.assertIn("范围：只改数据", rows[0].handling)

    def test_ledger_marks_failed_run(self):
        pipeline.run(self.spec(command=py("import sys;sys.exit(5)")), self.cfg, self.store)
        rows = ledger_mod.build_rows(self.cfg, self.store.read_events())
        self.assertEqual(rows[0].result, "未完成")

    def test_ledger_markdown_has_header_and_totals(self):
        pipeline.run(self.spec(), self.cfg, self.store)
        text = ledger_mod.render_markdown(
            self.cfg, ledger_mod.build_rows(self.cfg, self.store.read_events())
        )
        self.assertIn("| 日期 | 来源 | 问题 |", text)
        self.assertIn("合计", text)


if __name__ == "__main__":
    unittest.main()
