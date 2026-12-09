"""C9 sla：咨询 → 首响 → 闭环（M2）。

口径：时间一律来自原始消息解析出的时间戳，**不是估算**；阈值来自配置。
任何一条时长都能展开到两条原始消息（asked_at / replied_at / closed_at 都落在事实源里）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from .parser import Message

VERDICT_MET = "met"
VERDICT_MISSED = "missed"
VERDICT_NO_REPLY = "no-reply"
VERDICT_UNKNOWN = "unknown"

VERDICT_LABELS = {
    VERDICT_MET: "达标",
    VERDICT_MISSED: "超时",
    VERDICT_NO_REPLY: "未见首响",
    VERDICT_UNKNOWN: "无法判定",
}


class SlaError(ValueError):
    """时间戳缺失或不可解析。"""


@dataclass(frozen=True)
class SlaMetrics:
    asked_at: str
    replied_at: str
    reply_minutes: Optional[int]
    threshold_minutes: int
    verdict: str
    closed_at: str = ""
    total_minutes: Optional[int] = None

    @property
    def verdict_label(self) -> str:
        return VERDICT_LABELS.get(self.verdict, self.verdict)

    def describe(self) -> str:
        if self.verdict == VERDICT_UNKNOWN:
            return "无法判定（没有找到客户提问）"
        parts = [f"首响 {self.reply_minutes} 分钟" if self.reply_minutes is not None else "未见首响"]
        parts.append(f"阈值 {self.threshold_minutes} 分钟")
        parts.append(self.verdict_label)
        if self.total_minutes is not None:
            parts.append(f"闭环 {self.total_minutes} 分钟")
        return "，".join(parts)


def _parse(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise SlaError(f"时间戳不可解析：{value!r}（{exc}）") from exc
    if parsed.tzinfo is None:
        raise SlaError(f"时间戳缺少时区偏移：{value!r}")
    return parsed


def minutes_between(start: str, end: str) -> Optional[int]:
    left, right = _parse(start), _parse(end)
    if left is None or right is None:
        return None
    return int(round((right - left).total_seconds() / 60))


def verdict_for(reply_minutes: Optional[int], threshold_minutes: int) -> str:
    if reply_minutes is None:
        return VERDICT_NO_REPLY
    return VERDICT_MET if reply_minutes <= threshold_minutes else VERDICT_MISSED


def recompute(
    cfg,
    asked_at: str,
    replied_at: str = "",
    closed_at: str = "",
) -> SlaMetrics:
    """从事实源里的原始时间戳重算 SLA。可逐条复核，不容许"报告里的数字无法回溯"。"""
    threshold = cfg.first_response_minutes
    if not asked_at:
        raise SlaError("缺少咨询时间（asked_at）：无法计算首响")
    reply_minutes = minutes_between(asked_at, replied_at) if replied_at else None
    total_minutes = minutes_between(asked_at, closed_at) if closed_at else None
    return SlaMetrics(
        asked_at=asked_at,
        replied_at=replied_at or "",
        reply_minutes=reply_minutes,
        threshold_minutes=threshold,
        verdict=verdict_for(reply_minutes, threshold),
        closed_at=closed_at or "",
        total_minutes=total_minutes,
    )


def draft_sla(cfg, messages: Sequence[Message], draft) -> SlaMetrics:
    """单条草稿的 SLA：以该消息为咨询起点，取其后我方第一条回复作为首响。"""
    replied_at = ""
    for message in messages:
        if message.index <= draft.message.index:
            continue
        if cfg.is_ours(message.speaker) and (message.text or "").strip():
            replied_at = message.at
            break
    return recompute(cfg, draft.asked_at, replied_at)


def conversation_sla(cfg, messages: Sequence[Message], closed_at: str = "") -> SlaMetrics:
    """从会话消息里找第一条客户消息与它之后我方的第一条回复。"""
    asked_at = ""
    replied_at = ""
    for message in messages:
        if not asked_at:
            if not cfg.is_ours(message.speaker) and (message.text or "").strip():
                asked_at = message.at
            continue
        if cfg.is_ours(message.speaker) and (message.text or "").strip():
            replied_at = message.at
            break
    if not asked_at:
        return SlaMetrics(
            asked_at="",
            replied_at="",
            reply_minutes=None,
            threshold_minutes=cfg.first_response_minutes,
            verdict=VERDICT_UNKNOWN,
        )
    reply_minutes = minutes_between(asked_at, replied_at) if replied_at else None
    total_minutes = minutes_between(asked_at, closed_at) if closed_at else None
    return SlaMetrics(
        asked_at=asked_at,
        replied_at=replied_at,
        reply_minutes=reply_minutes,
        threshold_minutes=cfg.first_response_minutes,
        verdict=verdict_for(reply_minutes, cfg.first_response_minutes),
        closed_at=closed_at or "",
        total_minutes=total_minutes,
    )
