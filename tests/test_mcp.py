"""receipt mcp（本地 stdio MCP 服务器）端到端测试。

重点验证：
1. 协议握手、tools/list、4 个工具均可用；
2. 协议层物理禁止 execute：schema 不包含 execute，强行传入返回 -32602；
3. dry_run 走真实子进程：预检+备份+回执完成，但业务数据纹丝不动。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

import support

CLI = os.path.join(support.ROOT, "cli.py")


def rpc(*messages):
    payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
    proc = subprocess.run(
        [sys.executable, CLI, "mcp"],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise AssertionError(f"mcp exited {proc.returncode}: {proc.stderr}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


class McpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.data = os.path.join(self.dir, "data.json")
        with open(self.data, "w", encoding="utf-8") as handle:
            json.dump({"items": [{"id": 1, "name": "bad name"}]}, handle)
        self.store = os.path.join(self.dir, "receipts.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_initialize_and_tools_list_have_no_execute_param(self):
        responses = rpc(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "receipt-kit")
        tools = responses[1]["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(names, ["receipt_plan", "receipt_dry_run", "receipt_search", "receipt_integrity"])
        for tool in tools:
            self.assertNotIn("execute", tool["inputSchema"]["properties"])
            self.assertIs(tool["inputSchema"]["additionalProperties"], False)

    def test_dry_run_never_executes_and_rejects_execute_param(self):
        backup = os.path.join(self.dir, "backup.json")
        py = sys.executable
        base_args = {
            "intent": "MCP 干跑验证",
            "command": f"{py} {os.path.join(support.ROOT, 'examples/run/migrate.py')} {self.data}",
            "precheck": f"{py} {os.path.join(support.ROOT, 'examples/run/precheck.py')} {self.data}",
            "expect_hits": 1,
            "backup": f"{py} {os.path.join(support.ROOT, 'examples/run/backup.py')} {self.data} {backup}",
            "backup_to": backup,
            "verify": f"{py} {os.path.join(support.ROOT, 'examples/run/verify.py')} {self.data}",
            "rollback": "按备份复制回去",
            "scope": "record-only",
            "ticket_id": "JIRA-101",
            "store": self.store,
            "receipt_dir": os.path.join(self.dir, "receipts"),
            "log_dir": os.path.join(self.dir, "logs"),
        }

        # 1) 强行传入 execute=True 必须被协议层拒绝
        refused = rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "receipt_dry_run", "arguments": {**base_args, "execute": True}},
            }
        )[0]
        self.assertEqual(refused["error"]["code"], -32602)
        self.assertIn("execute", refused["error"]["message"])

        # 2) 正常干跑：成功、不改业务数据、随后可 search 与 integrity
        responses = rpc(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "receipt_dry_run", "arguments": base_args}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "receipt_search", "arguments": {"store": self.store, "ticket": "JIRA-101"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "receipt_integrity", "arguments": {"store": self.store}}},
        )
        dry = responses[0]["result"]["structuredContent"]
        self.assertTrue(dry["ok"], dry)
        self.assertIs(dry["executed"], False)
        self.assertEqual(dry["status"], "ready")
        self.assertTrue(os.path.isfile(dry["receipt_path"]))
        with open(self.data, encoding="utf-8") as handle:
            self.assertIn("bad name", handle.read(), "dry_run 绝不能改动业务数据")

        found = responses[1]["result"]["structuredContent"]
        self.assertGreaterEqual(found["count"], 1)

        integ = responses[2]["result"]["structuredContent"]
        self.assertTrue(integ["healthy"])
        self.assertGreater(integ["events"], 0)
        self.assertEqual(len(integ["tail_digest"]), 64)

    def test_plan_generates_markdown(self):
        out = os.path.join(self.dir, "plan.md")
        py = sys.executable
        res = rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "receipt_plan",
                    "arguments": {
                        "intent": "MCP 方案演示",
                        "precheck": f"{py} {os.path.join(support.ROOT, 'examples/run/precheck.py')} {self.data}",
                        "expect_hits": 1,
                        "rollback": "按备份还原",
                        "scope": "record-only",
                        "out": out,
                    },
                },
            }
        )[0]["result"]["structuredContent"]
        self.assertTrue(res["ok"])
        self.assertTrue(res["ready"])
        self.assertEqual(res["observed_hits"], 1)
        self.assertTrue(os.path.isfile(out))

    def test_protocol_errors(self):
        responses = rpc(
            {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
        )
        self.assertEqual(responses[0]["error"]["code"], -32601)
        self.assertEqual(responses[1]["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
