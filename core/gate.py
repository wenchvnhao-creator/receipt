"""C3 gate：人工批准点 + 影响范围档位。

两条硬纪律：
1. 影响范围未声明即为 None，不许默认全改（N4/ST-004）。
2. 批准点非空时必须停在 blocked，系统不自行推进（N5/ST-005）。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .config import Config
from .errors import Refused


def normalize_gates(value: Any) -> List[str]:
    """把 'a,b' / ['a','b'] / ('a',) / None 统一成去重的有序列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.replace("，", ",").split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(part).strip() for part in value]
    else:
        raise Refused([f"批准点声明格式不对：{value!r}，应为逗号分隔字符串或列表"], action="解析批准点")
    result: List[str] = []
    for item in items:
        if item and item not in result:
            result.append(item)
    return result


def validate_scope(cfg: Config, scope: Any) -> List[str]:
    """影响范围必须是配置里声明的档位之一；None/空串一律拒绝。"""
    if scope is None or (isinstance(scope, str) and not scope.strip()):
        return [
            "未声明影响范围（scope=null）：未定即视为空，不许默认全改，"
            "因此不得进入待执行状态"
        ]
    if not isinstance(scope, str):
        return [f"影响范围必须是档位 id 字符串，实际是 {type(scope).__name__}"]
    if scope not in cfg.scope_ids():
        options = " / ".join(f"{sid}={cfg.scope_label(sid)}" for sid in cfg.scope_ids())
        return [f"未知影响范围档位：{scope!r}；可用档位：{options}"]
    return []


def check_declared(cfg: Config, gate_ids: Iterable[str]) -> List[str]:
    """批准点必须在配置里定义过，否则是配置引用错误，不能默默放行。"""
    unknown = [gate_id for gate_id in gate_ids if not cfg.known_gate(gate_id)]
    if not unknown:
        return []
    options = " / ".join(f"{gid}={cfg.gate_label(gid)}" for gid in cfg.gates)
    return [f"未定义的批准点：{', '.join(unknown)}；可用批准点：{options}"]


def pending(declared: Sequence[str], approvals: Mapping[str, Any]) -> List[str]:
    """尚未取得批准的批准点。approvals 的键是已批准过的 gate id。"""
    return [gate_id for gate_id in declared if gate_id not in approvals]


def pending_labels(cfg: Config, gate_ids: Iterable[str]) -> List[str]:
    return [cfg.gate_label(gate_id) for gate_id in gate_ids]


def pending_message(cfg: Config, gate_ids: Sequence[str]) -> str:
    labels = "、".join(pending_labels(cfg, gate_ids))
    return f"存在未批准的批准点：{labels}；此时只能进入待批准状态，不能自行推进"


def approvals_complete(declared: Sequence[str], approvals: Mapping[str, Any]) -> bool:
    return not pending(declared, approvals)


def gate_rows(cfg: Config, declared: Sequence[str], approvals: Mapping[str, Any]) -> List[Tuple[str, str, str]]:
    """给 CLI 展示用：(批准点 id, 显示名, 状态)。"""
    rows = []
    for gate_id in declared:
        approved = approvals.get(gate_id)
        if approved:
            state = f"已批准（{approved.get('approver', '?')} @ {approved.get('at', '?')}）"
        else:
            role = (cfg.gates.get(gate_id) or {}).get("approverRole", "")
            state = f"未批准" + (f"（需{role}）" if role else "")
        rows.append((gate_id, cfg.gate_label(gate_id), state))
    return rows


def approval_event(
    cfg: Config,
    ticket,
    gate_id: str,
    approver: str,
    at: str,
    note: str = "",
) -> Dict[str, Any]:
    """登记一次人工批准。批准不等于推进：推进仍要人再下一条命令。"""
    if not cfg.known_gate(gate_id):
        raise Refused(
            [f"未定义的批准点：{gate_id}；可用：{', '.join(cfg.gates)}"],
            action="登记批准",
        )
    if gate_id not in ticket.gates:
        declared = "、".join(ticket.gates) if ticket.gates else "（本工单未声明任何批准点）"
        raise Refused(
            [f"批准点 {gate_id} 未在本工单声明过；已声明：{declared}"],
            action="登记批准",
            hint="先推进到待执行并声明批准点，再登记批准",
        )
    if not isinstance(approver, str) or not approver.strip():
        raise Refused(["批准人不能为空：批准必须可追溯到人"], action="登记批准")
    if gate_id in ticket.approvals:
        previous = ticket.approvals[gate_id]
        raise Refused(
            [f"批准点 {gate_id} 已由 {previous.get('approver')} 于 {previous.get('at')} 批准过"],
            action="登记批准",
            hint="批准记录只追加，不重复登记",
        )
    event = {
        "type": "approved",
        "ticket": ticket.ticket_id,
        "gate": gate_id,
        "approver": approver,
        "at": at,
    }
    if note:
        event["note"] = note
    return event
