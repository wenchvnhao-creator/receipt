"""CLI 端到端测试：退出码是约定，不是装饰。

0 成功 / 1 业务拒绝 / 2 配置或事实源错误。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "cli.py")
CONFIG = os.path.join(ROOT, "config", "default.zh-CN.json")


def run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, CLI] + list(args),
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.tmp.name, "tickets.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_exits_zero_and_shows_four_refusals(self):
        demo_dir = os.path.join(self.tmp.name, "demo")
        result = run("demo", "--dir", demo_dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("拒绝路径演示：4 条全部按预期被拒绝", result.stdout)
        self.assertIn("事实源校验：健康", result.stdout)
        self.assertTrue(os.path.exists(os.path.join(demo_dir, "tickets.jsonl")))

    def test_new_then_advance_without_evidence_is_refused(self):
        created = run("new", "--store", self.store, "--config", CONFIG,
                      "--kind", "data-change", "--source", "wechat",
                      "--text", "考生 A 的视频顺序错了（合成样本）")
        self.assertEqual(created.returncode, 0, created.stderr)

        refused = run("advance", "--store", self.store, "--config", CONFIG,
                      "--id", "T-20261209-001", "--to", "precheck")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("缺少证据", refused.stderr)
        self.assertIn("read_scope", refused.stderr)

    def test_new_without_text_is_refused(self):
        result = run("new", "--store", self.store, "--config", CONFIG,
                     "--kind", "data-change", "--source", "wechat", "--text", "   ")
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有原话不建档", result.stderr)

    def test_duplicate_ticket_id_is_refused(self):
        base = ["new", "--store", self.store, "--config", CONFIG, "--kind", "inquiry",
                "--source", "phone", "--text", "合成样本", "--id", "T-X"]
        self.assertEqual(run(*base).returncode, 0)
        again = run(*base)
        self.assertEqual(again.returncode, 1)
        self.assertIn("已存在", again.stderr)

    def test_unknown_kind_is_refused(self):
        result = run("new", "--store", self.store, "--config", CONFIG,
                     "--kind", "magic", "--source", "wechat", "--text", "合成样本")
        self.assertEqual(result.returncode, 1)
        self.assertIn("未知工单类型", result.stderr)

    def test_integrity_on_empty_store(self):
        result = run("integrity", "--store", self.store)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_show_reports_labels_not_raw_codes(self):
        run("new", "--store", self.store, "--config", CONFIG,
            "--kind", "data-change", "--source", "wechat", "--text", "合成样本")
        result = run("show", "--store", self.store, "--config", CONFIG, "--id", "T-20261209-001")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已登记", result.stdout)
        self.assertNotIn("状态：intake", result.stdout)

    def test_global_flags_before_subcommand(self):
        """--config/--store 放在子命令前后都应生效（README 用的是前置写法）。"""
        result = run("--config", os.path.join(ROOT, "config", "sample.cleaning.json"), "config")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("深度保洁", result.stdout)

        before = run("--store", self.store, "list")
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn("还没有工单", before.stdout)

    def test_redact_verify_scan_pipeline(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        safe = os.path.join(self.tmp.name, "safe.md")
        names = os.path.join(self.tmp.name, "names.txt")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-09 老师：考生示例甲的身份证 110101199001011237，电话 13800138000。\n"
                "本月共处理 6262 条工单，考生编排协调 3 次。\n"
            )
        with open(names, "w", encoding="utf-8") as handle:
            handle.write("示例甲\n")

        redacted = run("redact", "--in", raw, "--out", safe, "--names", names)
        self.assertEqual(redacted.returncode, 0, redacted.stderr)
        self.assertIn("反向核查：命中 0", redacted.stdout)

        with open(safe, encoding="utf-8") as handle:
            product = handle.read()
        self.assertNotIn("示例甲", product)
        self.assertNotIn("110101199001011237", product)
        self.assertNotIn("13800138000", product)
        self.assertIn("考生编排协调 3 次", product)

        verified = run("verify", "--raw", raw, "--product", safe, "--names", names)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn("命中 0", verified.stdout)

        scanned = run("scan", "--path", safe, "--names", names)
        self.assertEqual(scanned.returncode, 0, scanned.stderr)

    def test_verify_fails_on_leak(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        leaky = os.path.join(self.tmp.name, "leaky.md")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write("电话 13800138000")
        with open(leaky, "w", encoding="utf-8") as handle:
            handle.write("| 电话 | 13800138000 |")
        result = run("verify", "--raw", raw, "--product", leaky)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未通过", result.stderr)

    def test_redact_refuses_to_overwrite_input(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write("电话 13800138000")
        result = run("redact", "--in", raw, "--out", raw)
        self.assertEqual(result.returncode, 1)
        self.assertIn("不能覆盖输入", result.stderr)

    def test_scan_selftest_exits_zero(self):
        result = run("scan", "--selftest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("自测通过", result.stdout)

    def test_scan_fails_on_leaky_file(self):
        leaky = os.path.join(self.tmp.name, "leak.md")
        with open(leaky, "w", encoding="utf-8") as handle:
            handle.write("password = \"P@ssw0rd123\"")
        result = run("scan", "--path", leaky)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)

    def test_bad_config_exits_two(self):
        broken = os.path.join(self.tmp.name, "broken.json")
        with open(broken, "w", encoding="utf-8") as handle:
            handle.write("{oops")
        result = run("config", "--config", broken)
        self.assertEqual(result.returncode, 2)
        self.assertIn("不是合法 JSON", result.stderr)


if __name__ == "__main__":
    unittest.main()
