#!/usr/bin/env python3
"""只读预检：数一数「仍挂着旧址密文」的行数，是否符合该档位的预期。

退出码：0 = 符合预期；2 = 不符合（防呆预检失败，调用方应中止，不写库）。
"""
from __future__ import annotations

import sys

from common import OLD, connect, dec, enc, scope_targets


def main(db: str, scope: str) -> int:
    tables = scope_targets(scope)
    expected = len(tables)
    conn = connect(db)
    total = 0
    for table, key in tables:
        rows = conn.execute(f"SELECT {key}, address FROM {table}").fetchall()
        hits = [row[key] for row in rows if row["address"] == enc(OLD["address"])]
        total += len(hits)
        print(f"  {table}：命中 {len(hits)} 行（{hits}）")
    conn.close()
    print(f"合计命中 {total} 行，该档位期望 {expected} 行")
    print(f"hits={total}")  # 机器可读约定：声明 --expect-hits 后必须与此值相等
    if total != expected:
        print("预检不符合预期：中止，不写库", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]) if len(sys.argv) > 2 else main(sys.argv[1], "record-and-snapshot"))
