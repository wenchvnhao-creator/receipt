#!/usr/bin/env python3
"""receipt 命令行：M0 的可运行入口。

退出码约定（便于脚本与 CI 判定，不看输出里的对勾）：
  0  成功
  1  业务规则拒绝（缺证据、跳步、批准点未过、备份缺失…）
  2  配置或事实源错误（配置非法、文件损坏、路径不对）

用法示例：
  receipt demo
  receipt new --kind data-change --source wechat --text "……"
  receipt advance --id T-20261209-001 --to precheck --evidence read_scope="select …" --evidence expected_hits=1
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from typing import Any, Dict, List, Optional

from receipt_kit import __version__
from receipt_kit.adapters import AdapterError, convert as convert_mod
from receipt_kit.adapters import db as db_adapter
from receipt_kit.core import classifier
from receipt_kit.core import gate as gate_mod
from receipt_kit.core import parser as parser_mod
from receipt_kit.core import provenance as prov_mod
from receipt_kit.core import redact as redact_mod
from receipt_kit.core import schema
from receipt_kit.core import sla as sla_mod
from receipt_kit.core import verify as verify_mod
from receipt_kit.core.clock import now_iso, require_iso
from receipt_kit.core.config import (
    Config,
    ConfigError,
    config_dir,
    default_config_path,
    load_config,
)
from receipt_kit.core.errors import Refused, StoreError
from receipt_kit.core.redact import RedactError
from receipt_kit.core.store import Store
from receipt_kit.report import docx as docx_mod
from receipt_kit.report import html as html_mod
from receipt_kit.report import ledger as ledger_mod
from receipt_kit.report import render as render_mod
from receipt_kit.report import scan as scan_mod
from receipt_kit.report import search as search_mod
from receipt_kit.runner import pipeline as run_pipeline
from receipt_kit.runner import mcp as mcp_mod
from receipt_kit.runner import plan as plan_mod
from receipt_kit.runner.exec import RunnerError
from receipt_kit.runner.types import RunSpec

# 运行期产物默认落在**当前目录**（而不是包目录），装成 wheel 后也不会往 site-packages 写数据。
DEFAULT_STORE = os.path.join(os.getcwd(), "data", "tickets.jsonl")
DEFAULT_CONFIG = default_config_path()
# run/ledger 面向「危险操作回执」，默认用不绑行业的通用口径
GENERIC_CONFIG = os.path.join(config_dir(), "generic.zh-CN.json")
DEFAULT_RUN_STORE = os.path.join(os.getcwd(), "data", "receipts.jsonl")


# ── 输出 ────────────────────────────────────────────────────
def ok(message: str) -> None:
    print(f"✓ {message}")


def bad(message: str) -> None:
    sys.stdout.flush()
    print(f"✗ {message}", file=sys.stderr)


def line(char: str = "─", width: int = 56) -> None:
    print(char * width)


def failure(exc: Exception) -> int:
    """把异常翻译成退出码。1=业务拒绝，2=环境错误。"""
    if isinstance(exc, Refused):
        bad(str(exc))
        return 1
    if isinstance(exc, (ConfigError, StoreError, RedactError, AdapterError, RunnerError)):
        bad(str(exc))
        return 2
    bad(f"未预期的错误：{exc.__class__.__name__}: {exc}")
    return 2


# ── 公共装配 ────────────────────────────────────────────────
def cfg_path(args) -> str:
    return getattr(args, "config", None) or DEFAULT_CONFIG


def store_path(args) -> str:
    return getattr(args, "store", None) or DEFAULT_STORE


def at_value(args):
    return getattr(args, "at", None)


def open_store(args) -> Store:
    return Store(store_path(args))


def load_cfg(args) -> Config:
    return load_config(cfg_path(args))


def load_tickets(store: Store) -> Dict[str, schema.Ticket]:
    return schema.index(store.read_events())


def require_ticket(store: Store, ticket_id: Optional[str]) -> schema.Ticket:
    tickets = load_tickets(store)
    if not tickets:
        raise Refused(["事实源里还没有任何工单"], action="查找工单", hint="先执行 new 建档")
    if not ticket_id:
        raise Refused(
            [f"需要 --id；现有工单：{', '.join(tickets)}"], action="查找工单"
        )
    if ticket_id not in tickets:
        raise Refused(
            [f"找不到工单 {ticket_id}；现有工单：{', '.join(tickets)}"], action="查找工单"
        )
    return tickets[ticket_id]


def parse_evidence(pairs: Optional[List[str]]) -> Dict[str, Any]:
    evidence: Dict[str, Any] = {}
    for raw in pairs or []:
        if "=" not in raw:
            raise Refused(
                [f"证据格式不对：{raw!r}，应为 键=值"],
                action="解析证据",
                hint="例：--evidence expected_hits=1",
            )
        key, value = raw.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            raise Refused([f"证据键不能为空：{raw!r}"], action="解析证据")
        if key == "gates":
            evidence[key] = gate_mod.normalize_gates(value)
        elif key in ("expected_hits",):
            try:
                evidence[key] = int(value)
            except ValueError:
                raise Refused(
                    [f"{key} 需要整数，收到 {value!r}"], action="解析证据"
                )
        else:
            evidence[key] = value
    return evidence


def read_text(path: str) -> str:
    if not os.path.exists(path):
        raise StoreError(f"文件不存在：{path}")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except UnicodeDecodeError as exc:
        raise StoreError(f"文件不是 UTF-8 文本：{path}（{exc.reason}）") from exc


def write_text(path: str, text: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def load_names(path) -> List[str]:
    """姓名名单：一行一个，# 开头为注释。名单必须显式枚举（禁止宽泛正则）。"""
    if not path:
        return []
    return [
        line.strip()
        for line in read_text(path).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


# ── 命令 ────────────────────────────────────────────────────
def cmd_config(args) -> int:
    cfg = load_cfg(args)
    print(f"配置：{cfg.path}")
    print(f"项目：{cfg.project}　语言：{cfg.locale}")
    print("状态（显示名 ← 代码）：")
    for state in ("intake", "precheck", "backup", "ready", "executed", "verified", "ledgered", "closed", "blocked"):
        print(f"  {cfg.state_label(state)} ← {state}")
    print("工单类型：", "、".join(f"{cfg.kind_label(k)}" for k in cfg.kinds))
    print("来源渠道：", "、".join(f"{cfg.source_label(s)}" for s in cfg.sources))
    print("处理结果：", "、".join(f"{cfg.result_label(r)}" for r in cfg.results))
    print("批准点：", "、".join(f"{cfg.gate_label(g)}" for g in cfg.gates))
    print("影响范围档位（显式声明，无默认值）：")
    for scope_id in cfg.scope_ids():
        print(f"  {cfg.scope_label(scope_id)} ← {scope_id}")
    if cfg.thresholds:
        print("阈值：", json.dumps(cfg.thresholds, ensure_ascii=False))
    return 0


def cmd_new(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    events = store.read_events()
    at = at_value(args) or now_iso()
    require_iso(at)
    ticket_id = args.id or schema.new_ticket_id(events, at)
    if any(item.get("ticket") == ticket_id for item in events):
        raise Refused(
            [f"工单号 {ticket_id} 已存在；事实源只追加，不允许重新建档覆盖历史"],
            action="建档",
            hint="不传 --id，让系统按日期自动编号",
        )
    event = schema.open_ticket(
        cfg,
        ticket_id,
        args.kind,
        args.source,
        args.text,
        at=at,
        by=args.by or "",
        extra=parse_evidence(args.evidence),
    )
    result = store.append(event, at=at)
    ok(f"已建档 {ticket_id}（{cfg.kind_label(args.kind)}／{cfg.source_label(args.source)}）")
    print(f"  状态：{cfg.state_label('intake')}")
    print(f"  事实源：{store.path} 第 {result.line_no} 行")
    if result.backup_path:
        print(f"  写前备份：{result.backup_path}")
    return 0


def cmd_advance(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    ticket = require_ticket(store, args.id)
    evidence = parse_evidence(args.evidence)
    at = at_value(args) or now_iso()
    event = schema.advance(
        cfg, ticket, args.to, evidence=evidence, at=at, by=args.by or ""
    )
    result = store.append(event, at=at)
    ok(
        f"{ticket.ticket_id}：{cfg.state_label(ticket.status)} → "
        f"{cfg.state_label(args.to)}"
    )
    if result.backup_path:
        print(f"  写前备份：{result.backup_path}")
    updated = require_ticket(store, ticket.ticket_id)
    if updated.status == "blocked":
        print("  说明：已停在待批准状态，批准补齐后先回到待执行，再继续推进")
    return 0


def cmd_approve(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    ticket = require_ticket(store, args.id)
    at = at_value(args) or now_iso()
    event = gate_mod.approval_event(cfg, ticket, args.gate, args.by, at, note=args.note or "")
    result = store.append(event, at=at)
    ok(f"已登记批准：{cfg.gate_label(args.gate)}（{args.by}）")
    print(f"  事实源：{store.path} 第 {result.line_no} 行")
    if result.backup_path:
        print(f"  写前备份：{result.backup_path}")
    pending = gate_mod.pending(ticket.gates, {**ticket.approvals, args.gate: {"approver": args.by}})
    if pending:
        print(f"  仍有待批准：{'、'.join(gate_mod.pending_labels(cfg, pending))}")
    else:
        print(f"  批准点已齐，可回到{cfg.state_label('ready')}后继续推进")
    return 0


def cmd_show(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    ticket = require_ticket(store, args.id)
    info = schema.describe(cfg, ticket)
    if getattr(args, "json", False):
        if getattr(args, "html", False):
            bad("--json 与 --html 不能同时使用")
            return 2
        payload = {
            "ticket": info["ticket"],
            "status": info["status"],
            "status_label": info["status_label"],
            "kind_label": info["kind_label"],
            "source_label": info["source_label"],
            "scope_label": info["scope_label"],
            "next_state_label": info["next_state_label"],
            "fields": [
                {"label": label, "value": value, "key": key}
                for label, value, key in info["fields"]
            ],
            "gates": [
                {"gate": gate_id, "label": label, "state": state}
                for gate_id, label, state in info["gates"]
            ],
            "history": list(ticket.history),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if getattr(args, "html", False):
        events = store.read_events()
        tail = str(events[-1].get("h") or "") if events else ""
        rendered = html_mod.render_ticket_html(cfg, ticket, info, tail_digest=tail)
        if getattr(args, "out", None):
            out_path = os.path.abspath(args.out)
            parent = os.path.dirname(out_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write(rendered)
            ok(f"HTML 回执已生成：{out_path}")
        else:
            print(rendered, end="")
        return 0
    line()
    print(f"工单：{info['ticket']}")
    print(f"状态：{info['status_label']}")
    print(f"类型：{info['kind_label']}　来源：{info['source_label']}")
    if info["scope_label"]:
        print(f"影响范围：{info['scope_label']}")
    if info["status"] == "blocked":
        print(f"下一步：{info['next_state_label']}（需先补齐批准，批准后回到待执行）")
    elif info["next_state_label"]:
        print(f"下一步：{info['next_state_label']}")
    else:
        print("下一步：无（已闭环）")
    line()
    print("证据：")
    for label, value, key in info["fields"]:
        if key in ("kind", "source"):
            continue
        print(f"  {label}：{value}")
    if info["gates"]:
        print("批准点：")
        for gate_id, label, state in info["gates"]:
            print(f"  {label}：{state}")
    print("流转记录：")
    for event in ticket.history:
        kind = event.get("type")
        at = event.get("at", "")
        if kind == "opened":
            print(f"  {at}  建档（{cfg.kind_label(str(event.get('data', {}).get('kind', '')))}）")
        elif kind == "transitioned":
            print(
                f"  {at}  {cfg.state_label(str(event.get('from')))} → "
                f"{cfg.state_label(str(event.get('to')))}"
            )
        elif kind == "approved":
            print(f"  {at}  批准：{cfg.gate_label(str(event.get('gate')))}（{event.get('approver')}）")
    line()
    return 0


def cmd_list(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    tickets = load_tickets(store)
    if not tickets:
        print("（事实源里还没有工单）")
        return 0
    print(f"共 {len(tickets)} 条工单　事实源：{store.path}")
    for ticket_id, ticket in tickets.items():
        print(
            f"  {ticket_id}　{cfg.state_label(ticket.status)}　"
            f"{cfg.kind_label(str(ticket.fields.get('kind', '')))}"
        )
    return 0


def cmd_integrity(args) -> int:
    store = open_store(args)
    problems = store.integrity()
    if not problems:
        events = store.read_events()
        tail = events[-1].get("h", "") if events else ""
        ok(f"事实源健康：{store.path}（{len(events)} 个事件）")
        if getattr(args, "digest", False):
            print(f"链尾哈希：{tail or '—'}（共 {len(events)} 个事件；可发给第三方留档）")
        if getattr(args, "anchor", None):
            record = {"at": now_iso(), "events": len(events), "digest": tail}
            anchor = os.path.abspath(args.anchor)
            parent = os.path.dirname(anchor)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(anchor, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            ok(f"已追加外部锚点：{anchor}（事件 {len(events)}，链尾 {tail[:12]}…）")
        if getattr(args, "check_anchor", None):
            anchor = os.path.abspath(args.check_anchor)
            try:
                lines = [line for line in open(anchor, encoding="utf-8").read().splitlines() if line.strip()]
            except OSError as exc:
                bad(f"读不到锚点文件：{anchor}（{exc}）")
                return 2
            if not lines:
                bad(f"锚点文件为空：{anchor}")
                return 2
            last = json.loads(lines[-1])
            if last.get("digest") != tail:
                bad(
                    "锚点不一致：当前链尾 "
                    f"{tail[:12]}… ≠ 锚点 {str(last.get('digest'))[:12]}…（事实源可能被重写或回滚过）"
                )
                return 1
            ok(f"锚点一致：{anchor}（事件 {last.get('events')}，锚定时间 {last.get('at')}）")
        return 0
    bad(f"事实源有 {len(problems)} 处问题：")
    for problem in problems:
        print(f"  - {problem}")
    return 2


def cmd_rollback(args) -> int:
    store = open_store(args)
    count = store.restore(args.backup)
    ok(f"已回滚到 {args.backup}（当前 {count} 行）")
    return 0


def _parse_chat(args, cfg):
    """共用：读文件 → 解析消息。解析失败按输入错误处理（退出码 2）。"""
    text = read_text(args.input)
    try:
        return parser_mod.parse_messages(
            text,
            tz_offset=cfg.timezone,
            assume_year=getattr(args, "year", None),
        )
    except parser_mod.ParseError as exc:
        raise StoreError(f"解析失败：{exc}") from exc


def _run_cfg(args):
    path = getattr(args, "config", None) or GENERIC_CONFIG
    return load_config(path)


def _split_command(value):
    return shlex.split(value) if value else None


def cmd_mcp(args) -> int:
    return mcp_mod.serve()


def _outcome_payload(outcome) -> Dict[str, Any]:
    """把 RunOutcome 变成稳定的 JSON 契约（网关/脚本消费，不解析终端文本）。"""
    stages = []
    for stage in outcome.stages:
        result = stage.result
        stages.append(
            {
                "key": stage.key,
                "label": stage.label,
                "skipped": bool(stage.skipped),
                "note": stage.note,
                "exit_code": None if result is None else result.exit_code,
                "duration_ms": None if result is None else result.duration_ms,
                "timed_out": None if result is None else bool(result.timed_out),
                "stdout_path": None if result is None else result.stdout_path,
                "stderr_path": None if result is None else result.stderr_path,
            }
        )
    return {
        "ticket_id": outcome.ticket_id,
        "status": outcome.status,
        "exit_code": outcome.exit_code,
        "conclusion": outcome.conclusion,
        "message": outcome.message,
        "receipt_path": outcome.receipt_path,
        "backup_sha256": outcome.backup_sha256,
        "backup_size": outcome.backup_size,
        "started_at": outcome.started_at,
        "finished_at": outcome.finished_at,
        "events_written": outcome.events_written,
        "expected_hits": outcome.expected_hits,
        "observed_hits": outcome.observed_hits,
        "executed": outcome.status in ("executed", "verified", "ledgered", "closed"),
        "stages": stages,
    }


def cmd_plan(args) -> int:
    spec = plan_mod.PlanSpec(
        intent=args.intent,
        precheck=_split_command(args.precheck),
        command=[item for item in (args.command or []) if item != "--"],
        rollback=args.rollback,
        scope=args.scope,
        expect_hits=args.expect_hits,
        preview=_split_command(args.preview) if args.preview else [],
        ticket_ref=args.ticket_id or "",
        by=args.by or "",
        timeout=args.timeout,
        cwd=args.cwd,
        log_dir=args.log_dir,
        out=args.out,
    )
    result = plan_mod.build(spec)
    if getattr(args, "json", False):
        payload = {
            "ok": result.exit_code == plan_mod.EXIT_OK,
            "ready": result.ready,
            "exit_code": result.exit_code,
            "message": result.message,
            "path": result.path,
            "intent": args.intent,
            "scope": args.scope,
            "ticket_ref": args.ticket_id or "",
            "expect_hits": args.expect_hits,
            "observed_hits": result.observed_hits,
            "command": [item for item in (args.command or []) if item != "--"],
            "precheck": _split_command(args.precheck),
            "preview": _split_command(args.preview) if args.preview else None,
            "rollback": args.rollback,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return result.exit_code
    if result.observed_hits is not None:
        print(f"  预检命中：{result.observed_hits}" + (f"（期望 {args.expect_hits}）" if args.expect_hits is not None else ""))
    if result.exit_code == plan_mod.EXIT_OK:
        ok(f"方案已生成：{result.path}")
        print("  下一步：把方案发给审批人；批准后用 receipt run 执行。")
        return 0
    bad(f"方案不可提交：{result.message}")
    if result.path and os.path.exists(result.path):
        print(f"  方案（含原因）：{result.path}")
    return result.exit_code


def cmd_search(args) -> int:
    store = open_store(args)
    events = store.read_events()
    hits = search_mod.search(
        events,
        term=args.term or "",
        by=args.by or "",
        ticket=args.ticket or "",
        kind=args.kind or "",
        since=args.since or "",
        until=args.until or "",
        limit=args.limit or 0,
    )
    if args.json:
        print(json.dumps([hit.as_dict() for hit in hits], ensure_ascii=False, indent=2))
    elif not hits:
        print("没有匹配的事件")
    else:
        print(search_mod.render_table(hits))
    print()
    print(f"共 {len(hits)} 条" + ("（已按 --limit 截断）" if args.limit and len(hits) == args.limit else ""))
    return 0


def cmd_adapter(args) -> int:
    spec = db_adapter.DbAdapterSpec(
        dialect=args.dialect,
        table=args.table,
        where=args.where,
        after_where=args.after_where or "",
        out=args.out or "",
        name=args.name or "",
    )
    out = spec.resolved_out()
    if os.path.exists(out) and not args.force:
        bad(f"目录已存在：{out}（确认要覆盖请加 --force）")
        return 2
    try:
        files = db_adapter.write(spec)
    except db_adapter.AdapterError as exc:
        bad(str(exc))
        return 2
    ok(f"已生成数据库适配器（{spec.dialect}）：{out}")
    for path in files:
        try:
            shown = os.path.relpath(path)
        except ValueError:
            shown = path
        print(f"  - {path if shown.startswith('..') else shown}")
    print()
    print("下一步：先跑预检拿命中数，再把下面的命令按实际变更改好：")
    print()
    print(db_adapter.run_template(spec))
    return 0


def cmd_run(args) -> int:
    cfg = _run_cfg(args)
    store = Store(getattr(args, "store", None) or DEFAULT_RUN_STORE)
    command = list(args.command or [])
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise Refused(
            ["缺少要执行的命令：在 -- 之后给出"],
            action="执行变更",
            hint="例：run --intent 规范化数据 --backup … --verify … --rollback … --scope record-only -- ./migrate.py",
        )
    spec = RunSpec(
        intent=args.intent,
        command=command,
        rollback=args.rollback,
        scope=args.scope,
        kind=args.kind or "change",
        ticket_ref=args.ticket_id or "",
        precheck=_split_command(args.precheck),
        expect_hits=args.expect_hits,
        backup_command=_split_command(args.backup),
        backup_to=args.backup_to,
        verify_command=_split_command(args.verify),
        gates=list(args.gate or []),
        approved_by=args.approved_by or "",
        by=args.by or "",
        timeout=args.timeout,
        cwd=args.cwd,
        execute=args.execute,
        receipt_dir=args.receipt_dir,
        log_dir=args.log_dir,
    )
    outcome = run_pipeline.run(spec, cfg, store)

    if getattr(args, "json", False):
        print(json.dumps(_outcome_payload(outcome), ensure_ascii=False, indent=2))
        return outcome.exit_code

    printer = ok if outcome.exit_code == 0 else bad
    printer(f"{outcome.conclusion}：{outcome.message}")
    print(f"  工单：{outcome.ticket_id}")
    print(f"  回执：{outcome.receipt_path}")
    print(f"  事实源：{store.path}（{outcome.events_written} 个事件）")
    if outcome.backup_sha256:
        print(f"  备份指纹：sha256 {outcome.backup_sha256[:16]}…（{outcome.backup_size} 字节）")
    if not args.execute and outcome.exit_code == 0:
        print("  提示：这是干跑。加 --execute 才真正执行。")
    print(
        "  台账：receipt ledger --store "
        f"{shlex.quote(store.path)} --out 台账.md"
    )
    return outcome.exit_code


def cmd_ledger(args) -> int:
    cfg = _run_cfg(args)
    store = Store(getattr(args, "store", None) or DEFAULT_RUN_STORE)
    events = store.read_events()
    rows = ledger_mod.build_rows(cfg, events)
    text = ledger_mod.render_markdown(cfg, rows)
    if args.out:
        write_text(args.out, text)
        totals = ledger_mod.totals(rows)
        ok(f"台账已生成：{args.out}（{totals['count']} 条工单，约 {totals['hours']} 小时）")
    else:
        print(text)
    return 0


def cmd_report(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    events = store.read_events()
    if not events:
        raise Refused(
            ["事实源里还没有任何事件"], action="生成报告", hint="先 ingest 聊天记录或 new 建档"
        )
    names = load_names(args.names)
    model = render_mod.build_model(
        cfg, events, month=args.month or "", names=names, generated_at=now_iso()
    )
    docx_payload = None
    if args.format == "docx":
        if not args.out:
            raise Refused(
                ["docx 是二进制产物，必须用 --out 指定输出文件"],
                action="生成报告",
                hint="例：--format docx --out 月报.docx",
            )
        docx_payload = docx_mod.build_docx(model)
        scan_text = docx_mod.extract_text(docx_payload)
    elif args.format == "json":
        output = render_mod.render_json(model)
        scan_text = output
    elif args.format == "text":
        output = render_mod.render_text(model)
        scan_text = output
    else:
        output = render_mod.render_markdown(model, include_provenance=not args.no_provenance)
        scan_text = output

    # R7：对外交付前跑敏感扫描，看退出码，不看对勾
    findings = scan_mod.scan_text(scan_text, names=names)
    if scan_mod.has_failure(findings):
        for finding in findings:
            print(f"  {finding.describe()}")
        bad("报告未通过敏感扫描，已拒绝输出（退出码 1）")
        return 1

    if docx_payload is not None:
        with open(args.out, "wb") as handle:
            handle.write(docx_payload)
        ok(f"报告已生成：{args.out}（{len(docx_payload)} 字节）")
        print(f"  口径：{model.period}　工单 {model.ticket_count} 条　指标 {len(model.metrics)} 个")
        print("  docx 内文字已通过敏感扫描；数字与 Markdown 视图同源")
    elif args.out:
        write_text(args.out, output)
        ok(f"报告已生成：{args.out}")
        print(f"  口径：{model.period}　工单 {model.ticket_count} 条　指标 {len(model.metrics)} 个")
        print("  每个指标都带引用链；用 trace --seq <序号> 可展开到原始消息")
    else:
        print(output)
    return 0


def cmd_trace(args) -> int:
    store = open_store(args)
    events = store.read_events()
    if args.check:
        problems = prov_mod.smoke_citations(events)
        if not problems:
            ok(f"溯源自检通过：{len(events)} 个事件都能回溯到工单与原始消息")
            return 0
        bad(f"溯源自检未通过：{len(problems)} 处")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    if args.seq is None:
        raise Refused(["需要 --seq <事件序号>，或用 --check 做全量自检"], action="溯源")
    chain = prov_mod.chain_for_seq(events, args.seq)
    if not chain:
        raise Refused([f"事实源里没有序号 {args.seq} 的事件"], action="溯源")
    print(f"事件 #{args.seq} 的完整链路：")
    for citation in chain:
        print(f"  - {citation.describe()}")
    target = chain[0]
    if target.original_at:
        print(f"\n原始消息时间：{target.original_at}")
    return 0


def cmd_convert(args) -> int:
    cfg = load_cfg(args)
    text = read_text(args.input)
    try:
        unified = convert_mod(text, args.source_format, tz_offset=cfg.timezone, assume_year=args.year)
    except parser_mod.ParseError as exc:
        raise AdapterError(f"转换结果无法解析：{exc}") from exc
    write_text(args.output, unified)
    count = len([line for line in unified.splitlines() if line.strip()])
    ok(f"已转换 {count} 条消息 → {args.output}")
    print(f"  下一步：receipt draft --in {args.output}")
    return 0


def cmd_draft(args) -> int:
    cfg = load_cfg(args)
    messages = _parse_chat(args, cfg)
    drafts, skipped = classifier.draft_messages(cfg, messages)

    if args.json:
        payload = {
            "messages": len(messages),
            "drafts": [
                {
                    "at": draft.message.at,
                    "line": draft.message.line,
                    "speaker": draft.message.speaker,
                    "kind": draft.kind,
                    "kind_label": cfg.kind_label(draft.kind),
                    "object_id": draft.object_id,
                    "original_text": draft.original_text,
                    "matched_keyword": draft.matched_keyword,
                    "sla": sla_mod.draft_sla(cfg, messages, draft).__dict__,
                }
                for draft in drafts
            ],
            "skipped": [
                {"at": item.message.at, "line": item.message.line, "speaker": item.message.speaker, "reason": item.reason}
                for item in skipped
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"解析 {len(messages)} 条消息 → 工单草稿 {len(drafts)} 条，跳过 {len(skipped)} 条")
    for draft in drafts:
        metrics = sla_mod.draft_sla(cfg, messages, draft)
        print(f"  - 第 {draft.message.line} 行 {draft.message.at}｜{cfg.kind_label(draft.kind)}｜"
              f"{cfg.object_label}：{draft.object_id or '（未识别）'}")
        print(f"      原话：{draft.original_text.splitlines()[0][:60]}")
        print(f"      首响：{metrics.describe()}")
    for item in skipped:
        print(f"  · 跳过第 {item.message.line} 行（{item.message.speaker}）：{item.reason}")
    if not drafts:
        print("没有可建档的消息：没有原话或不满足建档条件时宁缺勿造")
    return 0


def cmd_ingest(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    messages = _parse_chat(args, cfg)
    drafts, skipped = classifier.draft_messages(cfg, messages)
    events = store.read_events()

    # N16：批量操作逐条处理，成功与失败都列明细，不静默、不半途而废
    created: List[tuple] = []
    duplicated: List[tuple] = []
    failed: List[tuple] = []
    for draft in drafts:
        asked = draft.asked_at
        is_duplicate = any(
            event.get("type") == "opened"
            and (event.get("data") or {}).get("asked_at") == asked
            and (event.get("data") or {}).get("original_text") == draft.original_text
            for event in events
        )
        if is_duplicate:
            duplicated.append((draft, asked))
            continue
        try:
            metrics = sla_mod.draft_sla(cfg, messages, draft)
            ticket_id = schema.new_ticket_id(events, asked)
            event = schema.open_ticket(
                cfg,
                ticket_id,
                draft.kind,
                args.source,
                draft.original_text,
                at=asked,
                by=args.by or "",
                extra={
                    "object_id": draft.object_id,
                    "asked_at": asked,
                    "replied_at": metrics.replied_at,
                },
            )
            result = store.append(event, at=asked)
        except (Refused, StoreError) as exc:
            failed.append((draft, str(exc)))
            continue
        events.append(result.event)
        created.append((ticket_id, draft, metrics))

    print(f"工单批量建档结果：成功 {len(created)} 条，重复 {len(duplicated)} 条，"
          f"失败 {len(failed)} 条，跳过 {len(skipped)} 条消息")
    if created:
        print(f"已建档（事实源：{store.path}）：")
        for ticket_id, draft, metrics in created:
            print(f"  - {ticket_id}｜{cfg.kind_label(draft.kind)}｜第 {draft.message.line} 行"
                  f"｜{cfg.object_label}：{draft.object_id or '（未识别）'}")
            print(f"      {metrics.describe()}")
    for draft, asked in duplicated:
        print(f"  · 重复（第 {draft.message.line} 行 {asked}）：已存在同时间同原话的工单，跳过")
    for draft, reason in failed:
        bad(f"第 {draft.message.line} 行建档失败：{reason}")
    for item in skipped:
        print(f"  · 未建档（第 {item.message.line} 行 {item.message.speaker}）：{item.reason}")
    return 1 if failed else 0


def cmd_sla(args) -> int:
    cfg = load_cfg(args)
    store = open_store(args)
    ticket = require_ticket(store, args.id)
    asked_at = str(ticket.fields.get("asked_at") or "")
    replied_at = str(ticket.fields.get("replied_at") or "")
    closed_at = ""
    for event in ticket.history:
        if event.get("type") == "transitioned" and event.get("to") == "closed":
            closed_at = str(event.get("at") or "")
    if not asked_at:
        raise Refused(
            [f"工单 {ticket.ticket_id} 没有咨询时间（asked_at），无法计算首响"],
            action="计算 SLA",
            hint="用 ingest 从聊天记录建档，或补 --evidence asked_at=…",
        )
    metrics = sla_mod.recompute(cfg, asked_at, replied_at, closed_at)
    print(f"工单：{ticket.ticket_id}　状态：{cfg.state_label(ticket.status)}")
    print(f"咨询：{asked_at}")
    print(f"首响：{replied_at or '（未见我方回复）'}")
    if closed_at:
        print(f"闭环：{closed_at}")
    print(f"结论：{metrics.describe()}")
    print("复核：两个时间戳都取自原始消息，可直接回原文核对（N13/ST-013）")
    return 0


def cmd_redact(args) -> int:
    cfg = load_cfg(args)
    source = os.path.abspath(args.input)
    target = os.path.abspath(args.output)
    if source == target:
        raise Refused(["输出不能覆盖输入：脱敏必须保留原件以便回溯"], action="脱敏")
    names = load_names(args.names)
    raw = read_text(source)
    result = redact_mod.redact_text(
        raw,
        names=names,
        strategies=cfg.redaction_strategies or None,
        name_label_template=cfg.name_label_template,
    )
    write_text(target, result.text)
    counts = "、".join(f"{key} {value} 处" for key, value in result.summary().items()) or "无命中"
    ok(f"脱敏完成：{counts}")
    print(f"  输出：{target}")

    # 正向脱敏后必须反向核查：用源敏感集合回扫产物，命中必须为 0
    sensitive = redact_mod.collect_sensitive(raw, names)
    hits = verify_mod.rescan(result.text, sensitive)
    if hits:
        bad(verify_mod.report(hits))
        return 1
    ok(f"反向核查：命中 0（源敏感值 {sensitive.count()} 个，表格与正文分别扫描）")
    return 0


def cmd_verify(args) -> int:
    raw = read_text(args.raw)
    product = read_text(args.product)
    names = load_names(args.names)
    sensitive, hits = verify_mod.verify_pair(raw, product, names)
    print(
        f"源敏感集合：{sensitive.count()} 个（"
        + "、".join(f"{key} {value}" for key, value in sensitive.summary().items())
        + "）"
    )
    if hits:
        bad(verify_mod.report(hits))
        return 1
    ok("反向核查通过：命中 0")
    return 0


def cmd_scan(args) -> int:
    names = load_names(args.names)
    if args.selftest:
        ok_flag, failures = scan_mod.run_selftest()
        total = len(scan_mod.SELFTEST_CASES)
        if ok_flag:
            ok(f"自测通过：{total} 条（含误报反例）")
            return 0
        bad(f"自测失败：{len(failures)}/{total} 条不符")
        for item in failures:
            print(f"  - {item}")
        return 1

    target = args.path or "."
    if not os.path.exists(target):
        raise StoreError(f"扫描路径不存在：{target}")
    findings = scan_mod.scan_path(target, names=names)
    tally = scan_mod.counts(findings)
    print(f"扫描：{target}　FAIL {tally.get(scan_mod.FAIL, 0)} 处　WARN {tally.get(scan_mod.WARN, 0)} 处")
    if not findings:
        ok("未发现敏感内容")
        return 0
    for finding in findings:
        print(f"  {finding.describe()}")
    if scan_mod.has_failure(findings):
        bad("存在 FAIL：交付前必须处理（退出码 1）")
        return 1
    ok("只有 WARN：不阻断交付，但建议处理")
    return 0


def cmd_demo(args) -> int:
    """全合成数据跑一遍完整链路，并把四条拒绝路径逐条演示出来。"""
    cfg = load_config(cfg_path(args))
    demo_dir = os.path.abspath(getattr(args, "dir", None) or os.path.join(os.getcwd(), "examples", "demo"))
    os.makedirs(os.path.join(demo_dir, "backups"), exist_ok=True)
    store = Store(os.path.join(demo_dir, "tickets.jsonl"))
    # 演示沙箱自带重置：只清理本 demo 自己产生的事实源与其写前备份
    for name in sorted(os.listdir(demo_dir)):
        if name == "tickets.jsonl" or name.startswith("tickets.jsonl."):
            os.remove(os.path.join(demo_dir, name))

    base = at_value(args) or "2026-12-09T10:00:00+08:00"
    require_iso(base)

    def stamp(minutes: int) -> str:
        from datetime import datetime, timedelta

        moment = datetime.fromisoformat(base) + timedelta(minutes=minutes)
        return moment.isoformat(timespec="seconds")

    refusals: List[str] = []

    def expect_refusal(title: str, action) -> None:
        line("·")
        print(f"[拒绝演示] {title}")
        try:
            action()
        except Refused as exc:
            refusals.append(title)
            bad(str(exc))
            return
        raise AssertionError(f"本应被拒绝，却通过了：{title}")

    line()
    print("receipt M0 演示（全合成数据，不含任何真实个人信息）")
    print(f"配置：{cfg.path}")
    print(f"沙箱：{demo_dir}")
    line()

    ticket_id = "T-20261209-001"
    opened = schema.open_ticket(
        cfg,
        ticket_id,
        "data-change",
        "wechat",
        "您好，记录 A 的附件上传后条目顺序错了，麻烦调整一下（记录号 REC-0001）",
        at=stamp(0),
        by="ops01",
    )
    result = store.append(opened, at=stamp(0))
    ok(f"[1/10] 建档 {ticket_id}：{cfg.state_label('intake')}（第 {result.line_no} 行）")

    def reload() -> schema.Ticket:
        return require_ticket(store, ticket_id)

    expect_refusal(
        "缺证据不得流转（进入已预检，但没给只读范围与期望命中数）",
        lambda: schema.advance(cfg, reload(), "precheck", at=stamp(1)),
    )

    event = schema.advance(
        cfg,
        reload(),
        "precheck",
        evidence={"read_scope": "select id,url,seq from record where ticket='REC-0001'", "expected_hits": 2},
        at=stamp(2),
        by="ops01",
    )
    store.append(event, at=stamp(2))
    ok("[2/10] 预检：已预检（只读范围 + 期望命中数 2）")

    backup_file = os.path.join(demo_dir, "backups", "before-change.json")
    with open(backup_file, "w", encoding="utf-8") as handle:
        json.dump({"synthetic": True, "record": [{"id": 1, "seq": 1}, {"id": 2, "seq": 2}]}, handle, ensure_ascii=False)
    event = schema.advance(
        cfg, reload(), "backup", evidence={"backup_path": backup_file}, at=stamp(3), by="ops01"
    )
    result = store.append(event, at=stamp(3))
    ok("[3/10] 备份：已备份（备份文件 " + os.path.basename(backup_file) + "）")
    if result.backup_path:
        print(f"  事实源写前快照：{os.path.basename(result.backup_path)}")

    expect_refusal(
        "影响范围未声明不得进入待执行（scope=null）",
        lambda: schema.advance(
            cfg,
            reload(),
            "ready",
            evidence={"change_plan": "交换两条记录的 seq", "rollback_plan": "改回原 seq"},
            at=stamp(4),
        ),
    )

    event = schema.advance(
        cfg,
        reload(),
        "ready",
        evidence={
            "change_plan": "交换两条记录的 seq",
            "rollback_plan": "改回原 seq 并用备份覆盖",
            "scope": "record-only",
            "gates": ["data-write"],
        },
        at=stamp(5),
        by="ops01",
    )
    store.append(event, at=stamp(5))
    ok("[4/10] 待执行：已声明影响范围「只改主记录」+ 批准点「生产数据写入」")

    expect_refusal(
        "批准点未过不得执行（系统不自行推进）",
        lambda: schema.advance(cfg, reload(), "executed", at=stamp(6)),
    )

    event = schema.advance(cfg, reload(), "blocked", at=stamp(7), by="ops01")
    store.append(event, at=stamp(7))
    ok("[5/10] 待批准：已停住，等待人工批准")

    approval = gate_mod.approval_event(cfg, reload(), "data-write", "服务负责人 王工", stamp(8))
    store.append(approval, at=stamp(8))
    ok("[6/10] 批准：生产数据写入已批准（王工）")

    event = schema.advance(cfg, reload(), "ready", at=stamp(9), by="ops01")
    store.append(event, at=stamp(9))
    ok("[7/10] 回到待执行，批准点已齐")

    os.remove(backup_file)
    expect_refusal(
        "备份文件不存在不得执行",
        lambda: schema.advance(
            cfg, reload(), "executed", evidence={"executor": "ops01", "executed_at": stamp(10)}, at=stamp(10)
        ),
    )
    with open(backup_file, "w", encoding="utf-8") as handle:
        json.dump({"synthetic": True, "record": [{"id": 1, "seq": 1}, {"id": 2, "seq": 2}]}, handle, ensure_ascii=False)

    event = schema.advance(
        cfg,
        reload(),
        "executed",
        evidence={"executor": "ops01", "executed_at": stamp(11)},
        at=stamp(11),
        by="ops01",
    )
    store.append(event, at=stamp(11))
    ok("[8/10] 已执行：执行人、执行时间齐全")

    event = schema.advance(
        cfg,
        reload(),
        "verified",
        evidence={"verify_result": "回读 2 行，seq 已交换，与原始顺序一致"},
        at=stamp(12),
        by="ops01",
    )
    store.append(event, at=stamp(12))
    ok("[9/10] 已验证：回读比对结论已记录")

    event = schema.advance(
        cfg, reload(), "ledgered", evidence={"ledger_ref": "月报/2026-12/变更台账#L12"}, at=stamp(13), by="ops01"
    )
    store.append(event, at=stamp(13))
    ok("[10/10] 已入账：台账引用非空")

    event = schema.advance(cfg, reload(), "closed", evidence={"result": "resolved"}, at=stamp(14), by="ops01")
    store.append(event, at=stamp(14))
    ok(f"闭环：已闭环（{cfg.result_label('resolved')}）")

    line()
    info = schema.describe(cfg, reload())
    print(f"最终状态：{info['status_label']}　工单：{info['ticket']}")
    problems = store.integrity()
    print(f"事实源校验：{'健康' if not problems else problems}")
    # 收尾清理：demo 沙箱里不留锁文件（它只是写锁的旁路文件）
    for name in sorted(os.listdir(demo_dir)):
        if name.startswith("tickets.jsonl.") and name.endswith(".lock"):
            os.remove(os.path.join(demo_dir, name))
    print(f"拒绝路径演示：{len(refusals)} 条全部按预期被拒绝")
    for title in refusals:
        print(f"  - {title}")
    print("\n提示：这些拒绝不是异常，是设计目标——缺证据就进不了下一步。")
    return 0


# ── 参数 ────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="receipt",
        description="危险命令照跑，但要留下回执：预检 → 备份 → 执行 → 回读，缺证据即拒绝。",
        epilog="退出码：0 成功 / 1 业务拒绝 / 2 配置或事实源错误",
    )
    parser.add_argument("--version", action="version", version=f"receipt {__version__}")
    # 顶层一份、子命令一份：子命令用 SUPPRESS，避免把前置的 --config 重置成 None
    parser.add_argument("--config", help="配置文件路径（默认 config/default.zh-CN.json）")
    parser.add_argument("--store", help="事实源 JSONL 路径（默认 data/tickets.jsonl）")
    parser.add_argument("--at", help="指定时间戳（ISO 8601 带时区），主要用于演示与测试")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="配置文件路径")
    common.add_argument("--store", default=argparse.SUPPRESS, help="事实源 JSONL 路径")
    common.add_argument("--at", default=argparse.SUPPRESS, help="指定时间戳")

    subparsers = parser.add_subparsers(dest="command", required=True)

    sub = subparsers.add_parser("demo", parents=[common], help="全合成数据跑通全链并演示拒绝路径")
    sub.set_defaults(dir=None)
    sub.add_argument("--dir", help="演示沙箱目录（默认 examples/demo）")
    sub.set_defaults(func=cmd_demo)

    sub = subparsers.add_parser("config", parents=[common], help="打印当前配置口径")
    sub.set_defaults(func=cmd_config)

    sub = subparsers.add_parser("new", parents=[common], help="建档（没有原话会被拒绝）")
    sub.add_argument("--kind", required=True, help="工单类型 id")
    sub.add_argument("--source", required=True, help="来源渠道 id")
    sub.add_argument("--text", required=True, help="原始记录原话")
    sub.add_argument("--id", help="工单号（默认按日期自动生成）")
    sub.add_argument("--by", help="登记人")
    sub.add_argument("--evidence", action="append", default=[], help="附加字段 键=值")
    sub.set_defaults(func=cmd_new)

    sub = subparsers.add_parser("advance", parents=[common], help="推进状态（缺证据会被拒绝）")
    sub.add_argument("--id", required=True, help="工单号")
    sub.add_argument("--to", required=True, help="目标状态 id")
    sub.add_argument("--by", help="操作人")
    sub.add_argument("--evidence", action="append", default=[], help="证据 键=值，可多次")
    sub.set_defaults(func=cmd_advance)

    sub = subparsers.add_parser("approve", parents=[common], help="登记一次人工批准")
    sub.add_argument("--id", required=True, help="工单号")
    sub.add_argument("--gate", required=True, help="批准点 id")
    sub.add_argument("--by", required=True, help="批准人")
    sub.add_argument("--note", help="批准备注")
    sub.set_defaults(func=cmd_approve)

    sub = subparsers.add_parser("redact", parents=[common], help="正向脱敏（自带反向核查）")
    sub.add_argument("--in", dest="input", required=True, help="源文件（聊天记录等）")
    sub.add_argument("--out", dest="output", required=True, help="脱敏产物路径")
    sub.add_argument("--names", help="姓名名单文件（一行一个），只做精确替换")
    sub.set_defaults(func=cmd_redact)

    sub = subparsers.add_parser("verify", parents=[common], help="反向核查：用源敏感集合回扫产物")
    sub.add_argument("--raw", required=True, help="源文件")
    sub.add_argument("--product", required=True, help="待核查的交付产物")
    sub.add_argument("--names", help="姓名名单文件")
    sub.set_defaults(func=cmd_verify)

    sub = subparsers.add_parser("scan", parents=[common], help="交付前敏感门禁（看退出码）")
    sub.add_argument("--path", help="扫描文件或目录（默认当前目录）")
    sub.add_argument("--names", help="姓名名单文件")
    sub.add_argument("--selftest", action="store_true", help="跑内置自测：正例与误报反例")
    sub.set_defaults(func=cmd_scan)

    sub = subparsers.add_parser("convert", parents=[common], help="把平台导出文件转换成统一聊天文本")
    sub.add_argument("--in", dest="input", required=True, help="导出文件（csv 或 jsonl）")
    sub.add_argument("--from", dest="source_format", required=True, choices=("csv", "jsonl"),
                     help="导出格式")
    sub.add_argument("--out", required=True, dest="output", help="统一聊天文本输出路径")
    sub.add_argument("--year", type=int, help="月-日格式缺年份时指定年份")
    sub.set_defaults(func=cmd_convert)

    sub = subparsers.add_parser("draft", parents=[common], help="解析聊天记录，产出工单草稿（不落盘）")
    sub.add_argument("--in", dest="input", required=True, help="聊天记录文件")
    sub.add_argument("--year", type=int, help="月-日格式缺年份时指定年份")
    sub.add_argument("--json", action="store_true", help="输出 JSON（便于管道）")
    sub.set_defaults(func=cmd_draft)

    sub = subparsers.add_parser("ingest", parents=[common], help="解析聊天记录并建档到事实源")
    sub.add_argument("--in", dest="input", required=True, help="聊天记录文件")
    sub.add_argument("--source", required=True, help="来源渠道 id（如 wechat）")
    sub.add_argument("--year", type=int, help="月-日格式缺年份时指定年份")
    sub.add_argument("--by", help="登记人")
    sub.set_defaults(func=cmd_ingest)

    sub = subparsers.add_parser("sla", parents=[common], help="按原始时间戳重算首响与闭环（可复核）")
    sub.add_argument("--id", required=True, help="工单号")
    sub.set_defaults(func=cmd_sla)

    sub = subparsers.add_parser(
        "mcp", parents=[common], help="启动本地 MCP stdio 服务器（仅暴露只读与干跑工具，物理禁止 --execute）"
    )
    sub.set_defaults(func=cmd_mcp)

    sub = subparsers.add_parser(
        "plan", parents=[common], help="生成变更方案：只读预检 + 影响预览（给审批人看，不写事实源）"
    )
    sub.add_argument("--intent", required=True, help="这次变更要做什么")
    sub.add_argument("--precheck", required=True, help="只读预检命令（必须输出 hits=N）")
    sub.add_argument("--expect-hits", dest="expect_hits", type=int, help="期望命中数；声明后会校验")
    sub.add_argument("--preview", help="只读预览命令（例如适配器生成的 preview.sh）")
    sub.add_argument("--rollback", required=True, help="回滚方案")
    sub.add_argument("--scope", required=True, help="影响范围档位 id")
    sub.add_argument("--ticket-id", dest="ticket_id", help="外部工单号（写进方案）")
    sub.add_argument("--by", help="发起人")
    sub.add_argument("--out", required=True, help="方案输出路径（Markdown）")
    sub.add_argument("--timeout", type=int, default=300, help="每个命令的超时秒数")
    sub.add_argument("--cwd", help="命令的工作目录")
    sub.add_argument("--log-dir", dest="log_dir", default="receipts/logs", help="只读命令日志目录")
    sub.add_argument("--json", action="store_true", help="stdout 输出严格 JSON（给网关/脚本用）")
    sub.add_argument("command", nargs=argparse.REMAINDER, help="在 -- 之后的真正执行命令（只写进方案，不执行）")
    sub.set_defaults(func=cmd_plan)

    sub = subparsers.add_parser("search", parents=[common], help="检索事实源（关键词/执行人/工单/类型/时间）")
    sub.add_argument("--term", "-t", help="关键词（对事件内容做子串匹配）")
    sub.add_argument("--by", help="按执行人过滤")
    sub.add_argument("--ticket", help="按工单号过滤")
    sub.add_argument("--kind", help="按事件类型过滤（opened/transitioned/note/approved）")
    sub.add_argument("--since", help="起始时间（ISO 8601，如 2026-12-01T00:00:00+08:00）")
    sub.add_argument("--until", help="结束时间（ISO 8601）")
    sub.add_argument("--limit", type=int, default=0, help="只显示最近 N 条（0=全部）")
    sub.add_argument("--json", action="store_true", help="输出 JSON")
    sub.set_defaults(func=cmd_search)

    sub = subparsers.add_parser(
        "adapter", parents=[common], help="生成数据库适配脚本（postgres/mysql/sqlite 的预检/备份/回读/回滚）"
    )
    sub.add_argument("dialect", choices=list(db_adapter.DIALECTS), help="数据库方言")
    sub.add_argument("--table", required=True, help="表名（可带 schema，如 public.users）")
    sub.add_argument("--where", required=True, help="变更前命中条件（SQL WHERE 子句，不带分号）")
    sub.add_argument("--after-where", dest="after_where", help="变更后回读条件（默认沿用 --where）")
    sub.add_argument("--out", help="输出目录（默认 .receipt-adapters/<name>）")
    sub.add_argument("--name", help="适配器名称（默认 方言-表名）")
    sub.add_argument("--force", action="store_true", help="输出目录已存在时允许覆盖")
    sub.set_defaults(func=cmd_adapter)

    sub = subparsers.add_parser("run", parents=[common], help="危险操作回执：预检→备份→执行→回读（默认干跑）")
    sub.add_argument("--intent", required=True, help="这次变更要做什么（写进回执与台账）")
    sub.add_argument("--ticket-id", dest="ticket_id", help="外部工单号（如 JIRA-123），写进回执与台账")
    sub.add_argument("--precheck", help="只读预检命令（字符串，空格切分，不经 shell）")
    sub.add_argument(
        "--expect-hits",
        dest="expect_hits",
        type=int,
        help="预检期望命中数；声明后预检必须输出一行 hits=N，且实际值与它相等（否则拒绝执行）",
    )
    sub.add_argument("--backup", help="备份命令")
    sub.add_argument("--backup-to", dest="backup_to", help="备份产物路径（必须存在且非空）")
    sub.add_argument("--verify", help="回读命令（exit 0 才算完成）")
    sub.add_argument("--rollback", required=True, help="回滚方案（写进回执与台账）")
    sub.add_argument("--scope", required=True, help="影响范围档位 id")
    sub.add_argument("--kind", default="change", help="变更类型 id")
    sub.add_argument("--gate", action="append", default=[], help="批准点 id，可重复")
    sub.add_argument("--approved-by", dest="approved_by", help="批准人（有批准点时必须给）")
    sub.add_argument("--by", help="执行人")
    sub.add_argument("--timeout", type=int, default=600, help="每个命令的超时秒数")
    sub.add_argument("--cwd", help="命令的工作目录")
    sub.add_argument("--execute", action="store_true", help="真正执行；不加只做预检+备份（干跑）")
    sub.add_argument("--receipt-dir", dest="receipt_dir", default="receipts", help="回执输出目录")
    sub.add_argument("--log-dir", dest="log_dir", default=os.path.join("receipts", "logs"), help="命令输出日志目录")
    sub.add_argument("--json", action="store_true", help="stdout 输出严格 JSON（给网关/脚本用，退出码契约不变）")
    sub.add_argument("command", nargs=argparse.REMAINDER, help="在 -- 之后的命令")
    sub.set_defaults(func=cmd_run)

    sub = subparsers.add_parser("ledger", parents=[common], help="从事实源渲染台账视图")
    sub.add_argument("--out", help="写入文件（不给则打印）")
    sub.set_defaults(func=cmd_ledger)

    sub = subparsers.add_parser("report", parents=[common], help="从事实源生成报告（数字带出处，交付前自动扫描）")
    sub.add_argument("--month", help="只统计某月建档的工单，如 2026-12")
    sub.add_argument("--out", help="输出文件路径（不给则打印到终端）")
    sub.add_argument("--format", choices=("md", "text", "json", "docx"), default="md", help="视图格式")
    sub.add_argument("--names", help="姓名名单文件（用于摘录脱敏）")
    sub.add_argument("--no-provenance", action="store_true", help="不输出「数字出处」附录")
    sub.set_defaults(func=cmd_report)

    sub = subparsers.add_parser("trace", parents=[common], help="溯源：把事件展开到原始消息")
    sub.add_argument("--seq", type=int, help="事件序号")
    sub.add_argument("--check", action="store_true", help="全量自检：每个事件都能回溯")
    sub.set_defaults(func=cmd_trace)

    sub = subparsers.add_parser("show", parents=[common], help="查看工单当前状态与证据")
    sub.add_argument("--id", required=True, help="工单号")
    sub.add_argument("--html", action="store_true", help="输出自包含单文件 HTML 回执视图")
    sub.add_argument("--out", help="配合 --html 使用：写入指定 HTML 文件")
    sub.add_argument("--json", action="store_true", help="输出严格 JSON（与 --html 互斥）")
    sub.set_defaults(func=cmd_show)

    sub = subparsers.add_parser("list", parents=[common], help="列出全部工单")
    sub.set_defaults(func=cmd_list)

    sub = subparsers.add_parser("integrity", parents=[common], help="校验事实源完整性")
    sub.add_argument("--digest", action="store_true", help="额外打印链尾哈希（用于外部留档）")
    sub.add_argument("--anchor", help="把当前链尾哈希追加到一个仓库外文件（外部锚点）")
    sub.add_argument("--check-anchor", dest="check_anchor", help="比对当前链尾与锚点文件最后一条")
    sub.set_defaults(func=cmd_integrity)

    sub = subparsers.add_parser("rollback", parents=[common], help="回滚到某个写前备份")
    sub.add_argument("--backup", required=True, help="备份文件路径（必须以 .bak 结尾）")
    sub.set_defaults(func=cmd_rollback)

    return parser


def _repair_argv() -> None:
    """非 UTF-8 locale 下 sys.argv 里的中文会变成 surrogates，先按 UTF-8 还原。

    Linux + C/POSIX locale（文件系统编码 ASCII）时，Python 用 surrogateescape 解码 argv；
    这些 surrogate 直接 encode('utf-8') 会崩（事实源哈希/写盘都会触发）。
    """
    for index, value in enumerate(sys.argv):
        if not isinstance(value, str):
            continue
        try:
            sys.argv[index] = value.encode("utf-8", "surrogateescape").decode("utf-8")
        except UnicodeError:
            continue


def _ensure_utf8_output() -> None:
    """把 stdout/stderr 切到 UTF-8：C locale、管道重定向时不至于中文一打印就崩。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 非 TextIOWrapper（如测试替换的流）
            pass


def main(argv: Optional[List[str]] = None) -> int:
    _repair_argv()
    _ensure_utf8_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (Refused, ConfigError, StoreError, AdapterError, RunnerError) as exc:
        return failure(exc)


if __name__ == "__main__":
    sys.exit(main())
