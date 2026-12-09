#!/usr/bin/env python3
"""生成 MANIFEST.sha256（可直接用 `shasum -a 256 -c MANIFEST.sha256` 校验）。

为什么需要它：哈希清单以前是手工敲的，发布时容易漏文件或算错路径。
现在清单由脚本生成，排序稳定、排除项统一，打包/备份都用同一套规则。

用法：
  python3 tools/make_manifest.py                     # 对当前目录生成 MANIFEST.sha256
  python3 tools/make_manifest.py ~/Desktop/backup -o ~/Desktop/backup/MANIFEST.sha256
  python3 tools/make_manifest.py --exclude examples/demo --exclude dist
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
from typing import Iterable, List, Sequence, Set

DEFAULT_EXCLUDES = (
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    "data",
    "receipts",
    "var",
    "build",
    "dist",
    ".venv",
    "examples/demo",
)
EXCLUDE_SUFFIXES = (".pyc", ".lock", ".egg-info")
SKIP_NAMES = {"MANIFEST.sha256", ".DS_Store"}


def _is_excluded(rel: str, excludes: Set[str]) -> bool:
    parts = rel.split("/")
    if any(part in excludes for part in parts):
        return True
    return any(rel == item or rel.startswith(item + "/") for item in excludes)


def iter_files(root: Path, excludes: Set[str]) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(dirnames)
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        if rel_dir == ".":
            rel_dir = ""
        dirnames[:] = [name for name in dirnames
                       if not _is_excluded((rel_dir + "/" + name).lstrip("/"), excludes)]
        for name in sorted(filenames):
            rel = (rel_dir + "/" + name).lstrip("/")
            if name in SKIP_NAMES or _is_excluded(rel, excludes):
                continue
            if name.endswith(EXCLUDE_SUFFIXES):
                continue
            yield Path(dirpath) / name


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(root: Path, excludes: Sequence[str]) -> List[str]:
    exclude_set = set(DEFAULT_EXCLUDES) | set(excludes)
    rows = []
    for path in iter_files(root, exclude_set):
        rows.append(f"{sha256(path)}  {path.relative_to(root).as_posix()}")
    rows.sort(key=lambda line: line.split("  ", 1)[1])
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 sha256 清单")
    parser.add_argument("root", nargs="?", default=".", help="要生成清单的目录")
    parser.add_argument("-o", "--out", help="输出文件（默认 <root>/MANIFEST.sha256）")
    parser.add_argument("--exclude", action="append", default=[], help="额外排除（相对路径前缀或目录名）")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"不是目录：{root}")
    out = Path(args.out) if args.out else root / "MANIFEST.sha256"
    rows = build(root, args.exclude)
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"已生成 {out}（{len(rows)} 个文件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
