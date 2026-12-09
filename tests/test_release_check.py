"""发布自检测试：客户标识阻断、PII 阻断、合成豁免、忽略目录、仓库自身可通过。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

import support

ROOT = support.ROOT
SCRIPT = os.path.join(ROOT, "tools", "release_check.py")
SYNTHETIC_ID = "110101199001011237"


def run(*args):
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        # 词表放扫描根之外，避免自检把词表本身当成命中
        self.content = os.path.join(self.dir, "content")
        os.makedirs(self.content, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text, base=None):
        path = os.path.join(base or self.content, name)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def deny_file(self, *terms):
        return self.write("deny.txt", "\n".join(terms) + "\n", base=self.dir)

    def test_clean_tree_passes(self):
        self.write("a.md", "只有普通内容\n")
        result = run(self.content, "--deny-file", self.deny_file("隐藏项目"))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_client_term_blocks_release(self):
        self.write("a.md", "这里提到了隐藏项目\n")
        result = run(self.content, "--deny-file", self.deny_file("隐藏项目"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("客户标识", result.stdout)
        self.assertIn("不可发布", result.stdout)

    def test_pii_blocks_release(self):
        self.write("a.md", f"示例 {SYNTHETIC_ID}\n")
        allow = self.write("allow.txt", "# 空\n", base=self.dir)
        result = run(self.content, "--allow-pii-file", allow)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PII:证件号", result.stdout)
        # 输出里不能出现完整证件号
        self.assertNotIn(SYNTHETIC_ID, result.stdout)

    def test_synthetic_allowlist_exempts(self):
        self.write("a.md", f"示例 {SYNTHETIC_ID}\n")
        allow = self.write("allow.txt", SYNTHETIC_ID + "\n", base=self.dir)
        result = run(self.content, "--allow-pii-file", allow)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_skips_ignored_dirs(self):
        self.write(".git/config", "隐藏项目\n")
        self.write("data/x.md", "隐藏项目\n")
        result = run(self.content, "--deny-file", self.deny_file("隐藏项目"))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_json_output(self):
        self.write("a.md", "隐藏项目\n")
        result = run(self.dir, "--deny-file", self.deny_file("隐藏项目"), "--json")
        self.assertEqual(result.returncode, 1)
        self.assertIn('"fail"', result.stdout)

    def test_repository_itself_passes(self):
        empty_deny = self.write("empty-deny.txt", "# 无\n", base=self.dir)
        result = run(ROOT, "--deny-file", empty_deny, "--max", "3")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_missing_deny_file_errors(self):
        result = run(self.content, "--deny-file", os.path.join(self.dir, "nope.txt"))
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
