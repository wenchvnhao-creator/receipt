#!/usr/bin/env python3
"""要执行的危险动作（示例）：把 name 里的空格换成下划线。

幂等：已经规范化的数据不会被再改一遍。
"""
import json
import sys


def main(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    changed = 0
    for item in data["items"]:
        name = str(item.get("name", ""))
        normalized = name.replace(" ", "_")
        if normalized != name:
            item["name"] = normalized
            changed += 1
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    print(f"已规范化 {changed} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
