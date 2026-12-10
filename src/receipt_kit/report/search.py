"""事实源检索：按关键词 / 执行人 / 工单 / 事件类型 / 时间过滤 JSONL 事件。

定位：台账回答"这个月做了什么"，检索回答"上个月谁动过这张表"。
数据源永远是那份只追加 JSONL；回执与台账都是视图，所以检索不需要额外索引。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

KIND_LABELS = {
    "opened": "建档",
    "transitioned": "流转",
    "note": "备注",
    "approved": "批准",
}


@dataclass(frozen=True)
class Hit:
    seq: int
    at: str
    ticket: str
    kind: str
    by: str
    summary: str

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, kind or "—")


def summary_of(event: Dict[str, Any]) -> str:
    kind = str(event.get("type") or "")
    if kind == "note":
        return str(event.get("note") or "")
    if kind == "transitioned":
        source = str(event.get("from") or "")
        target = str(event.get("to") or "")
        evidence = event.get("evidence") or {}
        extra = "，".join(f"{key}={value}" for key, value in list(evidence.items())[:2])
        return f"{source}→{target}" + (f"（{extra}）" if extra else "")
    if kind == "opened":
        data = event.get("data") or {}
        text = str(data.get("original_text") or "").splitlines()[0]
        ref = str(data.get("ticket_ref") or "")
        return (f"[{ref}] " if ref else "") + text
    if kind == "approved":
        data = event.get("data") or {}
        return f"批准 {data.get('gate') or ''}（{event.get('by') or '—'}）"
    return json.dumps(event, ensure_ascii=False, sort_keys=True)[:80]


def _parse(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _in_range(at: str, since: str, until: str) -> bool:
    moment = _parse(at)
    if moment is None:
        return not (since or until)
    for bound, wanted in ((since, "since"), (until, "until")):
        if not bound:
            continue
        edge = _parse(bound)
        if edge is None:
            continue
        left, right = (moment, edge) if wanted == "since" else (edge, moment)
        try:
            if left < right:
                return False
        except TypeError:  # 一个带时区一个不带，退回字符串比较
            return not (str(at) < bound) if wanted == "since" else not (str(at) > bound)
    return True


def matches(
    event: Dict[str, Any],
    term: str = "",
    by: str = "",
    ticket: str = "",
    kind: str = "",
    since: str = "",
    until: str = "",
) -> bool:
    if term and term.lower() not in json.dumps(event, ensure_ascii=False, sort_keys=True).lower():
        return False
    if by and str(event.get("by") or "") != by:
        return False
    if ticket:
        internal = str(event.get("ticket") or "")
        ref = str((event.get("data") or {}).get("ticket_ref") or "")
        if ticket not in (internal, ref):
            return False
    if kind and str(event.get("type") or "") != kind:
        return False
    if since or until:
        return _in_range(str(event.get("at") or ""), since, until)
    return True


def search(
    events: Sequence[Dict[str, Any]],
    term: str = "",
    by: str = "",
    ticket: str = "",
    kind: str = "",
    since: str = "",
    until: str = "",
    limit: int = 0,
) -> List[Hit]:
    hits: List[Hit] = []
    for event in events:
        if not matches(event, term=term, by=by, ticket=ticket, kind=kind, since=since, until=until):
            continue
        hits.append(
            Hit(
                seq=int(event.get("seq") or 0),
                at=str(event.get("at") or ""),
                ticket=str(event.get("ticket") or ""),
                kind=str(event.get("type") or ""),
                by=str(event.get("by") or ""),
                summary=summary_of(event),
            )
        )
    if limit and limit > 0:
        hits = hits[-limit:]
    return hits


def render_table(hits: Sequence[Hit]) -> str:
    lines = ["| 时间 | 工单 | 类型 | 执行人 | 摘要 |", "|---|---|---|---|---|"]
    for hit in hits:
        cells = [hit.at[11:16] if len(hit.at) >= 16 else hit.at, hit.ticket, kind_label(hit.kind), hit.by or "—", hit.summary]
        lines.append("| " + " | ".join(cell.replace("|", "｜") for cell in cells) + " |")
    return "\n".join(lines)
