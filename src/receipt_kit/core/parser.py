"""C7 parser：聊天/邮件文本 → 结构化消息序列（M2）。

三条纪律：
1. 时间戳只认三种格式（ISO、中文日期、月日），月日缺年份时必须显式给 --year——
   旧台账"不带年份"的坑不在这里重犯。
2. 认不出的说话人记"未知"，不猜。
3. 不带时间戳的行视为上一条消息的续行；出现在首条消息之前的散行直接报错，不静默丢。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Optional

# 统一时间戳：年可选（ISO / 中文 / 月日），日期与时间之间可为空格或 T
TIMESTAMP_RE = re.compile(
    r"^\s*[\[［]?\s*"
    r"(?:(?P<year>\d{4})[-/年])?"
    r"(?P<month>\d{1,2})[-/月](?P<day>\d{1,2})日?"
    r"(?:\s+|T)"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?"
    r"(?P<tz>Z|[+-]\d{2}:\d{2})?"
    r"\s*[\]］]?"
)

SPEAKER_RE = re.compile(r"^(?P<speaker>[^：:\s]{1,16})\s*[：:]\s*(?P<text>.*)$")
TZ_RE = re.compile(r"^([+-])(\d{2}):(\d{2})$")

UNKNOWN_SPEAKER = "未知"


class ParseError(ValueError):
    """输入文本无法解析。必须带行号与原因，便于人去修原文。"""


@dataclass(frozen=True)
class Message:
    index: int
    at: str  # 带年份与时区的 ISO 8601
    speaker: str
    text: str
    line: int

    def first_line(self) -> str:
        return self.text.splitlines()[0] if self.text else ""


def parse_offset(value: str) -> timezone:
    match = TZ_RE.match(value or "")
    if not match:
        raise ParseError(f"时区偏移格式不对：{value!r}，应为 +08:00 这类形式")
    sign, hours, minutes = match.groups()
    delta = timedelta(hours=int(hours), minutes=int(minutes))
    return timezone(-delta if sign == "-" else delta)


def _build_message(
    match: re.Match,
    remainder: str,
    index: int,
    line: int,
    offset: timezone,
    assume_year: Optional[int],
) -> Message:
    year_text = match.group("year")
    if year_text:
        year = int(year_text)
    elif assume_year is not None:
        year = int(assume_year)
    else:
        raise ParseError(
            f"第 {line} 行的时间戳没有年份（{match.group(0).strip()}）："
            "请用 --year 指定年份，或把原文补成完整日期"
        )
    tz_text = match.groupdict().get("tz")
    if tz_text:
        offset = timezone.utc if tz_text == "Z" else parse_offset(tz_text)
    try:
        moment = datetime(
            year,
            int(match.group("month")),
            int(match.group("day")),
            int(match.group("hour")),
            int(match.group("minute")),
            int(match.group("second") or 0),
            tzinfo=offset,
        )
    except ValueError as exc:
        raise ParseError(f"第 {line} 行的时间戳不合法：{match.group(0).strip()}（{exc}）") from exc

    remainder = remainder.strip()
    speaker_match = SPEAKER_RE.match(remainder)
    if speaker_match:
        speaker = speaker_match.group("speaker").strip()
        text = speaker_match.group("text")
    else:
        speaker = UNKNOWN_SPEAKER
        text = remainder
    return Message(
        index=index,
        at=moment.isoformat(timespec="seconds"),
        speaker=speaker,
        text=text.strip(),
        line=line,
    )


def parse_messages(
    text: str,
    tz_offset: str = "+08:00",
    assume_year: Optional[int] = None,
) -> List[Message]:
    """把整段聊天文本解析成消息序列。空行忽略，续行并入上一条。"""
    if not isinstance(text, str):
        raise ParseError("只接受文本输入")
    offset = parse_offset(tz_offset)
    messages: List[Message] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        match = TIMESTAMP_RE.match(raw)
        if match:
            remainder = raw[match.end():]
            messages.append(
                _build_message(match, remainder, len(messages) + 1, number, offset, assume_year)
            )
            continue
        if not messages:
            raise ParseError(
                f"第 {number} 行既没有时间戳，前面也没有消息可以并入：{raw.strip()[:40]!r}"
            )
        last = messages[-1]
        messages[-1] = Message(
            index=last.index,
            at=last.at,
            speaker=last.speaker,
            text=(last.text + "\n" + raw.strip()).strip(),
            line=last.line,
        )
    return messages


def extract_object(cfg, text: str) -> str:
    """按配置的正则取对象标识（准考证号/工单号）；取不到就是空，不猜。"""
    pattern = cfg.object_pattern
    if pattern is None:
        return ""
    match = pattern.search(text or "")
    return match.group(1) if match else ""
