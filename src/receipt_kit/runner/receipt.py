"""回执渲染：一次危险操作跑完，产出一份可归档、可粘贴进台账的 Markdown 回执。

回执的三个用途：
1. 给人看：这次到底做了什么、凭什么是安全的；
2. 给台账用：底部直接给一行四段式台账，不用再手抄；
3. 给审计用：每个结论都指回事实源事件序号（trace 可展开）。
"""

from __future__ import annotations

import shlex
from typing import Any, Dict, List, Sequence

from receipt_kit.core.config import Config
from receipt_kit.report import ledger as ledger_mod
from receipt_kit.runner.types import RunOutcome, RunSpec, Stage


def _command_text(argv: Sequence[str], limit: int = 64) -> str:
    text = shlex.join([str(item) for item in argv])
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _stage_rows(stages: Sequence[Stage]) -> List[str]:
    lines = ["| 阶段 | 命令 | 退出码 | 耗时 | 说明 |", "|---|---|---|---|---|"]
    for stage in stages:
        if stage.result is None:
            lines.append(f"| {stage.label} | — | — | — | {stage.note or '未执行'} |")
            continue
        result = stage.result
        code = "超时" if result.timed_out else str(result.exit_code)
        note = stage.note or ("通过" if result.ok else "失败")
        lines.append(
            f"| {stage.label} | `{_command_text(result.argv)}` | {code} | "
            f"{round(result.duration_ms / 1000, 2)}s | {note} |"
        )
    return lines


def render_receipt(
    spec: RunSpec,
    outcome: RunOutcome,
    cfg: Config,
    stages: Sequence[Stage],
    events: Sequence[Dict[str, Any]],
) -> str:
    ticket_events = [event for event in events if event.get("ticket") == outcome.ticket_id]
    rows = ledger_mod.build_rows(cfg, ticket_events)
    ledger_line = ledger_mod.row_markdown(rows[0]) if rows else ""
    seqs = [int(event.get("seq") or 0) for event in ticket_events]
    seq_range = f"#{min(seqs)} 到 #{max(seqs)}" if seqs else "—"

    lines: List[str] = []
    lines.append(f"# 变更回执 · {spec.intent}")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 工单 | {outcome.ticket_id} |")
    if spec.ticket_ref:
        lines.append(f"| 外部工单 | {spec.ticket_ref} |")
    lines.append(f"| 结论 | **{outcome.conclusion}** |")
    lines.append(f"| 说明 | {outcome.message} |")
    lines.append(f"| 开始 | {outcome.started_at} |")
    lines.append(f"| 结束 | {outcome.finished_at} |")
    lines.append(f"| 执行人 | {spec.by or '—'} |")
    if spec.gates:
        lines.append(f"| 批准点 | {'、'.join(cfg.gate_label(gate) for gate in spec.gates)}（{spec.approved_by or '未批准'}） |")
    lines.append(f"| 影响范围 | {cfg.scope_label(spec.scope)} |")
    lines.append("")
    lines.append("## 一、执行链")
    lines.append("")
    lines.extend(_stage_rows(stages))
    lines.append("")
    lines.append("完整命令：")
    lines.append("")
    lines.append("```bash")
    if spec.precheck:
        lines.append("预检：" + shlex.join(spec.precheck))
    if spec.backup_command:
        lines.append("备份：" + shlex.join(spec.backup_command))
    lines.append("执行：" + shlex.join(spec.command))
    if spec.verify_command:
        lines.append("回读：" + shlex.join(spec.verify_command))
    lines.append("```")
    lines.append("")
    lines.append("## 二、证据")
    lines.append("")
    if outcome.backup_sha256:
        lines.append(
            f"- 备份：`{spec.backup_to}`（sha256 `{outcome.backup_sha256}`，{outcome.backup_size} 字节）"
        )
    else:
        lines.append(f"- 备份：{spec.backup_to or '未提供（已拒绝执行）'}")
    lines.append(f"- 预检：{' '.join(spec.precheck) if spec.precheck else '未执行'}")
    if outcome.expected_hits is not None:
        observed = outcome.observed_hits
        lines.append(
            f"- 预检命中：期望 {outcome.expected_hits} / 实际 {observed if observed is not None else '未报告'}"
            "（声明 --expect-hits 后必须相等）"
        )
    lines.append(f"- 回读：{' '.join(spec.verify_command) if spec.verify_command else '未提供'}")
    lines.append(f"- 回滚方案：{spec.rollback or '未提供'}")
    lines.append("")
    lines.append("## 三、台账行（可直接粘贴）")
    lines.append("")
    lines.append("```markdown")
    if ledger_line:
        lines.append(ledger_mod.HEADER[0])
        lines.append(ledger_mod.HEADER[1])
        lines.append(ledger_line)
    else:
        lines.append("（未生成：本次没有可入账的工单）")
    lines.append("```")
    lines.append("")
    lines.append("## 四、数字出处")
    lines.append("")
    lines.append(f"- 本回执由事实源事件 {seq_range} 生成。")
    lines.append("- 展开任一事件：`trace --seq <序号>`；重生成台账：`ledger --store <事实源> --out 台账.md`。")
    lines.append("")
    lines.append("## 五、边界")
    lines.append("")
    lines.append("- 命令按参数直接执行，**不经过 shell**；管道、通配符、重定向都不生效。")
    lines.append(f"- 每个命令超时上限 {spec.timeout} 秒；超时按失败处理，不会继续往下走。")
    lines.append(f"- 完整输出在日志目录：`{spec.log_dir}`。")
    return "\n".join(lines).rstrip() + "\n"
