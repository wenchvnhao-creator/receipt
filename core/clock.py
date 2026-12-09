"""时间工具：统一输出带年份与时区偏移的 ISO 8601 字符串。

修复的既有缺陷：旧台账 `_DATE_RE = ^\\d{2}-\\d{2}$` 不带年份，跨年统计必然出错。
本模块只允许带年份的完整时间戳，不给"月-日"留下任何入口。
"""

from __future__ import annotations

from datetime import datetime


def now_iso() -> str:
    """当前本地时间，形如 2026-12-09T11:40:00+08:00。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def require_iso(value: str) -> str:
    """校验一个时间戳是否带年份与时区；不合规即抛 ValueError。"""
    if not isinstance(value, str) or not value:
        raise ValueError("时间戳不能为空")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"无法解析时间戳：{value!r}（需 ISO 8601，如 2026-12-09T11:40:00+08:00）") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"时间戳缺少时区偏移：{value!r}")
    if parsed.year < 1000:
        raise ValueError(f"时间戳缺少年份：{value!r}")
    return value
