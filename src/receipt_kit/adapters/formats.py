"""A1 adapters：各平台导出格式 → 统一中间格式（M4）。

统一中间格式就是 parser 认识的聊天文本：

    2026-12-09 10:02 说话人：内容

适配器只做"翻译"，不做判类型、不做脱敏——那两件事分别归 classifier 与 redact，
保持一条数据通路，避免每个平台各写一套逻辑。
"""

from __future__ import annotations

import csv
import io
import json
from typing import Callable, Dict, List, Sequence

from receipt_kit.core.parser import parse_messages


class AdapterError(ValueError):
    """导出文件不符合预期格式。必须带行号或列名，便于人去修。"""


TIME_KEYS = ("time", "at", "timestamp", "datetime", "时间", "时间戳")
SPEAKER_KEYS = ("speaker", "from", "user", "nick", "昵称", "说话人", "发送人")
TEXT_KEYS = ("text", "content", "message", "内容", "消息")


def _pick(row: Dict[str, str], keys: Sequence[str], label: str, line: int) -> str:
    for key in keys:
        if key in row:
            return row[key]
    raise AdapterError(f"第 {line} 行缺少{label}列（可接受列名：{' / '.join(keys)}）")


def convert_csv(text: str) -> str:
    """CSV：表头至少包含 时间/说话人/内容 三列（支持中英文列名）。"""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise AdapterError("CSV 没有表头：至少需要 时间、说话人、内容 三列")
    rows = [
        {key.lower(): (value or "") for key, value in row.items() if key}
        for row in reader
    ]
    if not rows:
        raise AdapterError("CSV 只有表头，没有数据行")

    lines: List[str] = []
    for offset, row in enumerate(rows, start=2):
        at = _pick(row, TIME_KEYS, "时间", offset).strip()
        speaker = _pick(row, SPEAKER_KEYS, "说话人", offset).strip()
        content = _pick(row, TEXT_KEYS, "内容", offset).strip()
        if not at or not content:
            raise AdapterError(f"第 {offset} 行的时间或内容为空")
        lines.append(f"{at} {speaker or '未知'}：{content}")
    return "\n".join(lines) + "\n"


def convert_jsonl(text: str) -> str:
    """JSON Lines：每行一个对象，含 at/speaker/text（或中文键）。"""
    lines: List[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AdapterError(f"第 {number} 行不是合法 JSON：{exc.msg}") from exc
        if not isinstance(record, dict):
            raise AdapterError(f"第 {number} 行不是对象")
        lowered = {str(key).lower(): value for key, value in record.items()}
        at = str(_pick(lowered, TIME_KEYS, "时间", number) or "").strip()
        speaker = str(_pick(lowered, SPEAKER_KEYS, "说话人", number) or "").strip()
        content = str(_pick(lowered, TEXT_KEYS, "内容", number) or "").strip()
        if not at or not content:
            raise AdapterError(f"第 {number} 行的时间或内容为空")
        lines.append(f"{at} {speaker or '未知'}：{content}")
    if not lines:
        raise AdapterError("JSONL 里没有可用的消息行")
    return "\n".join(lines) + "\n"


CONVERTERS: Dict[str, Callable[[str], str]] = {
    "csv": convert_csv,
    "jsonl": convert_jsonl,
}
FORMATS = tuple(CONVERTERS)


def convert(text: str, source_format: str, tz_offset: str = "+08:00", assume_year=None) -> str:
    """转换 → 解析 → **重新序列化成自包含的统一文本**。

    重新序列化的意义：原始导出里可能是"12-09 10:02"这种缺年份的时间，
    直接透传会让下游每个命令都要再带 --year。这里一次补齐成带年份与时区的 ISO，
    产物因此是自包含的。解析失败即报错，不会产出半成品。
    """
    converter = CONVERTERS.get(source_format)
    if converter is None:
        raise AdapterError(f"未知导出格式：{source_format!r}；可用：{' / '.join(FORMATS)}")
    raw = converter(text)
    messages = parse_messages(raw, tz_offset=tz_offset, assume_year=assume_year)
    return "\n".join(f"{message.at} {message.speaker}：{message.text}" for message in messages) + "\n"
