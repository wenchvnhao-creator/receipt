#!/usr/bin/env python3
"""发布前自检：客户标识 + PII。

规则来源：D-1 决策（2026-12-09，项目所有人确认）——
  ① 从零重写的 receipt 核心代码可按 Apache-2.0 发布；
  ② 方法论/机制以泛化形式公开；
  ③ 客户系统细节（表名、批次号、目录名、真实事故、地区规则）不得出现。

因此「客户标识词表」放在仓库**外部**（--deny-file），本文件不写任何客户标识；
PII 用通用规则检测（证件号校验位 + 手机号），与 core.redact 共用同一实现。
合成测试数据用 --allow-pii-file 豁免，并在文件里注明「合成样本」。

退出码：0 = 可发布；1 = 有 FAIL（阻断）；2 = 用法错误。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from receipt_kit.core.redact import find_id_cards, find_phones  # noqa: E402

SKIP_DIRS = {
    ".git",
    "__pycache__",
    "data",
    "receipts",
    "build",
    "dist",
    ".venv",
    "node_modules",
}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".json",
    ".sh",
    ".txt",
    ".toml",
    ".cfg",
    ".ini",
    ".yml",
    ".yaml",
    ".js",
    ".mjs",
    ".html",
    ".css",
}
# 行业通用词：不是客户标识，只提示。若要做到彻底与来源切割，可以逐步替换。
WARN_TERMS = ("考生", "考级")
DEFAULT_ALLOW_FILE = Path(__file__).resolve().parent / "pii-allowlist.txt"


class Finding:
    __slots__ = ("path", "line", "rule", "detail")

    def __init__(self, path: str, line: int, rule: str, detail: str):
        self.path = path
        self.line = line
        self.rule = rule
        self.detail = detail

    def describe(self) -> str:
        return f"{self.path}:{self.line}  [{self.rule}]  {self.detail}"

    def to_dict(self) -> dict:
        return {"path": self.path, "line": self.line, "rule": self.rule, "detail": self.detail}


def _read_lines(path: Optional[str]) -> List[str]:
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"词表文件不存在：{path}")
    return [
        line.strip()
        for line in p.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def load_allow(path: Optional[str]) -> Set[str]:
    """白名单允许用空格断开数字（避免被敏感扫描器误判），读入时统一去掉空白。"""
    values: Set[str] = set()
    for item in _read_lines(path or str(DEFAULT_ALLOW_FILE)):
        values.add("".join(item.split()))
    return values


def _mask_id(value: str) -> str:
    return f"{value[:4]}{'*' * 10}{value[-3:]}"


def _mask_phone(value: str) -> str:
    return f"{value[:3]}{'*' * 4}{value[-4:]}"


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def scan_path(root: Path, deny_terms: Sequence[str], allow_pii: Set[str]) -> Tuple[List[Finding], List[Finding]]:
    fails: List[Finding] = []
    warns: List[Finding] = []
    lowered_deny = [(term, term.lower()) for term in deny_terms]
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            try:
                rel = str(path.relative_to(root))
            except ValueError:
                rel = str(path)
            if rel.endswith("tools/release_check.py"):
                continue  # 本文件是"客户词/PII 检测器"自身，不把自己的词表与示例算进告警
            for start, _end, value in find_id_cards(text):
                if value in allow_pii:
                    continue
                fails.append(Finding(rel, _line_of(text, start), "PII:证件号", _mask_id(value)))
            for start, _end, value in find_phones(text):
                if value in allow_pii:
                    continue
                fails.append(Finding(rel, _line_of(text, start), "PII:手机号", _mask_phone(value)))
            lowered = text.lower()
            for term, low in lowered_deny:
                if not low:
                    continue
                for number, line in enumerate(text.splitlines(), start=1):
                    if low in line.lower():
                        fails.append(Finding(rel, number, f"客户标识:{term}", "（命中，值不打印）"))
                        break
            for term in WARN_TERMS:
                if term in text:
                    for number, line in enumerate(text.splitlines(), start=1):
                        if term in line:
                            warns.append(Finding(rel, number, f"行业词:{term}", "（仅提示）"))
                            break
    return fails, warns


def render(root: Path, fails: List[Finding], warns: List[Finding], limit: int, as_json: bool) -> None:
    if as_json:
        print(json.dumps(
            {
                "root": str(root),
                "fail": [item.to_dict() for item in fails],
                "warn": [item.to_dict() for item in warns],
            },
            ensure_ascii=False,
            indent=2,
        ))
        return
    print(f"发布自检：{root}")
    print(f"  FAIL {len(fails)} 处｜WARN {len(warns)} 处")
    for item in fails[:limit]:
        print(f"  ✗ {item.describe()}")
    if len(fails) > limit:
        print(f"  … 另有 {len(fails) - limit} 处 FAIL 未列出")
    for item in warns[:limit]:
        print(f"  ! {item.describe()}")
    if len(warns) > limit:
        print(f"  … 另有 {len(warns) - limit} 处 WARN 未列出")
    if fails:
        print("结论：不可发布——先处理 FAIL（客户标识与 PII 均为阻断项）")
    else:
        print("结论：可发布（WARN 仅为行业通用词，不阻断）")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="receipt 发布前自检：客户标识 + PII")
    parser.add_argument("root", nargs="?", default=".", help="要扫描的目录（默认当前目录）")
    parser.add_argument("--deny-file", help="客户标识词表（放在仓库外，一行一个）")
    parser.add_argument("--allow-pii-file", help="合成 PII 豁免清单（一行一个）")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.add_argument("--max", type=int, default=50, help="最多打印多少条")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"不是目录：{root}")
    deny_terms = _read_lines(args.deny_file)
    allow_pii = load_allow(args.allow_pii_file)
    fails, warns = scan_path(root, deny_terms, allow_pii)
    render(root, fails, warns, max(1, args.max), args.json)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
