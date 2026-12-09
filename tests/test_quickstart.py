"""「陌生人 10 分钟跑通全链」的可执行代理：在干净副本里跑 quickstart.sh。

人跑 10 分钟这件事没法在测试里计时，但可以验证同一串命令在**没有网络、没有安装依赖、
没有历史产物**的干净副本里一次跑通并产出全部交付物。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKIP_DIRS = {".git", "__pycache__", "data", "demo", ".dsh"}


def _ignore(directory, names):
    return [name for name in names if name in SKIP_DIRS or name.endswith(".pyc")]


class QuickstartTests(unittest.TestCase):
    def test_quickstart_in_clean_copy(self):
        tmp = tempfile.mkdtemp(prefix="servicetrail-quickstart-")
        try:
            target = os.path.join(tmp, "servicetrail")
            shutil.copytree(ROOT, target, ignore=_ignore)
            work = os.path.join(tmp, "work")
            env = dict(os.environ)
            env["SERVICETRAIL_QUICKSTART_SKIP_TESTS"] = "1"  # 避免套娃执行整个测试集
            result = subprocess.run(
                ["bash", "quickstart.sh", work],
                cwd=target,
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-3000:])
            self.assertIn("全链跑通", result.stdout)
            for name in ("月报.md", "月报.docx", "tickets.jsonl", "台账.md", "receipts", "receipts.jsonl"):
                self.assertTrue(
                    os.path.exists(os.path.join(work, name)), f"缺少产物：{name}"
                )
            receipt_dir = os.path.join(work, "receipts")
            self.assertTrue(
                any(name.endswith(".md") for name in os.listdir(receipt_dir)),
                "缺少回执文件",
            )
            with open(os.path.join(work, "月报.md"), encoding="utf-8") as handle:
                report = handle.read()
            self.assertIn("数字出处", report)
            self.assertIn("工单总数", report)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
