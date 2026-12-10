#!/usr/bin/env python3
"""推送前检查：commit 信息与 tag 信息里不得出现客户词表。

背景：一次真实教训——代码内容脱敏干净了，但 commit 信息里把被去掉的业务词汇逐条列了出来，
等于把业务属性原样留在公开历史里。强推也清不掉旧对象，所以必须推送前检查。

用法：
  python3 tools/check_history.py --deny-file ../release-deny.txt
  python3 tools/check_history.py --deny-file ../release-deny.txt --root .

词表放在仓库外（与 release_check 同一份）。命中只报提交号与位置，不回显词条本身。
退出码：0 = 干净；1 = 命中；2 = 用法错误。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple


def _texts(root: Path) -> List[Tuple[str, str, str]]:
    """返回 [(sha, 类型, 全文)]，类型为 commit 或 tag。"""
    out: List[Tuple[str, str, str]] = []
    log = subprocess.run(
        ["git", "-C", str(root), "log", "--all", "--format=%H%x00%B%x00"],
        capture_output=True, text=True, check=True,
    ).stdout
    parts = log.split("\x00")
    for index in range(0, len(parts) - 1, 2):
        sha = parts[index].strip()
        body = parts[index + 1]
        if sha:
            out.append((sha, "commit", body))
    tags = subprocess.run(
        ["git", "-C", str(root), "for-each-ref", "--format=%(refname:short)%00%(contents)", "refs/tags"],
        capture_output=True, text=True, check=True,
    ).stdout
    for line in tags.splitlines():
        if "\x00" not in line:
            continue
        name, body = line.split("\x00", 1)
        out.append((name, "tag", body))
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="检查 commit/tag 信息是否含客户词")
    parser.add_argument("--deny-file", required=True, help="客户词表（每行一个词，仓库外）")
    parser.add_argument("--root", default=".", help="git 仓库目录")
    args = parser.parse_args(argv)

    deny_path = Path(args.deny_file)
    if not deny_path.is_file():
        print(f"词表不存在：{deny_path}", file=sys.stderr)
        return 2
    terms = [line.strip() for line in deny_path.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.strip().startswith("#")]
    if not terms:
        print("词表为空，跳过检查")
        return 0

    hits = []
    for sha, kind, body in _texts(Path(args.root)):
        matched = [term for term in terms if term in body]
        if matched:
            hits.append((sha, kind, len(matched)))

    if not hits:
        print(f"提交信息检查通过：{len(terms)} 条词表，0 命中")
        return 0
    print(f"发现 {len(hits)} 条提交/标签信息含客户词（词条不回显）：")
    for sha, kind, count in hits:
        print(f"  {kind} {sha[:12]}：命中 {count} 条")
    return 1


if __name__ == "__main__":
    sys.exit(main())
