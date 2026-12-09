"""套路 A（地址修改）合成演练：三档范围、双保险 WHERE、解密回读、重复执行被拒。

数据全部合成；用 SQLite 模拟两表，用可逆编码模拟 AES 密文（不涉及真实加密算法）。
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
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
DRILL = os.path.join(support.ROOT, "examples", "address-change")
SCOPE_BOTH = "record-and-snapshot"
SCOPE_MAIN = "record-only"
SCOPE_NONE = "no-change"


class AddressChangeDrillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.db = os.path.join(self.dir, "demo.db")
        self.backup = os.path.join(self.dir, "备份_地址修改.csv")
        self.store = Store(os.path.join(self.dir, "receipts.jsonl"))
        self.cfg = load_config(GENERIC)
        subprocess.run(
            [sys.executable, os.path.join(DRILL, "seed.py"), self.db, "--force"],
            check=True,
            capture_output=True,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _script(self, name: str):
        return [sys.executable, os.path.join(DRILL, name)]

    def spec(self, scope: str, expect_hits: int, verify_scope: str = "") -> RunSpec:
        return RunSpec(
            intent=f"证书邮寄地址修改（套路A·{scope}）",
            command=[*self._script("migrate.py"), self.db, scope, "--execute"],
            precheck=[*self._script("precheck.py"), self.db, scope],
            expect_hits=expect_hits,
            backup_command=[*self._script("backup.py"), self.db, self.backup],
            backup_to=self.backup,
            verify_command=[*self._script("verify.py"), self.db, verify_scope or scope],
            rollback="按备份 CSV 的密文原值逐行改回",
            scope=scope,
            by="ops",
            timeout=30,
            execute=True,
            receipt_dir=os.path.join(self.dir, "receipts"),
            log_dir=os.path.join(self.dir, "logs"),
        )

    def _address(self, table: str) -> str:
        if DRILL not in sys.path:
            sys.path.insert(0, DRILL)
        from common import connect, dec

        conn = connect(self.db)
        row = conn.execute(f"SELECT address FROM {table}").fetchone()
        conn.close()
        return dec(row["address"])

    # ── 三档范围 ────────────────────────────────────────────
    def test_scope_both_updates_two_tables(self):
        outcome = pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertEqual(outcome.status, "closed")
        self.assertIn("新区新路", self._address("examinee"))
        self.assertIn("新区新路", self._address("examinee_registration"))
        self.assertEqual(self.store.integrity(), [])

    def test_scope_main_keeps_snapshot_old(self):
        outcome = pipeline.run(self.spec(SCOPE_MAIN, 1), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertIn("新区新路", self._address("examinee"))
        self.assertIn("旧区旧路", self._address("examinee_registration"))

    def test_scope_none_changes_nothing(self):
        outcome = pipeline.run(self.spec(SCOPE_NONE, 0), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        self.assertIn("旧区旧路", self._address("examinee"))
        self.assertIn("旧区旧路", self._address("examinee_registration"))

    # ── 拒绝与失败 ──────────────────────────────────────────
    def test_second_run_is_refused_by_precheck(self):
        first = pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        self.assertEqual(first.exit_code, EXIT_OK, first.message)
        second = pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        self.assertEqual(second.exit_code, EXIT_REFUSED)
        self.assertEqual(second.status, "intake")          # 没有任何阶段被推进
        self.assertIn("预检未通过", second.conclusion)
        closed = [
            event for event in self.store.read_events()
            if event.get("type") == "transitioned" and event.get("to") == "closed"
        ]
        self.assertEqual(len(closed), 1)                   # 只闭环过一次

    def test_verify_mismatch_stops_before_closing(self):
        # 只改主档，却按「主档+快照」回读 → 回读必然不一致
        outcome = pipeline.run(
            self.spec(SCOPE_MAIN, 1, verify_scope=SCOPE_BOTH), self.cfg, self.store
        )
        self.assertEqual(outcome.exit_code, EXIT_COMMAND)
        self.assertEqual(outcome.status, "executed")
        self.assertIn("回读未通过", outcome.conclusion)
        self.assertIn("旧区旧路", self._address("examinee_registration"))

    # ── 证据产物 ────────────────────────────────────────────
    def test_backup_csv_contains_both_tables(self):
        outcome = pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        self.assertEqual(outcome.exit_code, EXIT_OK, outcome.message)
        with open(self.backup, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual({row["table"] for row in rows}, {"examinee", "examinee_registration"})
        self.assertEqual(len(outcome.backup_sha256), 64)

    def test_receipt_mentions_scope_and_ledger_row(self):
        outcome = pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        with open(outcome.receipt_path, encoding="utf-8") as handle:
            receipt = handle.read()
        self.assertIn("改数据并留快照", receipt)   # 范围档位的中文释义
        self.assertIn("台账行", receipt)
        self.assertIn("sha256", receipt)

    def test_ledger_row_says_done(self):
        pipeline.run(self.spec(SCOPE_BOTH, 2), self.cfg, self.store)
        built = ledger_mod.build_rows(self.cfg, self.store.read_events())
        self.assertEqual(built[0].result, "已完成")
        self.assertEqual(built[0].changed, "是")
        self.assertIn("改数据并留快照", built[0].handling)


if __name__ == "__main__":
    unittest.main()
