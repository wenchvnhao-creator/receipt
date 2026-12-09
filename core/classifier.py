"""C8 classifier：消息 → 工单类型 + 对象标识 + 原话（M2）。

三条纪律（继承 ticket-intake 的"宁缺勿造"）：
1. 没有原话不许建档——空消息直接跳过，不补写、不推测。
2. 拿不准类型记配置里的 defaultKind（通常是 other），并保留原话，不许猜。
3. 我方发言不作为工单来源；对象标识取不到就是空，不臆造。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .parser import Message, extract_object

DEFAULT_UNKNOWN_REASON = "无法判定类型，也没有可追踪的对象（不猜）"


@dataclass(frozen=True)
class Draft:
    message: Message
    kind: str
    object_id: str
    matched_keyword: str

    @property
    def original_text(self) -> str:
        return self.message.text

    @property
    def asked_at(self) -> str:
        return self.message.at


@dataclass(frozen=True)
class Skipped:
    message: Message
    reason: str


def match_kind(cfg, text: str) -> Tuple[str, str]:
    """按配置规则顺序匹配关键字；返回 (工单类型, 命中的关键字)。规则顺序即优先级。"""
    haystack = (text or "").lower()
    for rule in cfg.classify_rules:
        kind = str(rule.get("kind"))
        for keyword in rule.get("keywords") or ():
            if keyword.lower() in haystack:
                return kind, keyword
    return "", ""


def classify_message(cfg, message: Message) -> Tuple[Optional[Draft], str]:
    """单条消息判类型。返回 (草稿, 跳过原因)；草稿为 None 时原因非空。"""
    text = (message.text or "").strip()
    if not text:
        return None, "没有原话，不建档（宁缺勿造）"
    if cfg.is_ours(message.speaker):
        return None, "我方发言，不作为工单来源"

    kind, keyword = match_kind(cfg, text)
    object_id = extract_object(cfg, text)
    if not kind:
        default_kind = cfg.default_kind
        if not default_kind:
            return None, DEFAULT_UNKNOWN_REASON
        if not object_id:
            return None, DEFAULT_UNKNOWN_REASON
        kind = default_kind
    return Draft(message=message, kind=kind, object_id=object_id, matched_keyword=keyword), ""


def draft_messages(cfg, messages: Sequence[Message]) -> Tuple[List[Draft], List[Skipped]]:
    """整段会话 → 工单草稿列表 + 被跳过的消息（附原因，不静默丢）。"""
    drafts: List[Draft] = []
    skipped: List[Skipped] = []
    for message in messages:
        draft, reason = classify_message(cfg, message)
        if draft is not None:
            drafts.append(draft)
        else:
            skipped.append(Skipped(message=message, reason=reason))
    return drafts, skipped
