#!/usr/bin/env python3
"""备份：把待改文件整份复制到指定路径（真实场景里对应整行 CSV 导出）。"""
import os
import shutil
import sys


def main(source: str, target: str) -> int:
    shutil.copy2(source, target)
    if not os.path.exists(target) or os.path.getsize(target) == 0:
        print("备份失败：产物不存在或为空", file=sys.stderr)
        return 2
    print(f"备份完成：{target}（{os.path.getsize(target)} 字节）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
