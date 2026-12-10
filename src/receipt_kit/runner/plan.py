"""plan：只读预检 + 影响预览 → 给审批人看的「变更方案」。

为什么不直接跑 run：审批人要判断「这条命令到底会改什么」，而不是等执行完再补回执。
plan 只做只读动作（预检、预览），产出一份 Markdown：命中数、样例行、命令、回滚方案、检查清单。
它不写事实源、不改任何业务数据；真正执行仍然要人拿方案去走 receipt run。
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from receipt_kit.core.clock import now_iso
from receipt_kit.runner.exec import RunnerError, read_hits, run_argv

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_ENV = 2

PREVIEW_LIMIT = 2500
PRECHECK_LIMIT = 1500


@dataclass
class PlanSpec:
    intent: str
    precheck: Sequence[str]
    rollback: str
    scope: str
    command: Sequence[str] = ()
    expect_hits: Optional[int] = None
    preview: Sequence[str] = ()
    by: str = ""
    ticket_ref: str = ""
    timeout: int = 300
    cwd: Optional[str] = None
    log_dir: str = "receipts/logs"
    out: str = ""


@dataclass
class PlanResult:
    exit_code: int
    message: str
    path: str
    observed_hits: Optional[int] = None
    ready: bool = False


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text or "（无输出）"
    return text[:limit] + f"\n…（已截断，完整输出见日志）"


def _fence(text: str) -> str:
    return "```text\n" + text + "\n```"


def build(spec: PlanSpec) -> PlanResult:
    os.makedirs(spec.log_dir, exist_ok=True)
    started = now_iso()
    preview_text = ""
    precheck_text = ""
    observed: Optional[int] = None
    ready = True
    reason = ""

    try:
        precheck_result = run_argv(
            spec.precheck, "plan-precheck", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
        )
    except RunnerError as exc:
        return PlanResult(EXIT_ENV, str(exc), spec.out, None, False)
    precheck_text = precheck_result.stdout_excerpt or ""
    observed = read_hits(precheck_result)
    if not precheck_result.ok:
        ready = False
        reason = f"预检未通过（exit {precheck_result.exit_code}）"
    elif spec.expect_hits is not None and observed is None:
        ready = False
        reason = "预检未报告命中数（约定输出 hits=N）"
    elif spec.expect_hits is not None and observed != spec.expect_hits:
        ready = False
        reason = f"命中数与期望不符：实际 {observed}，期望 {spec.expect_hits}"

    if spec.preview and ready:
        try:
            preview_result = run_argv(
                spec.preview, "plan-preview", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
            )
        except RunnerError as exc:
            return PlanResult(EXIT_ENV, str(exc), spec.out, observed, False)
        preview_text = preview_result.stdout_excerpt or ""
        if not preview_result.ok:
            ready = False
            reason = f"影响预览命令未通过（exit {preview_result.exit_code}）"

    lines: List[str] = []
    lines.append(f"# 变更方案 · {spec.intent}")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 生成时间 | {started} |")
    lines.append(f"| 发起人 | {spec.by or '—'} |")
    lines.append(f"| 外部工单 | {spec.ticket_ref or '—'} |")
    lines.append(f"| 影响范围 | {spec.scope} |")
    lines.append(f"| 结论 | **{'可以提交审批' if ready else '不可提交：' + reason}** |")
    lines.append("")
    lines.append("## 要执行的命令")
    lines.append("")
    lines.append("```bash")
    lines.append(shlex.join(spec.command) if spec.command else "（未提供）")
    lines.append("```")
    lines.append("")
    lines.append("## 回滚方案")
    lines.append("")
    lines.append(spec.rollback or "（未提供）")
    lines.append("")
    lines.append("## 预检（只读）")
    lines.append("")
    lines.append(f"- 命令：`{shlex.join(spec.precheck)}`")
    if spec.expect_hits is not None:
        lines.append(f"- 命中：期望 {spec.expect_hits} / 实际 {observed if observed is not None else '未报告'}")
    else:
        lines.append(f"- 命中：{observed if observed is not None else '未报告'}（未声明 --expect-hits）")
    lines.append("")
    lines.append(_fence(_clip(precheck_text, PRECHECK_LIMIT)))
    lines.append("")
    lines.append("## 影响预览（只读样例）")
    lines.append("")
    if spec.preview:
        lines.append(f"- 命令：`{shlex.join(spec.preview)}`")
        lines.append("")
        lines.append(_fence(_clip(preview_text, PREVIEW_LIMIT)))
    else:
        lines.append("（未提供预览命令；建议用 `receipt adapter` 生成的 `preview.sh`）")
    lines.append("")
    lines.append("## 审批检查清单")
    lines.append("")
    lines.append("- [ ] 影响范围是否就是预期的那些行？")
    lines.append("- [ ] 备份是否覆盖整行数据（不是只备份主键）？")
    lines.append("- [ ] 回滚方案是否可执行、是否有人能执行？")
    lines.append("- [ ] 是否在允许的变更窗口内？")
    lines.append("")
    lines.append("## 下一步")
    lines.append("")
    lines.append("审批通过后用 `receipt run` 执行（把方案里的证据填进去）：")
    lines.append("")
    lines.append("```bash")
    lines.append("receipt run \\")
    lines.append(f'  --intent "{spec.intent}" \\')
    if spec.ticket_ref:
        lines.append(f"  --ticket-id {spec.ticket_ref} \\")
    lines.append(f'  --precheck "{shlex.join(spec.precheck)}" --expect-hits {observed if observed is not None else "<命中数>"} \\')
    lines.append('  --backup "…" --backup-to "…" \\')
    lines.append('  --verify "…" \\')
    lines.append(f'  --rollback "{spec.rollback}" --scope {spec.scope} \\')
    lines.append(f"  -- {shlex.join(spec.command) if spec.command else '…'}")
    lines.append("```")
    lines.append("")
    lines.append("> 本方案由只读命令生成，不写入事实源、不改业务数据。")

    text = "\n".join(lines).rstrip() + "\n"
    if spec.out:
        parent = os.path.dirname(os.path.abspath(spec.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(spec.out, "w", encoding="utf-8") as handle:
            handle.write(text)
    return PlanResult(EXIT_OK if ready else EXIT_REFUSED, reason, spec.out, observed, ready)
