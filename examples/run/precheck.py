#!/usr/bin/env python3
"""预检（只读）：数一数有多少条需要规范化。

退出码即语义：0 = 有且只有 1 条待改（与 --expect-hits 对齐）；1 = 数量不符。
"""
import json
import sys


def main(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    dirty = [item for item in data["items"] if " " in str(item.get("name", ""))]
    print(f"待规范化 {len(dirty)} 条：{[item['id'] for item in dirty]}")
    print(f"hits={len(dirty)}")  # 机器可读约定：声明 --expect-hits 后必须与此值相等
    return 0 if len(dirty) == 1 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
