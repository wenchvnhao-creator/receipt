#!/usr/bin/env python3
"""零安装入口：把 src 加进路径后调用真正的 CLI（保留 `python3 cli.py` 的用法）。"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from receipt_kit.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
