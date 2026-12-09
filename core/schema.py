"""C1 schema：工单对象 + 九态状态机 + 每态进入条件。

核心纪律：
- 状态只能沿主链前进一步，不可跳步；`blocked` 只是侧态。
- 每个状态的进入条件原样继承既有工程（skills/ops-objects/SKILL.md），
  缺任一条即拒绝，并在拒绝原因里点明缺哪条（N3/ST-003）。
- 业务枚举（类型/渠道/结果/批准点/档位）全部来自 config，本模块不含行业词。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import gate as gate_mod
from .clock import now_iso, require_iso
from .config import Config
from .errors import Refused, missing_message

# 主链：只能按顺序前进一步
SPINE: Tuple[str, ...] = (
    "intake",
    "precheck",
    "backup",
    "ready",
    "executed",
    "verified",
    "ledgered",
    "closed",
)
BLOCKED = "blocked"

NEXT_STATE = {SPINE[index]: SPINE[index + 1] for index in range(len(SPINE) - 1)}

# 每态进入条件里"必须有值"的字段（原样继承 ops-objects）。
# 特殊校验（文件存在、档位合法、批准点合法、结果合法）在 entry_violations 里处理。
EVIDENCE: Dict[str, Tuple[str, ...]] = {
    "intake": ("source", "original_text"),
    "precheck": ("read_scope", "expected_hits"),
    "backup": ("backup_path",),
    "ready": ("change_plan", "rollback_plan", "scope"),
    "executed": ("executor", "executed_at"),
    "verified": ("verify_result",),
    "ledgered": ("ledger_ref",),
    "closed": ("result",),
    "blocked": (),
}

Probe = Callable[[str], bool]


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) == 0
    return False


def _present(value: Any) -> bool:
    """expected_hits=0 是有效值，不能被当成缺失。"""
    return not _is_blank(value)


@dataclass
class Ticket:
    """由事件流折叠出来的当前状态。不要直接改它，改事实源（append 事件）。"""

    ticket_id: str
    status: str = "intake"
    fields: Dict[str, Any] = field(default_factory=dict)
    gates: Tuple[str, ...] = ()
    approvals: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def closed(self) -> bool:
        return self.status == "closed"

    @classmethod
    def from_events(cls, ticket_id: str, events: Iterable[Dict[str, Any]]) -> "Ticket":
        ticket = cls(ticket_id=ticket_id)
        opened = False
        for event in events:
            if event.get("ticket") != ticket_id:
                continue
            ticket.history.append(event)
            kind = event.get("type")
            if kind == "opened":
                data = event.get("data") or {}
                ticket.status = "intake"
                ticket.fields.update(data)
                if data.get("gates"):
                    ticket.gates = tuple(gate_mod.normalize_gates(data["gates"]))
                opened = True
            elif kind == "transitioned":
                ticket.status = str(event.get("to"))
                evidence = event.get("evidence") or {}
                ticket.fields.update(evidence)
                if "gates" in evidence:
                    ticket.gates = tuple(gate_mod.normalize_gates(evidence["gates"]))
            elif kind == "approved":
                gate_id = str(event.get("gate"))
                ticket.approvals[gate_id] = {
                    "approver": event.get("approver"),
                    "at": event.get("at"),
                }
        if not opened:
            raise ValueError(f"事件流里没有工单 {ticket_id} 的建档事件")
        return ticket


def index(events: Iterable[Dict[str, Any]]) -> Dict[str, Ticket]:
    """把整份事实源折叠成 {工单号: 当前状态}，保持首次出现顺序。"""
    ids: List[str] = []
    for event in events:
        ticket_id = event.get("ticket")
        if isinstance(ticket_id, str) and ticket_id and ticket_id not in ids:
            ids.append(ticket_id)
    events = list(events)
    return {ticket_id: Ticket.from_events(ticket_id, events) for ticket_id in ids}


def new_ticket_id(events: Iterable[Dict[str, Any]], at: Optional[str] = None) -> str:
    """按日期生成工单号：T-20261209-001。"""
    stamp = (at or now_iso())[:10].replace("-", "")
    used = {event.get("ticket") for event in events if isinstance(event.get("ticket"), str)}
    serial = 1
    while f"T-{stamp}-{serial:03d}" in used:
        serial += 1
    return f"T-{stamp}-{serial:03d}"


def open_ticket(
    cfg: Config,
    ticket_id: str,
    kind: str,
    source: str,
    original_text: str,
    at: Optional[str] = None,
    by: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """建档。没有原话不许建档（N2/ST-002：宁缺勿造）。"""
    reasons: List[str] = []
    if not cfg.known_kind(kind):
        options = " / ".join(f"{kid}={cfg.kind_label(kid)}" for kid in cfg.kinds)
        reasons.append(f"未知工单类型：{kind!r}；可用：{options}")
    if not cfg.known_source(source):
        options = " / ".join(f"{sid}={cfg.source_label(sid)}" for sid in cfg.sources)
        reasons.append(f"未知来源渠道：{source!r}；可用：{options}")
    if _is_blank(original_text):
        reasons.append(
            missing_message(cfg.field_label("original_text"), "original_text")
            + "；没有原话不建档，宁缺勿造"
        )
    if not isinstance(ticket_id, str) or not ticket_id.strip():
        reasons.append("工单号不能为空")
    if reasons:
        raise Refused(reasons, action="建档", hint="补齐类型、来源与原话后再建档")

    data: Dict[str, Any] = {
        "kind": kind,
        "source": source,
        "original_text": str(original_text).strip(),
    }
    if extra:
        data.update(extra)
    event: Dict[str, Any] = {"type": "opened", "ticket": ticket_id.strip(), "data": data}
    if by:
        event["by"] = by
    if at:
        require_iso(at)
        event["at"] = at
    return event


def entry_violations(
    cfg: Config,
    target: str,
    ticket: Ticket,
    probe: Probe = os.path.exists,
) -> List[str]:
    """返回进入 target 状态所缺的证据清单；空列表表示可以进入。"""
    if target not in EVIDENCE:
        return [f"未知状态：{target!r}"]
    reasons: List[str] = []
    # scope 与 backup_path 由下面的专项校验负责报错，这里跳过以免同一缺陷报两遍
    special = {"scope", "backup_path"}
    for key in EVIDENCE[target]:
        if key in special:
            continue
        if not _present(ticket.fields.get(key)):
            reasons.append(missing_message(cfg.field_label(key), key))

    if target in ("backup", "executed"):
        backup_path = ticket.fields.get("backup_path")
        if _present(backup_path):
            if not isinstance(backup_path, str) or not probe(backup_path):
                reasons.append(
                    f"备份文件不存在或不可读：{backup_path!r}；"
                    "备份未成功不得执行（N6/ST-006）"
                )
        elif target == "executed":
            reasons.append(
                missing_message(cfg.field_label("backup_path"), "backup_path")
                + "；没有备份不得进入执行态"
            )
        else:
            reasons.append(
                missing_message(cfg.field_label("backup_path"), "backup_path")
                + "；先完成备份并记下备份文件路径"
            )

    if target == "ready":
        reasons.extend(gate_mod.validate_scope(cfg, ticket.fields.get("scope")))
        reasons.extend(gate_mod.check_declared(cfg, ticket.gates))

    if target == "closed":
        result = ticket.fields.get("result")
        if _present(result) and not (isinstance(result, str) and cfg.known_result(result)):
            options = " / ".join(f"{rid}={cfg.result_label(rid)}" for rid in cfg.results)
            reasons.append(f"未知处理结果：{result!r}；可用：{options}")

    if target == "ledgered":
        ledger_ref = ticket.fields.get("ledger_ref")
        if _present(ledger_ref) and not isinstance(ledger_ref, (str, dict)):
            reasons.append("台账引用必须是字符串或对象")

    return reasons


def advance(
    cfg: Config,
    ticket: Ticket,
    target: str,
    evidence: Optional[Dict[str, Any]] = None,
    at: Optional[str] = None,
    by: str = "",
    probe: Probe = os.path.exists,
) -> Dict[str, Any]:
    """推进到 target。任何一步不合格都抛 Refused，且 reason 必须可执行。"""
    if target not in EVIDENCE:
        raise Refused(
            [f"未知目标状态：{target!r}；可用：{', '.join(SPINE + (BLOCKED,))}"],
            action="推进状态",
        )
    if ticket.status not in EVIDENCE:
        raise Refused([f"工单当前状态异常：{ticket.status!r}"], action="推进状态")

    fields = dict(ticket.fields)
    if evidence:
        fields.update(evidence)
    gates = tuple(gate_mod.normalize_gates(fields.get("gates"))) if "gates" in fields else ticket.gates
    snapshot = replace(ticket, fields=fields, gates=gates)

    pending = gate_mod.pending(snapshot.gates, snapshot.approvals)
    current_label = cfg.state_label(ticket.status)

    # ── 1. 转移合法性 ──────────────────────────────────────
    if ticket.status == BLOCKED:
        if target != "ready":
            raise Refused(
                [
                    f"当前处于{cfg.state_label(BLOCKED)}，只能回到{cfg.state_label('ready')}，"
                    f"不能直接进入{cfg.state_label(target)}"
                ],
                action="推进状态",
                hint="批准补齐后先回到待执行，再按主链推进",
            )
        if pending:
            raise Refused(
                [gate_mod.pending_message(cfg, pending)],
                action="推进状态",
                hint="先登记批准：python3 cli.py approve --gate <id> --by <人>",
            )
    elif target == BLOCKED:
        expected = NEXT_STATE.get(ticket.status)
        if ticket.status != "ready":
            raise Refused(
                [
                    f"只有{cfg.state_label('ready')}才能进入{cfg.state_label(BLOCKED)}，"
                    f"当前是{current_label}"
                ],
                action="推进状态",
            )
        if not pending:
            raise Refused(
                ["本工单没有待批准的批准点，不需要进入待批准状态"],
                action="推进状态",
                hint="直接推进到下一步即可",
            )
    elif target != NEXT_STATE.get(ticket.status):
        expected = NEXT_STATE.get(ticket.status)
        if expected is None:
            raise Refused(
                [f"工单已{current_label}，主链已走完，不能再推进"],
                action="推进状态",
            )
        raise Refused(
            [
                f"不可跳步：{current_label}之后只能进入{cfg.state_label(expected)}，"
                f"不能直接进入{cfg.state_label(target)}"
            ],
            action="推进状态",
        )

    # ── 2. 批准点闸门（N5）────────────────────────────────
    if target == "executed" and pending:
        raise Refused(
            [gate_mod.pending_message(cfg, pending)],
            action="推进状态",
            hint=f"先进入{cfg.state_label(BLOCKED)}并登记批准，再执行",
        )

    # ── 3. 进入条件（N3/N4/N6）────────────────────────────
    reasons = entry_violations(cfg, target, snapshot, probe=probe)
    if reasons:
        raise Refused(reasons, action=f"进入{cfg.state_label(target)}")

    event: Dict[str, Any] = {
        "type": "transitioned",
        "ticket": ticket.ticket_id,
        "from": ticket.status,
        "to": target,
    }
    if by:
        event["by"] = by
    if evidence:
        event["evidence"] = evidence
    if at:
        require_iso(at)
        event["at"] = at
    return event


# 展示顺序与"以标签而非原值显示"的字段：N12 不允许裸代码值漏到界面上
FIELD_ORDER = (
    "object_id",
    "original_text",
    "read_scope",
    "expected_hits",
    "backup_path",
    "change_plan",
    "rollback_plan",
    "scope",
    "executor",
    "executed_at",
    "verify_result",
    "ledger_ref",
    "result",
    "asked_at",
    "replied_at",
)
HIDDEN_KEYS = {"kind", "source", "gates", "scope"}  # scope 在抬头单独展示，避免重复
ENUM_KEYS = ("scope", "result")


def describe(cfg: Config, ticket: Ticket) -> Dict[str, Any]:
    """给 CLI / 视图用的结构化描述。所有值都用配置里的显示名（N12）。"""
    def display(key: str, value: Any) -> Any:
        if key == "scope":
            return cfg.scope_label(str(value))
        if key == "result":
            return cfg.result_label(str(value))
        return value

    ordered = [key for key in FIELD_ORDER if key in ticket.fields]
    ordered += sorted(key for key in ticket.fields if key not in FIELD_ORDER)
    field_rows = []
    for key in ordered:
        if key in HIDDEN_KEYS:
            continue
        value = display(key, ticket.fields[key])
        if key == "original_text" and isinstance(value, str) and len(value) > 120:
            value = value[:117] + "…"
        field_rows.append((cfg.field_label(key), value, key))
    pending = gate_mod.pending(ticket.gates, ticket.approvals)
    return {
        "ticket": ticket.ticket_id,
        "status": ticket.status,
        "status_label": cfg.state_label(ticket.status),
        "kind_label": cfg.kind_label(str(ticket.fields.get("kind", ""))),
        "source_label": cfg.source_label(str(ticket.fields.get("source", ""))),
        "fields": field_rows,
        "scope": ticket.fields.get("scope"),
        "scope_label": cfg.scope_label(str(ticket.fields.get("scope", "")))
        if ticket.fields.get("scope")
        else "",
        "gates": gate_mod.gate_rows(cfg, ticket.gates, ticket.approvals),
        "pending_gates": gate_mod.pending_labels(cfg, pending),
        # 待批准不是死路：补齐批准后回到待执行，因此下一步明确指向 ready
        "next_state": "ready" if ticket.status == BLOCKED else NEXT_STATE.get(ticket.status),
        "next_state_label": cfg.state_label(
            "ready" if ticket.status == BLOCKED else NEXT_STATE.get(ticket.status, "")
        )
        if (ticket.status == BLOCKED or ticket.status in NEXT_STATE)
        else "",
    }
