"""台账视图：从事实源渲染「四段式」台账表格（可写的 Markdown 视图）。

为什么是视图而不是第二份数据：这个岗位最痛的一条是"台账长期为空"（月报人天靠还原）。
根因不是不会写，而是「处理完再手抄一行」的摩擦太高。这里把台账变成**事实源的渲染结果**：
只要执行过程被记进 JSONL，台账就能随时重生成，人不用再抄。

四段式沿用工位既有习惯：范围 → 变更内容 → 验证方式 → 备份/回滚路径。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from receipt_kit.core import provenance as prov
from receipt_kit.core.config import Config
from receipt_kit.core.provenance import excerpt

HEADER = (
    "| 日期 | 来源 | 问题 | 处理（范围→变更→验证→备份/回滚） | 结果 | 变更 | 耗时 |",
    "|---|---|---|---|---|---|---|",
)


@dataclass(frozen=True)
class LedgerRow:
    seq: int
    date: str
    source: str
    problem: str
    handling: str
    result: str
    changed: str
    hours: str


def _shorten(value: str, limit: int = 48) -> str:
    return excerpt(str(value or ""), limit=limit)


def _minutes(start: str, end: str) -> str:
    if not start or not end:
        return "—"
    try:
        left = datetime.fromisoformat(start)
        right = datetime.fromisoformat(end)
    except ValueError:
        return "—"
    minutes = max(0.0, (right - left).total_seconds() / 60.0)
    if minutes < 1:
        return "0.1h"
    return f"{round(minutes / 60, 1)}h"


def _ticket_facts(ticket_events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    facts: Dict[str, Any] = {
        "opened_at": "",
        "closed_at": "",
        "result": "",
        "plan": "",
        "rollback": "",
        "scope": "",
        "backup": "",
        "verify": "",
        "executed": False,
        "seq": 0,
        "failed": False,
    }
    for event in ticket_events:
        kind = event.get("type")
        if kind == "opened":
            facts["opened_at"] = str(event.get("at") or "")
            facts["seq"] = int(event.get("seq") or 0)
        elif kind == "transitioned":
            evidence = event.get("evidence") or {}
            target = str(event.get("to") or "")
            if target == "backup":
                facts["backup"] = str(evidence.get("backup_path") or facts["backup"])
            if target == "ready":
                facts["plan"] = str(evidence.get("change_plan") or facts["plan"])
                facts["rollback"] = str(evidence.get("rollback_plan") or facts["rollback"])
                facts["scope"] = str(evidence.get("scope") or facts["scope"])
            if target == "executed":
                facts["executed"] = True
            if target == "verified":
                facts["verify"] = str(evidence.get("verify_result") or facts["verify"])
            if target == "closed":
                facts["closed_at"] = str(event.get("at") or "")
                facts["result"] = str(evidence.get("result") or "")
        elif kind == "note":
            text = str(event.get("note") or "")
            if any(marker in text for marker in ("失败", "超时", "未通过", "拒绝", "待批准")):
                facts["failed"] = True
    return facts


def build_rows(cfg: Config, events: Sequence[Dict[str, Any]]) -> List[LedgerRow]:
    grouped = prov.index_events(events)
    rows: List[LedgerRow] = []
    for ticket_id, ticket_events in grouped.items():
        opened = prov.opened_event(ticket_events)
        if opened is None:
            continue
        data = opened.get("data") or {}
        facts = _ticket_facts(ticket_events)
        scope_label = cfg.scope_label(facts["scope"]) if facts["scope"] else "未声明"
        ref = str(data.get("ticket_ref") or "")
        problem = _shorten((f"[{ref}] " if ref else "") + str(data.get("original_text") or "").splitlines()[0], 28)
        handling = "；".join(
            [
                f"范围：{scope_label}",
                f"变更：{_shorten(facts['plan'], 40)}" if facts["plan"] else "变更：—",
                f"验证：{_shorten(facts['verify'], 32)}" if facts["verify"] else "验证：—",
                f"备份/回滚：{_shorten(facts['backup'], 28) if facts['backup'] else '—'}"
                f" / {_shorten(facts['rollback'], 24) if facts['rollback'] else '—'}",
            ]
        )
        rows.append(
            LedgerRow(
                seq=facts["seq"],
                date=facts["opened_at"][5:10] if facts["opened_at"] else "—",
                source=cfg.source_label(str(data.get("source") or "")),
                problem=problem,
                handling=handling,
                result=(
                    cfg.result_label(facts["result"])
                    if facts["result"]
                    else ("未完成" if facts["failed"] else "进行中")
                ),
                changed="是" if facts["executed"] else "否",
                hours=_minutes(facts["opened_at"], facts["closed_at"]),
            )
        )
    rows.sort(key=lambda row: row.seq)
    return rows


def row_markdown(row: LedgerRow) -> str:
    cells = [row.date, row.source, row.problem, row.handling, row.result, row.changed, row.hours]
    return "| " + " | ".join(cell.replace("|", "｜") for cell in cells) + " |"


def render_markdown(cfg: Config, rows: Sequence[LedgerRow]) -> str:
    lines: List[str] = []
    lines.append(f"# 台账（由事实源生成 · {cfg.project}）")
    lines.append("")
    lines.append("> 本表是视图，不是数据源。修正请追加事件后重新生成，不要手改本文件。")
    lines.append("")
    lines.extend(HEADER)
    if not rows:
        lines.append("| — | — | 暂无工单 | — | — | — | — |")
    for row in rows:
        lines.append(row_markdown(row))
    lines.append("")
    total_hours = 0.0
    for row in rows:
        if row.hours.endswith("h"):
            try:
                total_hours += float(row.hours[:-1])
            except ValueError:
                continue
    lines.append(f"合计：{len(rows)} 条工单，约 {round(total_hours, 1)} 小时 ≈ {round(total_hours / 8, 2)} 人天")
    return "\n".join(lines).rstrip() + "\n"


def totals(rows: Sequence[LedgerRow]) -> Dict[str, Any]:
    hours = 0.0
    changed = 0
    for row in rows:
        if row.hours.endswith("h"):
            try:
                hours += float(row.hours[:-1])
            except ValueError:
                pass
        if row.changed == "是":
            changed += 1
    return {"count": len(rows), "hours": round(hours, 1), "changed": changed}
