"""本地 MCP stdio 服务器：让 Agent 准备变更与查证，但物理禁止真正执行。

设计原则（Agent prepares, human executes, receipt proves）：
1. **协议层物理禁止 `--execute`**：暴露的 `receipt_dry_run` 硬编码 `execute=False`，
   且 inputSchema 为 `additionalProperties: false`，不包含 `execute` 字段；
   即使调用方强行传入 `execute=true`，也会在参数校验阶段被拒绝。
2. **零第三方依赖**：纯 Python 标准库实现逐行 JSON-RPC 2.0（MCP stdio 传输）。
3. **stdout 纯净**：stdout 只输出 JSON-RPC 消息；诊断信息一律走 stderr。

暴露的工具（4 个）：
- `receipt_plan`      只读预检 + 影响预览 → 生成给审批人看的 Markdown 方案
- `receipt_dry_run`   四道门槛干跑（预检 + 备份，绝不执行主命令）→ 生成回执
- `receipt_search`    检索只追加 JSONL 事实源
- `receipt_integrity` 校验哈希链完整性并返回链尾摘要
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from typing import Any, Dict, List, Optional, TextIO

from receipt_kit import __version__
from receipt_kit.core.config import ConfigError, config_dir, load_config
from receipt_kit.core.errors import Refused, StoreError
from receipt_kit.core.store import Store
from receipt_kit.report import search as search_mod
from receipt_kit.runner import pipeline as run_pipeline
from receipt_kit.runner import plan as plan_mod
from receipt_kit.runner.exec import RunnerError
from receipt_kit.runner.types import RunSpec

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "receipt-kit"

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "receipt_plan",
        "description": (
            "Run read-only precheck and optional preview commands to generate a Markdown change plan "
            "for human approval. Does not modify data or write to the fact source."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "description": "What this change intends to do."},
                "precheck": {"type": "string", "description": "Read-only precheck command (must print hits=N if expect_hits is set)."},
                "expect_hits": {"type": "integer", "description": "Expected hit count from precheck."},
                "preview": {"type": "string", "description": "Optional read-only preview command."},
                "rollback": {"type": "string", "description": "Rollback plan."},
                "scope": {"type": "string", "description": "Scope tier id (e.g. record-only)."},
                "command": {"type": "string", "description": "Prospective execution command (recorded in plan only, NEVER executed)."},
                "out": {"type": "string", "description": "Output Markdown path for the plan."},
                "ticket_id": {"type": "string", "description": "Optional external ticket id (e.g. JIRA-123)."},
                "by": {"type": "string", "description": "Requester / agent name."},
                "cwd": {"type": "string", "description": "Working directory."},
                "timeout": {"type": "integer", "description": "Per-command timeout in seconds (default 300)."},
            },
            "required": ["intent", "precheck", "rollback", "scope", "out"],
            "additionalProperties": False,
        },
    },
    {
        "name": "receipt_dry_run",
        "description": (
            "Run the receipt pipeline in DRY-RUN mode only (precheck + backup + receipt). "
            "Execution is physically disabled at the protocol layer (execute is always False): "
            "the main command is NEVER run. A human must run `receipt run --execute`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "description": "Change intent."},
                "command": {"type": "string", "description": "Main command (recorded only; NEVER executed)."},
                "precheck": {"type": "string", "description": "Read-only precheck command."},
                "expect_hits": {"type": "integer", "description": "Expected hit count."},
                "backup": {"type": "string", "description": "Backup command."},
                "backup_to": {"type": "string", "description": "Backup output file path."},
                "verify": {"type": "string", "description": "Verification command (recorded only in dry-run)."},
                "rollback": {"type": "string", "description": "Rollback plan."},
                "scope": {"type": "string", "description": "Scope tier id."},
                "ticket_id": {"type": "string", "description": "Optional external ticket id."},
                "by": {"type": "string", "description": "Operator / agent name."},
                "store": {"type": "string", "description": "Fact source JSONL path."},
                "receipt_dir": {"type": "string", "description": "Receipt output directory."},
                "log_dir": {"type": "string", "description": "Log directory."},
                "cwd": {"type": "string", "description": "Working directory."},
                "timeout": {"type": "integer", "description": "Timeout in seconds."},
            },
            "required": ["intent", "command", "backup", "backup_to", "verify", "rollback", "scope"],
            "additionalProperties": False,
        },
    },
    {
        "name": "receipt_search",
        "description": "Search the append-only JSONL fact source by keyword, executor, ticket, kind, or time window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "store": {"type": "string", "description": "Fact source JSONL path."},
                "term": {"type": "string", "description": "Substring keyword."},
                "by": {"type": "string", "description": "Filter by executor."},
                "ticket": {"type": "string", "description": "Filter by internal or external ticket id."},
                "kind": {"type": "string", "description": "Event kind (opened/transitioned/note/approved)."},
                "since": {"type": "string", "description": "Start ISO 8601 timestamp."},
                "until": {"type": "string", "description": "End ISO 8601 timestamp."},
                "limit": {"type": "integer", "description": "Keep latest N hits (0 = all)."},
            },
            "required": ["store"],
            "additionalProperties": False,
        },
    },
    {
        "name": "receipt_integrity",
        "description": "Verify the hash chain and structural integrity of the append-only JSONL fact source.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "store": {"type": "string", "description": "Fact source JSONL path."},
            },
            "required": ["store"],
            "additionalProperties": False,
        },
    },
]

_TOOL_MAP: Dict[str, Dict[str, Any]] = {tool["name"]: tool for tool in TOOLS}


def _split(value: Optional[str]) -> Optional[List[str]]:
    return shlex.split(value) if value else None


def _call_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    spec = plan_mod.PlanSpec(
        intent=str(args["intent"]),
        precheck=_split(args["precheck"]) or [],
        command=_split(args.get("command")) or [],
        rollback=str(args["rollback"]),
        scope=str(args["scope"]),
        expect_hits=args.get("expect_hits"),
        preview=_split(args.get("preview")) or [],
        ticket_ref=str(args.get("ticket_id") or ""),
        by=str(args.get("by") or "agent"),
        timeout=int(args.get("timeout") or 300),
        cwd=args.get("cwd"),
        out=str(args["out"]),
    )
    result = plan_mod.build(spec)
    return {
        "ok": result.exit_code == plan_mod.EXIT_OK,
        "exit_code": result.exit_code,
        "ready": result.ready,
        "observed_hits": result.observed_hits,
        "path": result.path,
        "message": result.message or ("方案已生成，可提交人工审批" if result.ready else "方案不可提交"),
    }


def _call_dry_run(args: Dict[str, Any]) -> Dict[str, Any]:
    if "execute" in args:
        raise ValueError("MCP 协议层物理禁止 execute 参数：Agent 只能干跑，执行必须由人工运行 receipt run --execute")
    cfg = load_config(os.path.join(config_dir(), "generic.zh-CN.json"))
    store_path = str(args.get("store") or os.path.join(os.getcwd(), "data", "receipts.jsonl"))
    store = Store(store_path)
    spec = RunSpec(
        intent=str(args["intent"]),
        command=_split(args["command"]) or [],
        rollback=str(args["rollback"]),
        scope=str(args["scope"]),
        ticket_ref=str(args.get("ticket_id") or ""),
        precheck=_split(args.get("precheck")),
        expect_hits=args.get("expect_hits"),
        backup_command=_split(args.get("backup")),
        backup_to=args.get("backup_to"),
        verify_command=_split(args.get("verify")),
        by=str(args.get("by") or "agent"),
        timeout=int(args.get("timeout") or 600),
        cwd=args.get("cwd"),
        execute=False,  # 硬编码：MCP 永远不真正执行主命令
        receipt_dir=str(args.get("receipt_dir") or "receipts"),
        log_dir=str(args.get("log_dir") or "receipts/logs"),
    )
    outcome = run_pipeline.run(spec, cfg, store)
    return {
        "ok": outcome.exit_code == 0,
        "exit_code": outcome.exit_code,
        "executed": False,
        "ticket_id": outcome.ticket_id,
        "status": outcome.status,
        "conclusion": outcome.conclusion,
        "message": outcome.message,
        "receipt_path": outcome.receipt_path,
        "backup_sha256": outcome.backup_sha256,
        "expected_hits": outcome.expected_hits,
        "observed_hits": outcome.observed_hits,
        "next_step": "干跑完成；请由人工核对回执后，在终端加 --execute 执行。",
    }


def _call_search(args: Dict[str, Any]) -> Dict[str, Any]:
    store = Store(str(args["store"]))
    events = store.read_events()
    hits = search_mod.search(
        events,
        term=str(args.get("term") or ""),
        by=str(args.get("by") or ""),
        ticket=str(args.get("ticket") or ""),
        kind=str(args.get("kind") or ""),
        since=str(args.get("since") or ""),
        until=str(args.get("until") or ""),
        limit=int(args.get("limit") or 0),
    )
    return {
        "count": len(hits),
        "hits": [hit.as_dict() for hit in hits],
    }


def _call_integrity(args: Dict[str, Any]) -> Dict[str, Any]:
    store = Store(str(args["store"]))
    problems = store.integrity()
    events = store.read_events() if not problems else []
    tail = str(events[-1].get("h") or "") if events else ""
    return {
        "healthy": not problems,
        "events": len(events),
        "tail_digest": tail,
        "problems": problems,
    }


_HANDLERS = {
    "receipt_plan": _call_plan,
    "receipt_dry_run": _call_dry_run,
    "receipt_search": _call_search,
    "receipt_integrity": _call_integrity,
}


def handle_message(message: Any) -> Optional[Dict[str, Any]]:
    """处理单条 JSON-RPC 消息；通知返回 None，请求返回响应对象。"""
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    req_id = message.get("id")
    method = message.get("method")
    params = message.get("params") or {}
    if not isinstance(method, str):
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32600, "message": "Invalid Request"}}

    is_notification = req_id is None
    if method == "initialize":
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return None if is_notification else {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return None if is_notification else {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        if is_notification:
            return None
        name = params.get("name")
        if name not in _TOOL_MAP:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"未知工具：{name}（可用：{', '.join(_TOOL_MAP)}）"},
            }
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_args, dict):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "arguments 必须是对象"}}
        schema = _TOOL_MAP[name]["inputSchema"]
        allowed = set(schema["properties"].keys())
        extra = sorted(set(tool_args.keys()) - allowed)
        if extra:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32602,
                    "message": f"不允许的参数：{', '.join(extra)}（注：MCP 协议层物理禁止 execute）",
                },
            }
        missing = [key for key in schema.get("required", []) if key not in tool_args or tool_args[key] in (None, "")]
        if missing:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"缺少必填参数：{', '.join(missing)}"},
            }
        try:
            payload = _HANDLERS[name](tool_args)
        except (ValueError, Refused, ConfigError, StoreError, RunnerError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                    "structuredContent": {"ok": False, "error": str(exc)},
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                "structuredContent": payload,
                "isError": False,
            },
        }
    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    """运行逐行 JSON-RPC stdio 循环。"""
    reader = stdin or sys.stdin
    writer = stdout or sys.stdout
    for raw in reader:
        text = raw.strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
        else:
            try:
                response = handle_message(message)
            except Exception as exc:  # pragma: no cover - 兜底不让 stdio 静默断开
                response = {
                    "jsonrpc": "2.0",
                    "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32603, "message": f"Internal error: {exc}"},
                }
        if response is not None:
            writer.write(json.dumps(response, ensure_ascii=False) + "\n")
            writer.flush()
    return 0
