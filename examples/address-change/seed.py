#!/usr/bin/env python3
"""建一个全合成的演示库（两表一行）。--force 会重建。"""
from __future__ import annotations

import os
import sys

from common import ENCRYPTED_FIELDS, EXAMINEE_ID, OLD, REGISTER_ID, connect, enc


def main(db: str, force: bool = False) -> int:
    if force and os.path.exists(db):
        os.remove(db)
    conn = connect(db)
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS examinee ("
            "id INTEGER PRIMARY KEY, address TEXT, county_name TEXT, county_id TEXT, "
            "port_address TEXT, link_man TEXT, phone TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS examinee_registration ("
            "register_id INTEGER PRIMARY KEY, examinee_id INTEGER, address TEXT, "
            "county_name TEXT, county_id TEXT, port_address TEXT, link_man TEXT, phone TEXT)"
        )
        values = [enc(OLD[field]) for field in ENCRYPTED_FIELDS]
        conn.execute(
            "INSERT OR REPLACE INTO examinee VALUES (?,?,?,?,?,?,?)",
            (EXAMINEE_ID, *values, "示例联系人", "000-0000"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO examinee_registration VALUES (?,?,?,?,?,?,?,?)",
            (REGISTER_ID, EXAMINEE_ID, *values, "示例联系人", "000-0000"),
        )
    conn.close()
    print(f"演示库就绪：{db}（考生 {EXAMINEE_ID}，两处地址均为旧址密文）")
    return 0


if __name__ == "__main__":
    force = "--force" in sys.argv
    args = [item for item in sys.argv[1:] if not item.startswith("--")]
    sys.exit(main(args[0], force=force))
