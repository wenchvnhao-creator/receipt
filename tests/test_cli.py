"""CLI 端到端测试：退出码是约定，不是装饰。

0 成功 / 1 业务拒绝 / 2 配置或事实源错误。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "cli.py")
CONFIG = os.path.join(ROOT, "config", "default.zh-CN.json")

import support  # noqa: E402  （确保 src/ 在 sys.path 上）
from receipt_kit import __version__  # noqa: E402


def run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, CLI] + list(args),
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.tmp.name, "tickets.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_exits_zero_and_shows_four_refusals(self):
        demo_dir = os.path.join(self.tmp.name, "demo")
        result = run("demo", "--dir", demo_dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("拒绝路径演示：4 条全部按预期被拒绝", result.stdout)
        self.assertIn("事实源校验：健康", result.stdout)
        self.assertTrue(os.path.exists(os.path.join(demo_dir, "tickets.jsonl")))

    def test_new_then_advance_without_evidence_is_refused(self):
        created = run("new", "--store", self.store, "--config", CONFIG,
                      "--at", "2026-12-09T10:00:00+08:00",
                      "--kind", "data-change", "--source", "wechat",
                      "--text", "记录 A 的条目顺序错了（合成样本）")
        self.assertEqual(created.returncode, 0, created.stderr)

        refused = run("advance", "--store", self.store, "--config", CONFIG,
                      "--id", "T-20261209-001", "--to", "precheck")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("缺少证据", refused.stderr)
        self.assertIn("read_scope", refused.stderr)

    def test_new_without_text_is_refused(self):
        result = run("new", "--store", self.store, "--config", CONFIG,
                     "--kind", "data-change", "--source", "wechat", "--text", "   ")
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有原话不建档", result.stderr)

    def test_duplicate_ticket_id_is_refused(self):
        base = ["new", "--store", self.store, "--config", CONFIG, "--kind", "inquiry",
                "--source", "phone", "--text", "合成样本", "--id", "T-X"]
        self.assertEqual(run(*base).returncode, 0)
        again = run(*base)
        self.assertEqual(again.returncode, 1)
        self.assertIn("已存在", again.stderr)

    def test_unknown_kind_is_refused(self):
        result = run("new", "--store", self.store, "--config", CONFIG,
                     "--kind", "magic", "--source", "wechat", "--text", "合成样本")
        self.assertEqual(result.returncode, 1)
        self.assertIn("未知工单类型", result.stderr)

    def test_integrity_digest_prints_tail_hash(self):
        run("new", "--store", self.store, "--config", CONFIG,
            "--at", "2026-12-09T10:00:00+08:00",
            "--kind", "inquiry", "--source", "phone", "--text", "合成样本")
        result = run("integrity", "--store", self.store, "--config", CONFIG, "--digest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("链尾哈希：", result.stdout)
        self.assertIn("共 1 个事件", result.stdout)

    def test_integrity_external_anchor_detects_rewrite(self):
        anchor = os.path.join(self.tmp.name, "anchor.jsonl")
        run("new", "--store", self.store, "--config", CONFIG,
            "--at", "2026-12-09T10:00:00+08:00",
            "--kind", "inquiry", "--source", "phone", "--text", "合成样本")
        first = run("integrity", "--store", self.store, "--config", CONFIG, "--anchor", anchor)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertTrue(os.path.exists(anchor))
        with open(anchor, encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), 1)

        same = run("integrity", "--store", self.store, "--config", CONFIG, "--check-anchor", anchor)
        self.assertEqual(same.returncode, 0, same.stderr)

        run("new", "--store", self.store, "--config", CONFIG,
            "--at", "2026-12-09T11:00:00+08:00",
            "--kind", "inquiry", "--source", "phone", "--text", "又来一条")
        changed = run("integrity", "--store", self.store, "--config", CONFIG, "--check-anchor", anchor)
        self.assertEqual(changed.returncode, 1)
        self.assertIn("锚点不一致", changed.stderr)

    def test_integrity_on_empty_store(self):
        result = run("integrity", "--store", self.store)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_show_reports_labels_not_raw_codes(self):
        run("new", "--store", self.store, "--config", CONFIG,
            "--at", "2026-12-09T10:00:00+08:00",
            "--kind", "data-change", "--source", "wechat", "--text", "合成样本")
        result = run("show", "--store", self.store, "--config", CONFIG, "--id", "T-20261209-001")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已登记", result.stdout)
        self.assertNotIn("状态：intake", result.stdout)

    def test_global_flags_before_subcommand(self):
        """--config/--store 放在子命令前后都应生效（README 用的是前置写法）。"""
        result = run("--config", os.path.join(ROOT, "config", "sample.cleaning.json"), "config")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("深度保洁", result.stdout)

        before = run("--store", self.store, "list")
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn("还没有工单", before.stdout)

    def test_redact_verify_scan_pipeline(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        safe = os.path.join(self.tmp.name, "safe.md")
        names = os.path.join(self.tmp.name, "names.txt")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write(
                "2026-12-09 客户：记录示例甲的身份证 110101199001011237，电话 13800138000。\n"
                "本月共处理 6262 条工单，记录整理协调 3 次。\n"
            )
        with open(names, "w", encoding="utf-8") as handle:
            handle.write("示例甲\n")

        redacted = run("redact", "--in", raw, "--out", safe, "--names", names)
        self.assertEqual(redacted.returncode, 0, redacted.stderr)
        self.assertIn("反向核查：命中 0", redacted.stdout)

        with open(safe, encoding="utf-8") as handle:
            product = handle.read()
        self.assertNotIn("示例甲", product)
        self.assertNotIn("110101199001011237", product)
        self.assertNotIn("13800138000", product)
        self.assertIn("记录整理协调 3 次", product)

        verified = run("verify", "--raw", raw, "--product", safe, "--names", names)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn("命中 0", verified.stdout)

        scanned = run("scan", "--path", safe, "--names", names)
        self.assertEqual(scanned.returncode, 0, scanned.stderr)

    def test_verify_fails_on_leak(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        leaky = os.path.join(self.tmp.name, "leaky.md")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write("电话 13800138000")
        with open(leaky, "w", encoding="utf-8") as handle:
            handle.write("| 电话 | 13800138000 |")
        result = run("verify", "--raw", raw, "--product", leaky)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未通过", result.stderr)

    def test_redact_refuses_to_overwrite_input(self):
        raw = os.path.join(self.tmp.name, "raw.md")
        with open(raw, "w", encoding="utf-8") as handle:
            handle.write("电话 13800138000")
        result = run("redact", "--in", raw, "--out", raw)
        self.assertEqual(result.returncode, 1)
        self.assertIn("不能覆盖输入", result.stderr)

    def test_scan_selftest_exits_zero(self):
        result = run("scan", "--selftest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("自测通过", result.stdout)

    def test_scan_fails_on_leaky_file(self):
        leaky = os.path.join(self.tmp.name, "leak.md")
        with open(leaky, "w", encoding="utf-8") as handle:
            handle.write("password = \"P@ssw0rd123\"")
        result = run("scan", "--path", leaky)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)

    def _write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_draft_json(self):
        chat = self._write(
            "chat.md",
            "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下（记录号 REC-0001）\n"
            "2026-12-09 10:05 运维：收到，马上处理\n"
            "2026-12-09 10:06 客户：谢谢\n",
        )
        result = run("draft", "--in", chat, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["messages"], 3)
        self.assertEqual(len(payload["drafts"]), 1)
        self.assertEqual(payload["drafts"][0]["kind"], "data-change")
        self.assertEqual(payload["drafts"][0]["object_id"], "REC-0001")
        self.assertEqual(payload["drafts"][0]["sla"]["reply_minutes"], 3)
        self.assertEqual(len(payload["skipped"]), 2)

    def test_draft_month_day_requires_year(self):
        chat = self._write("chat.md", "12-09 10:02 客户：条目顺序错了，麻烦改一下\n")
        refused = run("draft", "--in", chat)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("年份", refused.stderr)

        passed = run("draft", "--in", chat, "--year", "2026")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("数据变更", passed.stdout)

    def test_ingest_then_sla(self):
        chat = self._write(
            "chat.md",
            "[2026-12-09 10:02:11] 客户：记录 A 的条目顺序错了，麻烦改一下（记录号 REC-0001）\n"
            "2026-12-09 10:05 运维：收到，马上处理\n",
        )
        ingested = run("ingest", "--in", chat, "--source", "wechat", "--store", self.store)
        self.assertEqual(ingested.returncode, 0, ingested.stderr)
        self.assertIn("成功 1 条", ingested.stdout)
        self.assertIn("T-20261209-001", ingested.stdout)

        listed = run("list", "--store", self.store)
        self.assertIn("T-20261209-001", listed.stdout)
        self.assertIn("数据变更", listed.stdout)

        metrics = run("sla", "--store", self.store, "--id", "T-20261209-001")
        self.assertEqual(metrics.returncode, 0, metrics.stderr)
        self.assertIn("首响 3 分钟", metrics.stdout)
        self.assertIn("达标", metrics.stdout)

        self.assertEqual(run("integrity", "--store", self.store).returncode, 0)

    def test_ingest_duplicate_is_skipped(self):
        chat = self._write("chat.md", "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下\n")
        first = run("ingest", "--in", chat, "--source", "wechat", "--store", self.store)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = run("ingest", "--in", chat, "--source", "wechat", "--store", self.store)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("重复 1 条", second.stdout)
        self.assertIn("成功 0 条", second.stdout)

    def test_ingest_reports_partial_failure_itemized(self):
        """N16：批量里既有成功也有未建档的，必须逐条列原因。"""
        chat = self._write(
            "chat.md",
            "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下（记录号 REC-0001）\n"
            "2026-12-09 10:03 客户：谢谢\n",
        )
        result = run("ingest", "--in", chat, "--source", "wechat", "--store", self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("成功 1 条", result.stdout)
        self.assertIn("跳过 1 条消息", result.stdout)
        self.assertIn("· 未建档（第 2 行 客户）", result.stdout)
        self.assertIn("不猜", result.stdout)

    def test_ingest_unknown_source_is_refused(self):
        chat = self._write("chat.md", "2026-12-09 10:02 客户：条目顺序错了，麻烦改一下\n")
        result = run("ingest", "--in", chat, "--source", "pigeon", "--store", self.store)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未知来源渠道", result.stderr)

    def test_sla_without_asked_at_is_refused(self):
        run("new", "--store", self.store, "--kind", "inquiry", "--source", "phone",
            "--text", "合成样本", "--id", "T-X")
        result = run("sla", "--store", self.store, "--id", "T-X")
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有咨询时间", result.stderr)

    def _ingest_sample(self):
        chat = self._write(
            "chat.md",
            "[2026-12-09 10:02:11] 客户：记录 A 的条目顺序错了，麻烦改一下（记录号 REC-0001）\n"
            "2026-12-09 10:05 运维：收到，马上处理\n",
        )
        result = run("ingest", "--in", chat, "--source", "wechat", "--store", self.store)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_report_generates_with_provenance(self):
        self._ingest_sample()
        out = os.path.join(self.tmp.name, "report.md")
        result = run("report", "--store", self.store, "--out", out, "--month", "2026-12")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(out, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("## 四、数字出处", content)
        self.assertIn("原始消息", content)
        self.assertIn("2026 年 12 月", content)
        self.assertIn("工单总数", content)
        # 生成的交付物必须自身能过门禁
        self.assertEqual(run("scan", "--path", out).returncode, 0)

    def test_report_text_and_json(self):
        self._ingest_sample()
        text = run("report", "--store", self.store, "--format", "text")
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("工单总数：1", text.stdout)

        payload = json.loads(run("report", "--store", self.store, "--format", "json").stdout)
        self.assertEqual(payload["ticket_count"], 1)
        self.assertTrue(payload["metrics"][0]["citations"])

    def test_report_on_empty_store_is_refused(self):
        result = run("report", "--store", self.store)
        self.assertEqual(result.returncode, 1)
        self.assertIn("还没有任何事件", result.stderr)

    def test_report_refuses_when_scan_fails(self):
        event = {
            "v": 1,
            "seq": 1,
            "type": "opened",
            "ticket": "T-1",
            "at": "2026-12-09T10:00:00+08:00",
            "data": {
                "kind": "inquiry",
                "source": "wechat",
                "original_text": "-----BEGIN RSA PRIVATE KEY-----",
            },
        }
        with open(self.store, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        out = os.path.join(self.tmp.name, "report.md")
        result = run("report", "--store", self.store, "--out", out)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未通过敏感扫描", result.stderr)
        self.assertFalse(os.path.exists(out), "被拒绝时不应落盘")

    def test_trace_seq_and_check(self):
        self._ingest_sample()
        traced = run("trace", "--store", self.store, "--seq", "1")
        self.assertEqual(traced.returncode, 0, traced.stderr)
        self.assertIn("原始消息时间", traced.stdout)

        checked = run("trace", "--store", self.store, "--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn("溯源自检通过", checked.stdout)

    def test_trace_missing_seq_is_refused(self):
        self._ingest_sample()
        result = run("trace", "--store", self.store, "--seq", "99")
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有序号 99", result.stderr)

    def test_convert_csv_then_draft(self):
        csv_path = self._write(
            "chat.csv",
            "时间,说话人,内容\n"
            '2026-12-09 10:02,客户,"条目顺序错了，麻烦改一下（记录号 REC-0001）"\n'
            "2026-12-09 10:05,运维,收到\n",
        )
        unified = os.path.join(self.tmp.name, "chat.md")
        converted = run("convert", "--in", csv_path, "--from", "csv", "--out", unified)
        self.assertEqual(converted.returncode, 0, converted.stderr)
        self.assertIn("已转换 2 条消息", converted.stdout)

        drafted = run("draft", "--in", unified, "--json")
        payload = json.loads(drafted.stdout)
        self.assertEqual(len(payload["drafts"]), 1)
        self.assertEqual(payload["drafts"][0]["object_id"], "REC-0001")

    def test_convert_month_day_without_year_is_refused(self):
        csv_path = self._write("chat.csv", "time,speaker,text\n12-09 10:02,客户,条目顺序错了\n")
        result = run("convert", "--in", csv_path, "--from", "csv",
                     "--out", os.path.join(self.tmp.name, "out.md"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("年份", result.stderr)

    def test_report_docx(self):
        self._ingest_sample()
        out = os.path.join(self.tmp.name, "月报.docx")
        result = run("report", "--store", self.store, "--format", "docx", "--out", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(out))
        with open(out, "rb") as handle:
            self.assertEqual(handle.read(2), b"PK")
        with zipfile.ZipFile(out) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("word/document.xml", archive.namelist())

    def test_report_docx_requires_out(self):
        self._ingest_sample()
        result = run("report", "--store", self.store, "--format", "docx")
        self.assertEqual(result.returncode, 1)
        self.assertIn("必须用 --out", result.stderr)

    def _run_args(self, data, backup, extra=()):
        py = sys.executable
        return [
            "run",
            "--store", os.path.join(self.tmp.name, "receipts.jsonl"),
            "--receipt-dir", os.path.join(self.tmp.name, "receipts"),
            "--log-dir", os.path.join(self.tmp.name, "logs"),
            "--intent", "规范化示例数据",
            "--precheck", f"{py} examples/run/precheck.py {data}",
            "--expect-hits", "1",
            "--backup", f"{py} examples/run/backup.py {data} {backup}",
            "--backup-to", backup,
            "--verify", f"{py} examples/run/verify.py {data}",
            "--rollback", "按备份文件复制回去",
            "--scope", "record-only",
            *extra,
            "--", py, "examples/run/migrate.py", data,
        ]

    def _prepare_run_data(self):
        data = os.path.join(self.tmp.name, "data.json")
        shutil.copyfile(os.path.join(ROOT, "examples", "run", "data.json"), data)
        return data, os.path.join(self.tmp.name, "backup.json")

    def test_run_dry_run_then_execute(self):
        data, backup = self._prepare_run_data()
        dry = run(*self._run_args(data, backup))
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("干跑", dry.stdout)
        with open(data, encoding="utf-8") as handle:
            self.assertIn("bad name", handle.read())  # 干跑不该改动数据

        executed = run(*self._run_args(data, backup, extra=("--execute", "--approved-by", "王工", "--by", "ops")))
        self.assertEqual(executed.returncode, 0, executed.stderr)
        self.assertIn("成功闭环", executed.stdout)
        with open(data, encoding="utf-8") as handle:
            self.assertIn("bad_name", handle.read())

        ledger_out = os.path.join(self.tmp.name, "台账.md")
        rendered = run(
            "ledger",
            "--store", os.path.join(self.tmp.name, "receipts.jsonl"),
            "--out", ledger_out,
        )
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        with open(ledger_out, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("命令行", text)
        self.assertIn("已完成", text)

    def test_run_records_external_ticket_and_search_finds_it(self):
        data, backup = self._prepare_run_data()
        args = self._run_args(data, backup, extra=("--ticket-id", "JIRA-9", "--execute", "--by", "ops"))
        result = run(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipts_dir = os.path.join(self.tmp.name, "receipts")
        receipt_files = [os.path.join(receipts_dir, name) for name in os.listdir(receipts_dir) if name.endswith(".md")]
        self.assertTrue(receipt_files)
        with open(receipt_files[0], encoding="utf-8") as handle:
            self.assertIn("JIRA-9", handle.read())

        found = run("search", "--store", os.path.join(self.tmp.name, "receipts.jsonl"),
                    "--term", "JIRA-9", "--json")
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertIn("JIRA-9", found.stdout)

    def test_search_shows_kinds_and_labels(self):
        run("new", "--store", self.store, "--config", CONFIG,
            "--at", "2026-12-09T10:00:00+08:00",
            "--kind", "inquiry", "--source", "phone", "--text", "合成样本")
        table = run("search", "--store", self.store, "--config", CONFIG)
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("建档", table.stdout)
        self.assertIn("共 1 条", table.stdout)
        empty = run("search", "--store", self.store, "--config", CONFIG, "--term", "不存在的内容")
        self.assertEqual(empty.returncode, 0)
        self.assertIn("没有匹配", empty.stdout)

    def test_run_without_command_is_refused(self):
        result = run("run", "--intent", "空命令", "--rollback", "x", "--scope", "record-only")
        self.assertEqual(result.returncode, 1)
        self.assertIn("缺少要执行的命令", result.stderr)

    def test_run_missing_evidence_is_refused(self):
        data, _backup = self._prepare_run_data()
        result = run(
            "run",
            "--store", os.path.join(self.tmp.name, "receipts.jsonl"),
            "--receipt-dir", os.path.join(self.tmp.name, "receipts"),
            "--log-dir", os.path.join(self.tmp.name, "logs"),
            "--intent", "缺证据",
            "--rollback", "x",
            "--scope", "record-only",
            "--", sys.executable, "-c", "print('should not run')",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("缺少必要证据", result.stderr)

    def test_output_survives_ascii_locale(self):
        """CI 上常见 C locale：stdout 编码被强制成 ascii 时中文输出也不能崩。"""
        env = os.environ.copy()
        env.update({"LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONIOENCODING": "ascii"})
        result = subprocess.run(
            [sys.executable, CLI, "new", "--store", self.store, "--config", CONFIG,
             "--at", "2026-12-09T10:00:00+08:00", "--kind", "inquiry", "--source", "phone",
             "--text", "合成样本"],
            cwd=ROOT, capture_output=True, text=True, timeout=60, env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("已建档", result.stdout)

    def test_repair_argv_restores_utf8_surrogates(self):
        """Linux 非 UTF-8 locale 下 argv 会带 surrogates，_repair_argv 必须还原。"""
        from receipt_kit.cli import _repair_argv

        broken = "合成样本".encode("utf-8").decode("ascii", "surrogateescape")
        self.assertNotEqual(broken, "合成样本")
        original = sys.argv
        try:
            sys.argv = ["receipt", "new", "--text", broken]
            _repair_argv()
            self.assertEqual(sys.argv[3], "合成样本")
        finally:
            sys.argv = original

    def test_version_flag(self):
        result = run("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn(f"receipt {__version__}", result.stdout)

    def test_bad_config_exits_two(self):
        broken = os.path.join(self.tmp.name, "broken.json")
        with open(broken, "w", encoding="utf-8") as handle:
            handle.write("{oops")
        result = run("config", "--config", broken)
        self.assertEqual(result.returncode, 2)
        self.assertIn("不是合法 JSON", result.stderr)


if __name__ == "__main__":
    unittest.main()
