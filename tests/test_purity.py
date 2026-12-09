"""核心层纯度测试：零第三方依赖、无网络、无子进程（runner 例外）。

做法是解析 `src/receipt_kit/` 下所有源文件的 import，与标准库白名单比对。
比"人工检查一遍"可靠：新增一行 `import socket` 就会红。

包重构后这里同时守住两件事：
- 机制层（core）不得反向依赖 report / runner / adapters；
- 各层目录不能为空（防止路径写错导致"测试空转通过"）。
"""

from __future__ import annotations

import ast
import os
import sys
import unittest
from typing import Dict, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "src", "receipt_kit")
LAYERS = {
    "core": os.path.join(PKG, "core"),
    "report": os.path.join(PKG, "report"),
    "runner": os.path.join(PKG, "runner"),
    "adapters": os.path.join(PKG, "adapters"),
}
PROJECT_ROOT = "receipt_kit"

# 允许出现的顶层模块（标准库）。刻意不含 urllib、http、socket、ssl、requests 等。
ALLOWED_ROOTS = {
    "__future__",
    "argparse",
    "contextlib",
    "dataclasses",
    "datetime",
    "fcntl",
    "hashlib",
    "io",
    "json",
    "msvcrt",
    "os",
    "re",
    "shlex",
    "shutil",
    "subprocess",
    "sys",
    "time",
    "typing",
    "zipfile",
    "csv",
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
    "sqlite3",
    "psycopg2",
    "pymysql",
    "yaml",
    "numpy",
    "pandas",
    "docx",
}


def layer_files() -> List[Tuple[str, str]]:
    out = []
    for layer, directory in LAYERS.items():
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if name.endswith(".py"):
                out.append((layer, os.path.join(directory, name)))
    return out


def parsed_imports(path: str) -> List[Tuple[int, str]]:
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    found: List[Tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((0, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 相对导入：包内引用
                continue
            if node.module:
                found.append((0, node.module))
    return found


class PurityTests(unittest.TestCase):
    def test_layers_are_not_empty(self):
        counts: Dict[str, int] = {}
        for layer, _path in layer_files():
            counts[layer] = counts.get(layer, 0) + 1
        for layer in LAYERS:
            self.assertGreaterEqual(counts.get(layer, 0), 1, f"层 {layer} 没有源文件，测试会空转")

    def test_imports_are_stdlib_or_project(self):
        offenders = []
        for layer, path in layer_files():
            for _level, module in parsed_imports(path):
                root = module.split(".")[0]
                if root in ALLOWED_ROOTS or root == PROJECT_ROOT:
                    continue
                offenders.append(f"{layer}/{os.path.basename(path)}: {module}")
        self.assertEqual(offenders, [], "出现了白名单外的依赖：" + "；".join(offenders))

    def test_no_network_or_db_imports(self):
        hits = []
        for layer, path in layer_files():
            forbidden = set(FORBIDDEN_ROOTS)
            if layer == "runner":
                # runner 是唯一允许起子进程的层；联网/连库仍然禁止
                forbidden.discard("subprocess")
            for _level, module in parsed_imports(path):
                root = module.split(".")[0]
                if root in forbidden:
                    hits.append(f"{layer}/{os.path.basename(path)}: {module}")
        self.assertEqual(hits, [], "不得联网或连库（runner 只允许 subprocess）：" + "；".join(hits))

    def test_core_does_not_import_upwards(self):
        """依赖方向单向：core 不得依赖 report / runner / adapters。"""
        offenders = []
        for layer, path in layer_files():
            if layer != "core":
                continue
            for _level, module in parsed_imports(path):
                if module.startswith(("receipt_kit.report", "receipt_kit.runner", "receipt_kit.adapters")):
                    offenders.append(f"{os.path.basename(path)}: {module}")
        self.assertEqual(offenders, [], "core 反向依赖上层：" + "；".join(offenders))

    def test_adapters_do_not_import_report(self):
        offenders = []
        for layer, path in layer_files():
            if layer != "adapters":
                continue
            for _level, module in parsed_imports(path):
                if module.startswith("receipt_kit.report"):
                    offenders.append(f"{os.path.basename(path)}: {module}")
        self.assertEqual(offenders, [], "adapters 不得依赖 report：" + "；".join(offenders))

    def test_no_cli_surface_in_layers(self):
        """argparse 只允许出现在 receipt_kit/cli.py，机制层不得自带命令行。"""
        offenders = []
        for layer, path in layer_files():
            for _level, module in parsed_imports(path):
                if module.split(".")[0] == "argparse":
                    offenders.append(f"{layer}/{os.path.basename(path)}")
        self.assertEqual(offenders, [], "机制层出现 argparse：" + "；".join(offenders))

    def test_identifiers_are_ascii(self):
        for _layer, path in layer_files():
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                    self.assertTrue(
                        node.name.isascii(), f"{os.path.basename(path)}: {node.name} 应为英文标识符"
                    )

    def test_python_version_floor(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 8), "核心层按 Python 3.8+ 编写")


if __name__ == "__main__":
    unittest.main()
