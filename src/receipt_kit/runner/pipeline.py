"""四段编排：预检 → 备份 → 执行 → 回读，把「六段式骨架」变成一条命令。

纪律（直接来自真实工单的六段式）：
1. 默认干跑：只预检 + 备份，不给 --execute 绝不执行；
2. 备份未成不得执行（文件不存在/为空即拒绝）；
3. 没有回读命令不算完成（不提供直接拒绝，执行完也不闭环）；
4. 每个阶段都写进事实源；失败也要留痕，回执照样生成。
"""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, List, Optional, Sequence

from receipt_kit.core import gate as gate_mod
from receipt_kit.core import schema
from receipt_kit.core.clock import now_iso
from receipt_kit.core.config import Config
from receipt_kit.core.errors import Refused, StoreError
from receipt_kit.core.store import Store
from receipt_kit.runner.exec import RunnerError, run_argv, sha256_file
from receipt_kit.runner.receipt import render_receipt
from receipt_kit.runner.types import (
    EXIT_COMMAND,
    EXIT_ENV,
    EXIT_OK,
    EXIT_REFUSED,
    RunOutcome,
    RunSpec,
    Stage,
)


_HITS_PATTERN = re.compile(r"^\s*hits\s*=\s*(\d+)\s*$", re.MULTILINE)


def _read_hits(result: Any) -> Optional[int]:
    """从预检的完整 stdout 里读最后一行 `hits=N`（日志文件优先，回退到截断摘要）。"""
    text = ""
    path = getattr(result, "stdout_path", "") or ""
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            text = ""
    if not text:
        text = getattr(result, "stdout_excerpt", "") or ""
    matches = _HITS_PATTERN.findall(text)
    return int(matches[-1]) if matches else None


def _intent_text(spec: RunSpec) -> str:
    return f"{spec.intent}\n$ {' '.join(spec.command)}".strip()


