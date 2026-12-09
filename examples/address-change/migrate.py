#!/usr/bin/env python3
"""执行地址修改（套路 A）：三档范围、双保险 WHERE、默认预演。

纪律：
- 不带 --execute 只打印将执行的 UPDATE，绝不写库；
- WHERE 同时带主键与「旧地址密文」，即使并发改动也不会误改他人；
- 影响行数必须等于该档位预期，否则整批回滚并退出 2。
"""
from __future__ import annotations

import sys

from common import ENCRYPTED_FIELDS, NEW, OLD, connect, enc, scope_targets


def main(db: str, scope: str, execute: bool) -> int:
    targets = scope_targets(scope)
    if not targets:
        print("该档位不改数据（音基侧/快照保持原样），无需执行")
        return 0

    old_values = [enc(OLD[field]) for field in ENCRYPTED_FIELDS]
    new_values = [enc(NEW[field]) for field in ENCRYPTED_FIELDS]
    conn = connect(db)
    rows = []
    for table, key in targets:
        row = conn.execute(
            f"SELECT {key}, address FROM {table} WHERE address = ?", (old_values[0],)
        ).fetchone()
        if row is None:
            conn.close()
            print(f"幂等：{table} 的地址已不是旧址密文，无需变更", file=sys.stderr)
            return 0
        rows.append((table, key, row[key]))

    sql_tpl = (
        "UPDATE {table} SET address=?, county_name=?, county_id=?, port_address=? "
        "WHERE {key}=? AND address=?"
    )
    print(f"将更新 {len(rows)} 行（范围：{scope}）：")
    for table, key, value in rows:
        print(f"  {table} WHERE {key}={value} AND address=<旧址密文>")

    if not execute:
        print("预演完成：未写库（加 --execute 才真正执行）")
        conn.close()
        return 0

    try:
        with conn:
            for table, key, value in rows:
                cursor = conn.execute(
                    sql_tpl.format(table=table, key=key),
                    (*new_values, value, old_values[0]),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(f"{table} 影响行数 {cursor.rowcount} ≠ 1，整批回滚")
    except Exception as exc:  # noqa: BLE001 - 演示脚本，任何异常都回滚并报错
        conn.rollback()
        conn.close()
        print(f"执行失败，已回滚：{exc}", file=sys.stderr)
        return 2
    conn.close()
    print(f"执行完成：{len(rows)} 行已更新")
    return 0


if __name__ == "__main__":
    execute = "--execute" in sys.argv
    args = [item for item in sys.argv[1:] if not item.startswith("--")]
    sys.exit(main(args[0], args[1], execute))
