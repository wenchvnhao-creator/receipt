"""C10 render：JSONL 事实源 → 交付视图（M3）。

设计要点：
1. **渲染是纯函数**：视图不改事实源，事实源只有一份 JSONL。
2. **多视图同源**：Markdown / 纯文本 / JSON 三种视图都从同一个 ReportModel 渲染，
   数字只算一次，因此不存在"两版对不上"。
3. **每个数字带出处**：ReportModel 里的每个指标都挂引用链（事件 → 原始消息时间戳 + 原话摘录）。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from receipt_kit.core import provenance as prov
from receipt_kit.core import redact as redact_mod
from receipt_kit.core import sla as sla_mod
from receipt_kit.core.config import Config
from receipt_kit.core.provenance import Citation, NumberRef


@dataclass(frozen=True)
class TicketRow:
    ticket: str
    kind_label: str
    status_label: str
    asked_at: str
    replied_at: str
    reply_minutes: Optional[int]
    verdict_label: str
    closed_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ticket": self.ticket,
            "kind": self.kind_label,
            "status": self.status_label,
            "asked_at": self.asked_at,
            "replied_at": self.replied_at,
            "reply_minutes": self.reply_minutes,
            "verdict": self.verdict_label,
            "closed_at": self.closed_at,
        }


@dataclass
class ReportModel:
    title: str
    period: str
    generated_at: str
    event_count: int
    ticket_count: int
    metrics: List[NumberRef]
    tickets: List[TicketRow]
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "period": self.period,
            "generated_at": self.generated_at,
            "event_count": self.event_count,
            "ticket_count": self.ticket_count,
            "metrics": [metric.to_dict() for metric in self.metrics],
            "tickets": [ticket.to_dict() for ticket in self.tickets],
            "notes": self.notes,
        }


def _mask_events(cfg: Config, events: Sequence[Dict[str, Any]], names: Sequence[str]) -> List[Dict[str, Any]]:
    """视图用的数据副本：原话摘录先过一遍脱敏，避免报告本身成为泄露渠道。"""
    masked: List[Dict[str, Any]] = []
    strategies = dict(cfg.redaction_strategies or {})
    strategies.setdefault("id_card", "mask")
    strategies.setdefault("phone", "mask")
    for event in events:
        copied = dict(event)
        if copied.get("type") == "opened":
            data = dict(copied.get("data") or {})
            text = str(data.get("original_text") or "")
            if text:
                data["original_text"] = redact_mod.redact_text(
                    text, names=names, strategies=strategies, name_label_template=cfg.name_label_template
                ).text
            copied["data"] = data
        masked.append(copied)
    return masked


def _period_label(month: str) -> str:
    if not month:
        return "全部"
    year, _, month_text = month.partition("-")
    if year and month_text:
        return f"{year} 年 {int(month_text)} 月"
    return month


def _count_metric(
    cfg: Config,
    key: str,
    fallback_label: str,
    formula: str,
    events: Sequence[Dict[str, Any]],
    grouped: Dict[str, List[Dict[str, Any]]],
) -> NumberRef:
    return NumberRef(
        key=key,
        label=cfg.metric_label(key, fallback_label),
        value=len(events),
        formula=formula,
        citations=prov.citations_for_events(events, grouped),
    )


def build_model(
    cfg: Config,
    events: Sequence[Dict[str, Any]],
    month: str = "",
    names: Sequence[str] = (),
    generated_at: str = "",
) -> ReportModel:
    """把事实源算成报告模型。数字只在这里算一次，三种视图共用。"""
    masked = _mask_events(cfg, events, names)
    grouped = prov.index_events(masked)

    # 月份过滤：按建档时间筛工单，再取该工单的全部事件
    if month:
        selected = [
            ticket
            for ticket, ticket_events in grouped.items()
            if str((prov.opened_event(ticket_events) or {}).get("at") or "").startswith(month)
        ]
        grouped = {ticket: grouped[ticket] for ticket in selected}
        masked = [event for ticket in selected for event in grouped[ticket]]
        masked.sort(key=lambda item: int(item.get("seq") or 0))

    opened_events = [event for event in masked if event.get("type") == "opened"]
    closed_events = [
        event for event in masked
        if event.get("type") == "transitioned" and event.get("to") == "closed"
    ]

    metrics: List[NumberRef] = [
        _count_metric(cfg, "total", "工单总数", "count(opened)", opened_events, grouped),
        _count_metric(cfg, "closed", "已闭环", "count(transitioned→closed)", closed_events, grouped),
    ]

    # 分类型分布
    kind_counts: Dict[str, List[Dict[str, Any]]] = {}
    for event in opened_events:
        kind = str((event.get("data") or {}).get("kind") or "")
        kind_counts.setdefault(kind, []).append(event)
    for kind, kind_events in kind_counts.items():
        metrics.append(
            _count_metric(
                cfg,
                f"kind:{kind}",
                cfg.kind_label(kind),
                f"count(opened where kind={kind})",
                kind_events,
                grouped,
            )
        )

    # 工单明细 + SLA
    tickets: List[TicketRow] = []
    verdict_buckets: Dict[str, List[Dict[str, Any]]] = {"met": [], "missed": [], "no-reply": []}
    reply_values: List[int] = []
    for ticket, ticket_events in grouped.items():
        opened = prov.opened_event(ticket_events) or {}
        data = opened.get("data") or {}
        asked_at = str(data.get("asked_at") or "")
        replied_at = str(data.get("replied_at") or "")
        closed_at = ""
        for event in ticket_events:
            if event.get("type") == "transitioned" and event.get("to") == "closed":
                closed_at = str(event.get("at") or "")
        reply_minutes: Optional[int] = None
        verdict_label = sla_mod.VERDICT_LABELS[sla_mod.VERDICT_UNKNOWN]
        if asked_at:
            metrics_row = sla_mod.recompute(cfg, asked_at, replied_at, closed_at)
            reply_minutes = metrics_row.reply_minutes
            verdict_label = metrics_row.verdict_label
            if reply_minutes is not None:
                reply_values.append(reply_minutes)
            if metrics_row.verdict in verdict_buckets:
                verdict_buckets[metrics_row.verdict].append(opened)
        tickets.append(
            TicketRow(
                ticket=ticket,
                kind_label=cfg.kind_label(str(data.get("kind") or "")),
                status_label=cfg.state_label(str(_current_status(ticket_events))),
                asked_at=asked_at,
                replied_at=replied_at,
                reply_minutes=reply_minutes,
                verdict_label=verdict_label,
                closed_at=closed_at,
            )
        )

    for verdict, key, fallback in (
        (sla_mod.VERDICT_MET, "sla:met", "首响达标"),
        (sla_mod.VERDICT_MISSED, "sla:missed", "首响超时"),
        (sla_mod.VERDICT_NO_REPLY, "sla:no-reply", "未见首响"),
    ):
        bucket = verdict_buckets[verdict]
        metrics.append(
            _count_metric(
                cfg,
                key,
                fallback,
                f"count(ticket where first-reply verdict={verdict})",
                bucket,
                grouped,
            )
        )

    average = round(sum(reply_values) / len(reply_values), 1) if reply_values else 0.0
    metrics.append(
        NumberRef(
            key="sla:average",
            label=cfg.metric_label("sla:average", "平均首响"),
            value=average,
            unit=" 分钟",
            formula="mean(first-reply minutes)",
            citations=tuple(
                prov.cite(opened, opened)
                for bucket in verdict_buckets.values()
                for opened in bucket
                if (opened.get("data") or {}).get("replied_at")
            ),
        )
    )

    notes = [
        f"阈值：首响 ≤ {cfg.first_response_minutes} 分钟；口径文件：{os.path.basename(cfg.path)}",
        "所有数字都可展开到事实源事件，再到原始消息时间戳（见「数字出处」）。",
        "原话摘录已按脱敏口径处理；姓名需显式提供名单才会替换。",
    ]
    if month:
        notes.append(f"统计口径：{month} 建档的工单")

    return ReportModel(
        title=cfg.report_title,
        period=_period_label(month),
        generated_at=generated_at,
        event_count=len(masked),
        ticket_count=len(tickets),
        metrics=metrics,
        tickets=tickets,
        notes=notes,
    )


def _current_status(ticket_events: Sequence[Dict[str, Any]]) -> str:
    status = "intake"
    for event in ticket_events:
        if event.get("type") == "opened":
            status = "intake"
        elif event.get("type") == "transitioned":
            status = str(event.get("to") or status)
    return status


def _refs(citations: Sequence[Citation], limit: int = 8) -> str:
    if not citations:
        return "—"
    shown = "、".join(f"#{citation.seq}" for citation in citations[:limit])
    if len(citations) > limit:
        return f"{shown} 等 {len(citations)} 条"
    return shown


def render_markdown(model: ReportModel, include_provenance: bool = True) -> str:
    lines: List[str] = []
    lines.append(f"# {model.title}（{model.period}）")
    lines.append("")
    lines.append(f"> 生成时间：{model.generated_at or '—'}")
    lines.append(f"> 事实源：{model.event_count} 个事件 / {model.ticket_count} 条工单")
    lines.append("")
    lines.append("## 一、概览")
    lines.append("")
    lines.append("| 指标 | 数值 | 算法 | 出处 |")
    lines.append("|---|---|---|---|")
    for metric in model.metrics:
        lines.append(
            f"| {metric.label} | {metric.display()} | `{metric.formula}` | {_refs(metric.citations)} |"
        )
    lines.append("")
    lines.append("## 二、工单明细")
    lines.append("")
    lines.append("| 工单 | 类型 | 状态 | 咨询时间 | 首响（分钟） | 首响判定 | 闭环时间 |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in model.tickets:
        minutes = "—" if row.reply_minutes is None else str(row.reply_minutes)
        lines.append(
            f"| {row.ticket} | {row.kind_label} | {row.status_label} | "
            f"{row.asked_at or '—'} | {minutes} | {row.verdict_label} | {row.closed_at or '—'} |"
        )
    lines.append("")
    lines.append("## 三、口径")
    lines.append("")
    notes = model.notes if include_provenance else [
        note for note in model.notes if "数字出处" not in note
    ]
    for note in notes:
        lines.append(f"- {note}")
    lines.append("")
    if include_provenance:
        lines.append("## 四、数字出处")
        lines.append("")
        for metric in model.metrics:
            lines.append(f"### {metric.label}：{metric.display()}")
            lines.append("")
            if not metric.citations:
                lines.append("- （无引用：该指标为 0 或无可引用事件）")
                lines.append("")
                continue
            for citation in metric.citations:
                lines.append(f"- {citation.describe()}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_text(model: ReportModel) -> str:
    """纯文本视图：数字与 Markdown 同源，便于邮件/终端直接看。"""
    lines: List[str] = []
    lines.append(f"{model.title}（{model.period}）")
    lines.append(f"生成时间：{model.generated_at or '—'}")
    lines.append(f"事实源：{model.event_count} 个事件 / {model.ticket_count} 条工单")
    lines.append("")
    lines.append("【概览】")
    for metric in model.metrics:
        lines.append(f"  {metric.label}：{metric.display()}（{metric.formula}；出处 {_refs(metric.citations)}）")
    lines.append("")
    lines.append("【工单明细】")
    for row in model.tickets:
        minutes = "—" if row.reply_minutes is None else f"{row.reply_minutes} 分钟"
        lines.append(
            f"  {row.ticket}｜{row.kind_label}｜{row.status_label}｜咨询 {row.asked_at or '—'}｜"
            f"首响 {minutes}｜{row.verdict_label}｜闭环 {row.closed_at or '—'}"
        )
    lines.append("")
    lines.append("【口径】")
    for note in model.notes:
        lines.append(f"  - {note}")
    return "\n".join(lines).rstrip() + "\n"


def render_json(model: ReportModel) -> str:
    return json.dumps(model.to_dict(), ensure_ascii=False, indent=2)
