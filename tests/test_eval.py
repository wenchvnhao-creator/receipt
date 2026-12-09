"""评测器自测：评测必须保持全过，否则说明"该拒没拒/该放没放"。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

import support

ROOT = support.ROOT
EVAL = os.path.join(ROOT, "tools", "eval.py")


def run(*args):
    return subprocess.run(
        [sys.executable, EVAL, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )


class EvalTests(unittest.TestCase):
    def test_all_cases_pass(self):
        result = run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("26/26 通过", result.stdout)
        self.assertIn("漏拦 0", result.stdout)
        self.assertIn("误拦 0", result.stdout)

    def test_json_output(self):
        result = run("--json")
        self.assertEqual(result.returncode, 0)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["total"], 26)
        self.assertEqual(payload["passed"], 26)
        self.assertEqual(payload["missed_refusal"], 0)
        self.assertEqual(payload["false_denial"], 0)

    def test_markdown_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "eval.md")
            result = run("--out", out)
            self.assertEqual(result.returncode, 0)
            with open(out, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("| # | 用例 |", text)
            self.assertIn("26/26", text)


if __name__ == "__main__":
    unittest.main()