def run(
    spec: RunSpec,
    cfg: Config,
    store: Store,
    clock: Callable[[], str] = now_iso,
) -> RunOutcome:
    started = clock()
    events: List[Dict[str, Any]] = store.read_events()
    ticket_id = schema.new_ticket_id(events, started)
    receipt_dir = os.path.abspath(spec.receipt_dir)
    os.makedirs(receipt_dir, exist_ok=True)
    os.makedirs(spec.log_dir, exist_ok=True)
    receipt_path = os.path.join(receipt_dir, f"{ticket_id}.md")

    stages: List[Stage] = []
    state: Dict[str, Any] = {
        "status": "intake",
        "sha": "",
        "size": 0,
        "expected_hits": spec.expect_hits,
        "observed_hits": None,
    }

    def current() -> schema.Ticket:
        return schema.Ticket.from_events(ticket_id, events)

    def append(event: Dict[str, Any], at: Optional[str] = None) -> None:
        result = store.append(event, at=at or clock())
        events.append(result.event)

    def note(text: str) -> None:
        try:
            append({"type": "note", "ticket": ticket_id, "note": text})
        except (Refused, StoreError):
            pass  # 记录失败不能掩盖主流程的错误

    def finish(exit_code: int, message: str, conclusion: str = "") -> RunOutcome:
        outcome = RunOutcome(
            ticket_id=ticket_id,
            status=state["status"],
            exit_code=exit_code,
            message=message,
            receipt_path=receipt_path,
            stages=list(stages),
            backup_sha256=state["sha"],
            backup_size=state["size"],
            started_at=started,
            finished_at=clock(),
            events_written=len(events),
            conclusion_label=conclusion,
            expected_hits=state["expected_hits"],
            observed_hits=state["observed_hits"],
        )
        try:
            with open(receipt_path, "w", encoding="utf-8") as handle:
                handle.write(render_receipt(spec, outcome, cfg, stages, events))
        except OSError as exc:
            raise RunnerError(f"回执写入失败：{receipt_path}（{exc}）") from exc
        return outcome

    # ── 建档 ────────────────────────────────────────────────
    append(
        schema.open_ticket(
            cfg,
            ticket_id,
            spec.kind,
            spec.source,
            _intent_text(spec),
            at=started,
            by=spec.by,
            extra={"ticket_ref": spec.ticket_ref} if spec.ticket_ref else None,
        ),
        at=started,
    )

    # ── 前置校验：缺证据就什么都不做 ────────────────────────
    missing: List[str] = []
    if not spec.backup_command or not spec.backup_to:
        missing.append("备份（--backup + --backup-to）")
    if not spec.verify_command:
        missing.append("回读（--verify）")
    if not spec.rollback:
        missing.append("回滚方案（--rollback）")
    if missing:
        note("拒绝执行：缺少 " + "、".join(missing))
        return finish(
            EXIT_REFUSED,
            "缺少必要证据：" + "、".join(missing) + "；未执行任何命令",
            conclusion="被拒绝，未执行",
        )

    scope_problems = gate_mod.validate_scope(cfg, spec.scope) + gate_mod.check_declared(cfg, spec.gates)
    if scope_problems:
        note("拒绝执行：" + "；".join(scope_problems))
        return finish(EXIT_REFUSED, "；".join(scope_problems), conclusion="被拒绝，未执行")

    # ── ① 预检 ──────────────────────────────────────────────
    if spec.precheck:
        try:
            result = run_argv(
                spec.precheck, "01-precheck", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
            )
        except RunnerError as exc:
            note(str(exc))
            return finish(EXIT_ENV, str(exc), conclusion="预检未执行（环境错误）")
        stages.append(Stage("precheck", "预检", result))
        if not result.ok:
            note(f"预检未通过：exit={result.exit_code} 超时={result.timed_out}")
            return finish(
                EXIT_REFUSED,
                f"预检未通过（exit {result.exit_code}），已中止，未执行任何变更",
                conclusion="预检未通过，未执行",
            )
        observed_hits: Optional[int] = None
        if spec.expect_hits is not None:
            observed_hits = _read_hits(result)
            state["observed_hits"] = observed_hits
            if observed_hits is None:
                note("预检未按约定报告命中数（stdout 需输出一行 hits=N）")
                return finish(
                    EXIT_REFUSED,
                    "预检未报告命中数（约定输出 hits=N）；无法确认范围，已中止，未执行任何变更",
                    conclusion="预检未报告命中数，未执行",
                )
            if observed_hits != spec.expect_hits:
                note(f"命中数与期望不符：实际 {observed_hits}，期望 {spec.expect_hits}")
                return finish(
                    EXIT_REFUSED,
                    f"命中数与期望不符：实际 {observed_hits}，期望 {spec.expect_hits}；"
                    "疑似范围过大或条件不对，已中止，未执行任何变更",
                    conclusion="命中数与期望不符，未执行",
                )
        evidence = {
            "read_scope": " ".join(spec.precheck),
            "expected_hits": spec.expect_hits if spec.expect_hits is not None else 0,
            "observed_hits": observed_hits,
        }
    else:
        stages.append(Stage("precheck", "预检", skipped=True, note="未声明预检命令（建议提供）"))
        evidence = {"read_scope": "（未执行预检）", "expected_hits": 0}

    try:
        append(schema.advance(cfg, current(), "precheck", evidence=evidence, at=clock(), by=spec.by))
        state["status"] = "precheck"
    except Refused as exc:
        note(f"进入已预检失败：{exc}")
        return finish(EXIT_REFUSED, str(exc))

    # ── ② 备份 ──────────────────────────────────────────────
    backup_path = os.path.abspath(str(spec.backup_to))
    try:
        result = run_argv(
            spec.backup_command or (), "02-backup", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
        )
    except RunnerError as exc:
        note(str(exc))
        return finish(EXIT_ENV, str(exc), conclusion="备份未执行（环境错误）")
    stages.append(Stage("backup", "备份", result))
    if not result.ok:
        note(f"备份失败：exit={result.exit_code} 超时={result.timed_out}")
        return finish(EXIT_REFUSED, "备份命令失败，已中止，未执行任何变更", conclusion="备份失败，未执行")
    if not os.path.isfile(backup_path) or os.path.getsize(backup_path) == 0:
        note(f"备份产物不是文件或为空：{backup_path}")
        return finish(
            EXIT_REFUSED,
            f"备份未成功：{backup_path} 不是普通文件或为空；备份未成不得执行",
            conclusion="备份未成功，未执行",
        )

    state["sha"] = sha256_file(backup_path)
    state["size"] = os.path.getsize(backup_path)
    try:
        append(
            schema.advance(
                cfg,
                current(),
                "backup",
                evidence={"backup_path": backup_path},
                at=clock(),
                by=spec.by,
            )
        )
        state["status"] = "backup"
    except Refused as exc:
        note(f"进入已备份失败：{exc}")
        return finish(EXIT_REFUSED, str(exc), conclusion="被拒绝，未执行")

    # ── 干跑：走完「待执行」校验后停下（不执行、不批准）──────
    if not spec.execute:
        try:
            append(
                schema.advance(
                    cfg,
                    current(),
                    "ready",
                    evidence={
                        "change_plan": " ".join(spec.command),
                        "rollback_plan": spec.rollback,
                        "scope": spec.scope,
                        "gates": list(spec.gates),
                    },
                    at=clock(),
                    by=spec.by,
                )
            )
            state["status"] = "ready"
        except Refused as exc:
            note(f"进入待执行失败：{exc}")
            return finish(EXIT_REFUSED, str(exc), conclusion="被拒绝，未执行")
        note("干跑结束：已预检与备份，未执行变更")
        return finish(
            EXIT_OK,
            "干跑完成：已预检与备份，未执行变更（加 --execute 才真正执行）",
            conclusion="干跑：已预检+备份，未执行",
        )

    # ── ③ 待执行 + 批准 ─────────────────────────────────────
    try:
        append(
            schema.advance(
                cfg,
                current(),
                "ready",
                evidence={
                    "change_plan": " ".join(spec.command),
                    "rollback_plan": spec.rollback,
                    "scope": spec.scope,
                    "gates": list(spec.gates),
                },
                at=clock(),
                by=spec.by,
            )
        )
        state["status"] = "ready"
    except Refused as exc:
        note(f"进入待执行失败：{exc}")
        return finish(EXIT_REFUSED, str(exc), conclusion="被拒绝，未执行")

    if spec.gates:
        if not spec.approved_by:
            note("待批准：未提供 --approved-by")
            return finish(
                EXIT_REFUSED,
                "存在批准点但未给出批准人；停在待执行，未执行任何变更",
                conclusion="待批准，未执行",
            )
        for gate_id in spec.gates:
            try:
                append(gate_mod.approval_event(cfg, current(), gate_id, spec.approved_by, clock()))
            except Refused as exc:
                note(f"批准登记失败：{exc}")
                return finish(EXIT_REFUSED, str(exc), conclusion="批准登记失败，未执行")

    # ── ④ 执行 ──────────────────────────────────────────────
    try:
        result = run_argv(
            spec.command, "03-execute", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
        )
    except RunnerError as exc:
        note(str(exc))
        return finish(EXIT_ENV, str(exc), conclusion="执行未完成（环境错误）")
    stages.append(Stage("execute", "执行", result))
    try:
        append(
            schema.advance(
                cfg,
                current(),
                "executed",
                evidence={"executor": spec.by or "cli", "executed_at": clock()},
                at=clock(),
                by=spec.by,
            )
        )
        state["status"] = "executed"
    except Refused as exc:
        note(f"进入已执行失败：{exc}")
        return finish(EXIT_REFUSED, str(exc), conclusion="被拒绝，未执行")

    if not result.ok:
        if result.timed_out:
            note(f"执行超时：超过 {spec.timeout} 秒")
            return finish(
                EXIT_COMMAND,
                f"命令超时（超过 {spec.timeout} 秒），已记录但未回读；请确认现场状态并按回滚方案处理",
                conclusion="执行超时，未完成",
            )
        note(f"执行失败：exit={result.exit_code}")
        return finish(
            EXIT_COMMAND,
            f"命令执行失败（exit {result.exit_code}），已记录但未回读；请按回滚方案处理",
            conclusion="执行失败，未完成",
        )

    # ── ⑤ 回读 ──────────────────────────────────────────────
    try:
        result = run_argv(
            spec.verify_command or (), "04-verify", cwd=spec.cwd, timeout=spec.timeout, log_dir=spec.log_dir
        )
    except RunnerError as exc:
        note(str(exc))
        return finish(EXIT_ENV, str(exc), conclusion="回读未执行（环境错误）")
    stages.append(Stage("verify", "回读", result))
    if not result.ok:
        note(f"回读未通过：exit={result.exit_code}")
        return finish(
            EXIT_COMMAND,
            "回读未通过：变更可能未生效或存在残留；未闭环，请按回滚方案处理",
            conclusion="回读未通过，未闭环",
        )

    # ── ⑥ 入账 + 闭环 ───────────────────────────────────────
    try:
        append(
            schema.advance(
                cfg,
                current(),
                "verified",
                evidence={"verify_result": "回读一致（exit 0）"},
                at=clock(),
                by=spec.by,
            )
        )
        append(
            schema.advance(
                cfg,
                current(),
                "ledgered",
                evidence={"ledger_ref": receipt_path},
                at=clock(),
                by=spec.by,
            )
        )
        append(
            schema.advance(
                cfg,
                current(),
                "closed",
                evidence={"result": "resolved"},
                at=clock(),
                by=spec.by,
            )
        )
        state["status"] = "closed"
    except Refused as exc:
        note(f"收尾失败：{exc}")
        return finish(EXIT_REFUSED, str(exc), conclusion="收尾失败，未闭环")

    return finish(EXIT_OK, "已完成并闭环", conclusion="成功闭环")
