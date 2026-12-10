"""tools/check_history.py：提交信息里出现客户词必须能被抓住。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

import support


class HistoryCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.deny = os.path.join(self.root, "deny.txt")
        with open(self.deny, "w", encoding="utf-8") as handle:
            handle.write("SYNTHETIC-DENY-TOKEN\n")
        self.git("init", "-q", ".")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@t")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True)

    def commit(self, text):
        with open(os.path.join(self.root, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write(text)
        self.git("add", "-A")
        self.git("commit", "-qm", text)

    def run_check(self):
        return subprocess.run(
            [sys.executable, os.path.join(support.ROOT, "tools", "check_history.py"),
             "--deny-file", self.deny, "--root", self.root],
            capture_output=True, text=True, timeout=60,
        )

    def test_clean_history_passes(self):
        self.commit("普通提交：加一个文件")
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_commit_message_hit_is_reported_without_echoing_term(self):
        self.commit("提交里带了 SYNTHETIC-DENY-TOKEN")
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("命中", result.stdout)
        self.assertNotIn("SYNTHETIC-DENY-TOKEN", result.stdout)

    def test_missing_deny_file_is_usage_error(self):
        self.commit("普通提交")
        result = subprocess.run(
            [sys.executable, os.path.join(support.ROOT, "tools", "check_history.py"),
             "--deny-file", os.path.join(self.root, "nope.txt"), "--root", self.root],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
