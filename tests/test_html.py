"""单文件 HTML 回执视图测试：自包含结构、XSS 转义、状态徽章、CLI --html/--out。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

import support
from receipt_kit.core import schema
from receipt_kit.core.config import load_config
from receipt_kit.core.store import Store
from receipt_kit.report import html as html_mod

CLI = os.path.join(support.ROOT, "cli.py")
CONFIG = os.path.join(support.ROOT, "config", "default.zh-CN.json")


class HtmlViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store_path = os.path.join(self.tmp.name, "tickets.jsonl")
        self.cfg = load_config(CONFIG)
        self.store = Store(self.store_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_escapes_html_and_renders_timeline(self):
        opened = schema.open_ticket(
            self.cfg,
            "T-20261210-001",
            "inquiry",
            "wechat",
            "<script>alert('xss')</script> 合成样本",
            at="2026-12-10T10:00:00+08:00",
            by="ops01",
        )
        res = self.store.append(opened, at="2026-12-10T10:00:00+08:00")
        events = self.store.read_events()
        ticket = schema.Ticket.from_events("T-20261210-001", events)
        info = schema.describe(self.cfg, ticket)
        rendered = html_mod.render_ticket_html(self.cfg, ticket, info, tail_digest=res.event["h"])
        self.assertIn("<!DOCTYPE html>", rendered)
        self.assertIn("T-20261210-001", rendered)
        self.assertNotIn("<script>alert", rendered, "原始 script 标签必须被转义")
        self.assertIn("&lt;script&gt;alert", rendered)
        self.assertIn(res.event["h"][:12], rendered)

    def test_cli_show_html_stdout_and_out_file(self):
        subprocess.run(
            [
                sys.executable, CLI, "new",
                "--store", self.store_path, "--config", CONFIG,
                "--at", "2026-12-10T10:00:00+08:00",
                "--kind", "inquiry", "--source", "phone", "--text", "合成样本",
            ],
            check=True, capture_output=True, text=True,
        )
        stdout_run = subprocess.run(
            [sys.executable, CLI, "show", "--store", self.store_path, "--config", CONFIG,
             "--id", "T-20261210-001", "--html"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(stdout_run.returncode, 0, stdout_run.stderr)
        self.assertIn("<!DOCTYPE html>", stdout_run.stdout)
        self.assertIn("流转时间线", stdout_run.stdout)

        out_file = os.path.join(self.tmp.name, "receipt.html")
        file_run = subprocess.run(
            [sys.executable, CLI, "show", "--store", self.store_path, "--config", CONFIG,
             "--id", "T-20261210-001", "--html", "--out", out_file],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(file_run.returncode, 0, file_run.stderr)
        self.assertTrue(os.path.isfile(out_file))
        with open(out_file, encoding="utf-8") as handle:
            self.assertIn("T-20261210-001", handle.read())


if __name__ == "__main__":
    unittest.main()
