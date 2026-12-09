"""MANIFEST 生成器：排除项、排序、哈希正确性。"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest

import support


def run(root, *args):
    return subprocess.run(
        [sys.executable, os.path.join(support.ROOT, "tools", "make_manifest.py"), root, *args],
        capture_output=True, text=True, timeout=60,
    )


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.write("a.txt", "alpha")
        self.write("sub/b.txt", "beta")
        self.write(".git/config", "ignored")
        self.write("__pycache__/x.pyc", "ignored")
        self.write("examples/demo/tickets.jsonl", "ignored")
        self.write("dist/pack.whl", "ignored")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True) if os.path.dirname(path) else None
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def manifest_path(self):
        return os.path.join(self.dir, "MANIFEST.sha256")

    def test_excludes_and_hashes(self):
        result = run(self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(self.manifest_path(), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        entries = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in lines}
        self.assertEqual(set(entries), {"a.txt", "sub/b.txt"})
        expected = hashlib.sha256(b"alpha").hexdigest()
        self.assertEqual(entries["a.txt"], expected)

    def test_sorted_by_path(self):
        self.write("z.txt", "z")
        run(self.dir)
        with open(self.manifest_path(), encoding="utf-8") as handle:
            paths = [line.split("  ", 1)[1] for line in handle]
        self.assertEqual(paths, sorted(paths))

    def test_custom_exclude(self):
        self.write("keep/me.txt", "x")
        run(self.dir, "--exclude", "keep")
        with open(self.manifest_path(), encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("keep/me.txt", text)

    def test_output_option(self):
        out = os.path.join(self.dir, "custom.sha256")
        result = run(self.dir, "-o", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(out))

    def test_repository_manifest_is_current(self):
        """仓库里的 MANIFEST 若存在，应与脚本生成的一致（防止手改漂移）。"""
        path = os.path.join(support.ROOT, "MANIFEST.sha256")
        if not os.path.exists(path):
            self.skipTest("仓库未放 MANIFEST.sha256")
        result = run(support.ROOT, "-o", "/tmp/__check_manifest.sha256")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(path, encoding="utf-8") as left, open("/tmp/__check_manifest.sha256", encoding="utf-8") as right:
            self.assertEqual(left.read(), right.read())


if __name__ == "__main__":
    unittest.main()
