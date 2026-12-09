#!/usr/bin/env python3
"""备份：把两表的整行导出成一份 CSV（对应 docs/05「备份整行 CSV 是硬性交付物」）。"""
from __future__ import annotations

import csv
import os
import sys

from common import TABLES, connect


def main(db: str, out: str) -> int:
    parent = os.path.dirname(os.path.abspath(out))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = connect(db)
    written = 0
    with open(out, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["table", "row_key", "address", "county_name", "county_id", "port_address", "link_man", "phone"]
        )
        for table, key in TABLES.values():
            for row in conn.execute(f"SELECT * FROM {table}"):
                writer.writerow(
                    [
                        table,
                        row[key],
                        row["address"],
                        row["county_name"],
                        row["county_id"],
                        row["port_address"],
                        row["link_man"],
                        row["phone"],
                    ]
                )
                written += 1
    conn.close()
    if written == 0:
        print("备份失败：没有导出任何行", file=sys.stderr)
        return 2
    print(f"备份完成：{out}（{written} 行）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
