"""版本号与文档一致性：setup.cfg 是唯一真值，代码与 CLI 都必须跟它一致。"""

from __future__ import annotations

import configparser
import os
import subprocess
import sys
import unittest

import support
from receipt_kit import __version__


class VersionTests(unittest.TestCase):
    def test_setup_cfg_matches_code(self):
        parser = configparser.ConfigParser()
        parser.read(os.path.join(support.ROOT, "setup.cfg"), encoding="utf-8")
        declared = parser["metadata"]["version"]
        if declared.startswith("attr:"):
            self.assertEqual(declared.replace(" ", ""), "attr:receipt_kit.__version__")
        else:
            self.assertEqual(declared, __version__)

    def test_cli_version_uses_same_value(self):
        result = subprocess.run(
            [sys.executable, os.path.join(support.ROOT, "cli.py"), "--version"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn(f"receipt {__version__}", result.stdout)


if __name__ == "__main__":
    unittest.main()
