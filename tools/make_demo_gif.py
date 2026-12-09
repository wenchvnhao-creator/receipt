#!/usr/bin/env python3
"""生成 README 用的 10 秒终端演示 GIF。

画面是合成的终端渲染（不是录屏），但每一行文字都来自真实命令输出
（见 tools/demo_transcript.txt：由 sandbox 里实际跑 `receipt run` 与 `ledger` 得到，
长路径已归一化成 `receipts/...`）。改文案或命令后重跑本脚本即可重新生成。

用法：python3 tools/make_demo_gif.py [--out docs/demo.gif]
依赖：Pillow（本机已有；仓库运行时零依赖，本脚本仅开发期用）
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 960, 600
PAD = 22
LINE_H = 23
FONT_SIZE = 14
BG = (13, 17, 23)
BAR = (22, 27, 34)
FG = (201, 209, 217)
DIM = (139, 148, 158)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
YELLOW = (210, 168, 56)
BLUE = (88, 166, 255)
CURSOR = (88, 166, 255)

FONT_CANDIDATES = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
]

# (文本, 颜色)
LINES: List[Tuple[str, Tuple[int, int, int]]] = [
    ('$ receipt run --intent "修复名称" --rollback "按备份改回" \\', DIM),
    ('    --scope record-only -- python3 migrate.py', FG),
    ("× 被拒绝，未执行：缺少必要证据：备份（--backup + --backup-to）、回读（--verify）", RED),
    ("  → 回执 receipts/T-20261209-001.md（拒绝也留痕）", DIM),
    ("", FG),
    ('$ receipt run --intent "修复名称" \\', DIM),
    ('    --precheck "python3 precheck.py" --expect-hits 1 \\', FG),
    ('    --backup "python3 backup.py" --backup-to b.csv \\', FG),
    ('    --verify "python3 verify.py" --rollback "按 b.csv 改回" \\', FG),
    ("    --scope record-only -- python3 migrate.py", FG),
    ("√ 干跑：已预检+备份，未执行（加 --execute 才真正执行）", GREEN),
    ("  备份指纹：sha256 309936b0…", DIM),
    ("", FG),
    ("$ receipt run ... --execute --by ops01", DIM),
    ("√ 成功闭环：已完成并闭环", GREEN),
    ("  回执 receipts/T-20261209-003.md", DIM),
    ("", FG),
    ("$ receipt ledger --store ./receipts.jsonl", DIM),
    ("| 12-09 | 命令行 | 修复名称 | 范围：只改数据；验证：回读一致；", FG),
    ("  备份/回滚：b.csv / 按 b.csv 改回 | 已完成 | 是 | 0.1h |", FG),
    ("", FG),
    ("同一条命令：没有备份不让跑，没有回读不算完成。", YELLOW),
]

TICK_MS = 50          # 时间轴精度
TOTAL_MS = 10000      # 10 秒
REVEAL_MS = 7600      # 前 7.6 秒逐行出现，之后保持


def load_font() -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, FONT_SIZE)
    return ImageFont.load_default()


def clip(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def frame(visible: int, cursor_on: bool, font) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, WIDTH, 38], fill=BAR)
    for index, color in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        draw.ellipse([PAD + index * 22, 14, PAD + index * 22 + 11, 25], fill=color)
    draw.text((WIDTH // 2 - 40, 11), "receipt — run", fill=DIM, font=font)

    y = 58
    last_line = ""
    for index, (text, color) in enumerate(LINES[:visible]):
        shown = clip(draw, text, font, WIDTH - PAD * 2)
        draw.text((PAD, y), shown, fill=color, font=font)
        last_line = shown
        y += LINE_H
    if cursor_on and visible > 0:
        x = PAD + draw.textlength(last_line, font=font) + 2
        draw.rectangle([x, y - LINE_H + 2, x + 8, y - 4], fill=CURSOR)
    return image


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "demo.gif"))
    args = parser.parse_args(argv)

    font = load_font()
    total = len(LINES)

    # 按时间轴生成"有变化才成帧"的序列，并记录每帧时长；避免优化把保持帧合并后丢时间。
    images: List[Image.Image] = []
    durations: List[int] = []
    last_key = None
    tick = 0
    while tick * TICK_MS < TOTAL_MS:
        ms = tick * TICK_MS
        visible = total if ms >= REVEAL_MS else max(1, round((ms + TICK_MS) * total / REVEAL_MS))
        key = visible
        if key != last_key:
            images.append(frame(visible, True, font))
            durations.append(TICK_MS)
            last_key = key
        else:
            durations[-1] += TICK_MS
        tick += 1

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    images[0].save(
        args.out,
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=2,
    )
    size = os.path.getsize(args.out)
    print(f"已生成 {args.out}（{len(images)} 帧，{sum(durations) / 1000:.1f}s，{size / 1024:.0f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
