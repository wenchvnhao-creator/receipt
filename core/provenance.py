"""C6 provenance：数字 → 事件 → 原始消息（M3）。

为什么单列一层：既有工程 25 个报告脚本，每个数字都靠人汇总，被问"这数字哪来的"就答不上。
这里把每个统计数字绑死到它由哪些事件算出来，而事件里保留了原始消息的时间戳与原话，
于是任何数字都能逐级展开——这是本项目区别于"AI 帮你写周报"的核心。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

EVENT_LABELS = {
    "opened": "建档",
    "transitioned": "状态流转",
    "approved": "批准",
}


def excerpt(text: str, limit: int = 60) -> str:
    if not text:
        return ""
    single = " ".join(str(text).split())
    return single if len(single) <= limit else single[: limit - 1] + "…"


@dataclass(frozen=True)
class Citation:
    """一条引用：指向事实源里的某个事件，必要时带出原始消息时间与摘录。"""

    ticket: str
    seq: int
    at: str
    event_type: str
    original_at: str = ""
    excerpt: str = ""

    @property
    def event_label(self) -> str:
        return EVENT_LABELS.get(self.event_type, self.event_type)

    def describe(self) -> str:
        parts = [f"#{self.seq} {self.ticket}", self.at, self.event_label]
        if self.original_at:
            parts.append(f"原始消息 {self.original_at}")
        if self.excerpt:
            parts.append(f"「{self.excerpt}」")
        return "　".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ticket": self.ticket,
            "seq": self.seq,
            "at": self.at,
            "event_type": self.event_type,
            "original_at": self.original_at,
            "excerpt": self.excerpt,
        }


@dataclass
class NumberRef:
    """报告里的一个数字，连同它的算法说明与引用链。"""

    key: str
    label: str
    value: float
    unit: str = ""
    formula: str = ""
    citations: Tuple[Citation, ...] = ()

    def display(self) -> str:
        if isinstance(self.value, float) and not self.value.is_integer():
            return f"{self.value:.1f}{self.unit}"
        return f"{int(self.value)}{self.unit}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "formula": self.formula,
            "citations": [citation.to_dict() for citation in self.citations],
        }


def cite(event: Dict[str, Any], opened: Optional[Dict[str, Any]] = None) -> Citation:
    data = event.get("data") or {}
    source_event = opened if opened is not None else (event if event.get("type") == "opened" else None)
    source_data = (source_event or {}).get("data") or {}
    return Citation(
        ticket=str(event.get("ticket") or ""),
        seq=int(event.get("seq") or 0),
        at=str(event.get("at") or ""),
        event_type=str(event.get("type") or ""),
        original_at=str(source_data.get("asked_at") or source_data.get("original_at") or ""),
        excerpt=excerpt(str(source_data.get("original_text") or "")),
    )


def index_events(events: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """按工单分组，保持事件顺序。"""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for event in events:
        ticket = event.get("ticket")
        if not isinstance(ticket, str) or not ticket:
            continue
        grouped.setdefault(ticket, []).append(event)
    return grouped


def opened_event(events_of_ticket: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for event in events_of_ticket:
        if event.get("type") == "opened":
            return event
    return None


def citations_for_events(
    events: Sequence[Dict[str, Any]],
    grouped: Dict[str, List[Dict[str, Any]]],
) -> Tuple[Citation, ...]:
    result: List[Citation] = []
    for event in events:
        opened = opened_event(grouped.get(str(event.get("ticket")), []))
        result.append(cite(event, opened))
    return tuple(result)


def chain_for_seq(events: Sequence[Dict[str, Any]], seq: int) -> List[Citation]:
    """给一个事件序号，返回它的完整链路：事件本身 + 所属工单的建档事件。"""
    target = None
    for event in events:
        if int(event.get("seq") or 0) == int(seq):
            target = event
            break
    if target is None:
        return []
    grouped = index_events(events)
    ticket = str(target.get("ticket") or "")
    opened = opened_event(grouped.get(ticket, []))
    chain = [cite(target, opened)]
    if opened is not None and opened is not target:
        chain.append(cite(opened, opened))
    return chain


def smoke_citations(events: Sequence[Dict[str, Any]]) -> List[str]:
    """自检：事实源里每个事件都应能追溯到工单建档事件与原始消息时间。"""
    problems: List[str] = []
    grouped = index_events(events)
    for event in events:
        ticket = event.get("ticket")
        if not ticket:
            problems.append(f"事件 #{event.get('seq')} 没有工单号")
            continue
        opened = opened_event(grouped.get(ticket, []))
        if opened is None:
            problems.append(f"事件 #{event.get('seq')} 的工单 {ticket} 没有建档事件")
            continue
        if event is opened:
            if not (opened.get("data") or {}).get("original_text"):
                problems.append(f"工单 {ticket} 建档缺少原话")
            continue
        if not (opened.get("data") or {}).get("asked_at") and not (opened.get("data") or {}).get("original_text"):
            problems.append(f"工单 {ticket} 无法回溯到原始消息")
    return problems
