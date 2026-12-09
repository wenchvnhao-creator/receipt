"""核心层纯度测试：零第三方依赖、零网络调用（G-01/G-02，N15/ST-015 的机制保障）。

做法是解析 core/ 下所有源文件的 import，与标准库白名单比对。
比"人工检查一遍"可靠：新增一行 import socket 就会红。
"""

from __future__ import annotations

import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(ROOT, "core")
REPORT_DIR = os.path.join(ROOT, "report")
ADAPTER_DIR = os.path.join(ROOT, "adapters")
RUNNER_DIR = os.path.join(ROOT, "runner")
LAYER_DIRS = (CORE_DIR, REPORT_DIR, ADAPTER_DIR, RUNNER_DIR)
# 本项目内部的包名：允许层间引用（report/adapters/runner 可依赖 core，反过来不行）
PROJECT_ROOTS = {"core", "report", "adapters", "runner"}

# core/ 允许出现的顶层模块。刻意不含 urllib、http、socket、ssl、requests 等。
ALLOWED_ROOTS = {
    "__future__",
    "json",
    "os",
    "sys",
    "shutil",
    "dataclasses",
    "datetime",
    "hashlib",
    "io",
    "shlex",
    "contextlib",
    "fcntl",
    "msvcrt",
    "subprocess",
    "time",
    "zipfile",
    "csv",
    "re",
    "typing",
}

FORBIDDEN_ROOTS = {
    "socket",
    "ssl",
    "urllib",
    "http",
    "requests",
    "httpx",
    "aiohttp",
    "ftplib",
    "smtplib",
    "telnetlib",
    "subprocess",
    "sqlite3",
    "psycopg2",
    "pymysql",
    "yaml",
    "numpy",
    "pandas",
    "docx",
}


def core_files():
    for directory in LAYER_DIRS:
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if name.endswith(".py"):
                yield os.path.join(directory, name)


def imported_roots(path):
    with open(path, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 相对导入（from . import gate）不算外部依赖
                continue
            if node.module:
                roots.add(node.module.split(".")[0])
    return roots


class PurityTests(unittest.TestCase):
    def test_core_imports_are_stdlib_only(self):
        offenders = []
        for path in core_files():
            extra = imported_roots(path) - ALLOWED_ROOTS - PROJECT_ROOTS
            if extra:
                offenders.append(f"{os.path.basename(path)}: {sorted(extra)}")
        self.assertEqual(offenders, [], "core/ 出现了白名单外的依赖：" + "；".join(offenders))

    def test_no_network_or_db_imports(self):
        hits = []
        for path in core_files():
            forbidden = set(FORBIDDEN_ROOTS)
            if path.startswith(RUNNER_DIR):
                # runner 是唯一允许起子进程的层；联网/连库仍然禁止
                forbidden.discard("subprocess")
            bad = imported_roots(path) & forbidden
            if bad:
                hits.append(f"{os.path.basename(path)}: {sorted(bad)}")
        self.assertEqual(hits, [], "不得联网或连库（runner 只允许 subprocess）：" + "；".join(hits))

    def test_core_does_not_import_upwards(self):
        """依赖方向单向：core 不得依赖 report / adapters（否则层就反了）。"""
        for path in core_files():
            if not path.startswith(CORE_DIR):
                continue
            roots = imported_roots(path)
            self.assertNotIn("report", roots, os.path.basename(path))
            self.assertNotIn("adapters", roots, os.path.basename(path))
            self.assertNotIn("runner", roots, os.path.basename(path))

    def test_adapters_do_not_import_report(self):
        for path in core_files():
            if not path.startswith(ADAPTER_DIR):
                continue
            self.assertNotIn("report", imported_roots(path), os.path.basename(path))

    def test_core_has_no_cli_surface(self):
        """argparse 只允许出现在 cli.py，机制层不得自带命令行。"""
        for path in core_files():
            self.assertNotIn("argparse", imported_roots(path), os.path.basename(path))

    def test_core_files_are_ascii_code_with_chinese_docstrings(self):
        """代码标识符保持英文，中文只出现在文档字符串与提示语里（便于国际社区维护）。"""
        for path in core_files():
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    self.assertTrue(
                        node.name.isascii(), f"{os.path.basename(path)}: {node.name} 应为英文标识符"
                    )

    def test_python_version_floor(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 8), "核心层按 Python 3.8+ 编写")


if __name__ == "__main__":
    unittest.main()
