"""套路 A（证书邮寄地址修改）的合成演练：公共常量与可逆编码。

说明：真实业务里地址字段是 AES 密文，本演练用「异或 + base64」模拟可逆密文，
只为演示「不能 LIKE、必须解密回读、旧密文写进 WHERE」这三条纪律，不涉及真实加密。
所有数据均为合成样本，不含任何真实考生信息。
"""
from __future__ import annotations

import base64
import sqlite3

KEY = b"receipt-demo-key"

# 三档范围（与 docs/05 套路 A 一一对应）
SCOPE_MAIN = "record-only"                 # 只改主档
SCOPE_BOTH = "record-and-snapshot"         # 主档 + 报名快照
SCOPE_NONE = "no-change"                   # 不改数据（音基侧不动）

OLD = {
    "address": "北京市/北京城区/旧区旧路 1 号",
    "county_name": "北京城区",
    "county_id": "110102",
    "port_address": "北京市/北京城区/旧区旧路 1 号",
}
NEW = {
    "address": "北京市/北京城区/新区新路 2 号",
    "county_name": "北京城区",
    "county_id": "110102",
    "port_address": "北京市/北京城区/新区新路 2 号",
}

ENCRYPTED_FIELDS = ("address", "county_name", "county_id", "port_address")
TABLES = {"main": ("examinee", "id"), "snapshot": ("examinee_registration", "register_id")}

EXAMINEE_ID = 418388
REGISTER_ID = 990001


def enc(value: str) -> str:
    raw = bytes(byte ^ KEY[index % len(KEY)] for index, byte in enumerate(value.encode("utf-8")))
    return base64.b64encode(raw).decode("ascii")


def dec(blob: str) -> str:
    raw = base64.b64decode(blob.encode("ascii"))
    return bytes(byte ^ KEY[index % len(KEY)] for index, byte in enumerate(raw)).decode("utf-8")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def scope_targets(scope: str):
    """把口径档位映射成要改的表；未知档位直接报错，不做默认全改。"""
    if scope == SCOPE_BOTH:
        return list(TABLES.values())
    if scope == SCOPE_MAIN:
        return [TABLES["main"]]
    if scope == SCOPE_NONE:
        return []
    raise SystemExit(f"未知影响范围档位：{scope!r}（可用：{SCOPE_BOTH} / {SCOPE_MAIN} / {SCOPE_NONE}）")


def expected_verdict(scope: str) -> dict:
    """回读时每张表应该是什么样：True = 已改成新址，False = 应保持旧值。"""
    if scope == SCOPE_BOTH:
        return {"examinee": True, "examinee_registration": True}
    if scope == SCOPE_MAIN:
        return {"examinee": True, "examinee_registration": False}
    if scope == SCOPE_NONE:
        return {"examinee": False, "examinee_registration": False}
    raise SystemExit(f"未知影响范围档位：{scope!r}")
