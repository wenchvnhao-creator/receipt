#!/usr/bin/env python3
"""回读：确认没有残留的空格，且数据可解析。

退出码：0 = 回读一致；1 = 有残留。
"""
import json
import sys


def main(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    dirty = [item for item in data["items"] if " " in str(item.get("name", ""))]
    if dirty:
        print(f"仍有 {len(dirty)} 条未规范化", file=sys.stderr)
        return 1
    print(f"回读一致：{len(data['items'])} 条全部规范")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
