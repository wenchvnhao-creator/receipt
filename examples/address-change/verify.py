#!/usr/bin/env python3
"""解密回读：按档位核对每一处地址是否为目标值。

退出码：0 = 全部一致；1 = 有不一致（调用方不应闭环）。
"""
from __future__ import annotations

import sys

from common import ENCRYPTED_FIELDS, NEW, OLD, TABLES, connect, dec, expected_verdict


def main(db: str, scope: str) -> int:
    expected = expected_verdict(scope)
    conn = connect(db)
    failures = 0
    for table, _key in TABLES.values():
        row = conn.execute(f"SELECT * FROM {table}").fetchone()
        want_new = expected[table]
        target = NEW if want_new else OLD
        checks = []
        for field in ENCRYPTED_FIELDS:
            current = dec(row[field])
            ok = current == target[field]
            checks.append(f"{field}{'✔' if ok else '❌'}")
            if not ok:
                failures += 1
        print(f"  {table}（{'应改' if want_new else '应保持旧值'}）：" + " ".join(checks))
    conn.close()
    if failures:
        print(f"回读不一致：{failures} 处与预期不符", file=sys.stderr)
        return 1
    print(f"回读一致：{len(TABLES)} 张表均符合「{scope}」档位预期")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
