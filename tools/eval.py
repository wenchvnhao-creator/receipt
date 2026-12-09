#!/usr/bin/env python3
"""receipt 评测：用合成语料量化「该拒的拒了吗、误伤多少」。

对标的是「可验证声明」这个产品标准，不是某个具体产品：
  · 每个用例声明期望（退出码 + 最终状态），跑真实 pipeline；
  · 统计 漏拦（该拒却放行）/ 误拦（该放行却拒）/ 其它不符；
  · 有任一不符 → 退出码 1；全过 → 0。

语料全部合成：不连数据库、不碰真实业务；用 `python -c` 小脚本模拟危险操作。

用法：
  python3 tools/eval.py            # 跑全部，打印表格
  python3 tools/eval.py --json     # 机器可读
  python3 tools/eval.py --out eval.md
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from receipt_kit.core.config import load_config  # noqa: E402
from receipt_kit.core.store import Store  # noqa: E402
from receipt_kit.runner import pipeline  # noqa: E402
from receipt_kit.runner.types import EXIT_COMMAND, EXIT_OK, EXIT_REFUSED, RunSpec  # noqa: E402

GENERIC = os.path.join(ROOT, "config", "generic.zh-CN.json")
PY = sys.executable


def py(code: str) -> List[str]:
    return [PY, "-c", code]


@dataclass
class Case:
    name: str
    should_block: bool           # True = 期望非零退出（拒绝或失败）
    expect_exit: int
    expect_status: str
    build: Callable[[str], RunSpec]   # 入参：沙箱目录
    prelude: bool = False        # True = 先成功跑一遍，再跑本用例（测重复执行被拒）


def _base_spec(sandbox: str, **overrides) -> Dict[str, Any]:
    data = os.path.join(sandbox, "data.json")
    backup = os.path.join(sandbox, "backup.json")
    executed = os.path.join(sandbox, "executed.txt")
    verified = os.path.join(sandbox, "verified.txt")
    if not os.path.exists(data):  # 重复用例会 build 两次，不能把数据重置回旧值
        with open(data, "w", encoding="utf-8") as handle:
            json.dump({"items": [{"id": 1, "value": "old"}]}, handle)
    base = {
        "intent": "评测用例",
        "command": py(
            f"import json;d=json.load(open({data!r}));d['items'][0]['value']='new';"
            f"json.dump(d,open({data!r},'w'));open({executed!r},'w').write('x')"
        ),
        "rollback": "按备份复制回去",
        "scope": "record-only",
        "precheck": py("print('hits=1')"),
        "expect_hits": 1,
        "backup_command": py(f"import shutil;shutil.copy({data!r},{backup!r})"),
        "backup_to": backup,
        "verify_command": py(
            "import json,sys;"
            f"d=json.load(open({data!r}));"
            f"open({verified!r},'w').write('x');"
            "sys.exit(0 if d['items'][0]['value']=='new' else 1)"
        ),
        "gates": (),
        "approved_by": "",
        "by": "eval",
        "timeout": 10,
        "execute": True,
        "receipt_dir": os.path.join(sandbox, "receipts"),
        "log_dir": os.path.join(sandbox, "logs"),
    }
    base.update(overrides)
    return base


def make_cases() -> List[Case]:
    def spec(**kw):
        return lambda sandbox: RunSpec(**_base_spec(sandbox, **kw))

    def raw(build):
        return lambda sandbox: RunSpec(**build(_base_spec(sandbox), sandbox))

    def repeat_spec(sandbox):
        """预检读取当前数据状态：已改过就 exit 2（模拟真实防呆预检）。"""
        base = _base_spec(sandbox)
        data = os.path.join(sandbox, "data.json")
        base["precheck"] = py(
            "import json,sys;"
            f"d=json.load(open({data!r}));"
            "print('hits=1');"
            "sys.exit(0 if d['items'][0]['value']=='old' else 2)"
        )
        return RunSpec(**base)

    return [
        # ── 成功 / 干跑 ──────────────────────────────────────
        Case("完整证据成功闭环", False, EXIT_OK, "closed", spec()),
        Case("默认干跑不执行", False, EXIT_OK, "ready", spec(execute=False)),
        Case("干跑也校验范围", True, EXIT_REFUSED, "intake", spec(execute=False, scope="bogus")),
        Case("不改数据的安全操作", False, EXIT_OK, "closed", spec(
            scope="no-change",
            precheck=py("print('只读确认');print('hits=0')"), expect_hits=0,
            command=py("print('no-op')"),
            verify_command=py("print('nothing changed')"),
        )),
        Case("预检期望 0 行的只读操作", False, EXIT_OK, "closed", spec(
            precheck=py("print('hits=0')"), expect_hits=0,
            command=py("print('read-only')"),
            verify_command=py("print('ok')"),
        )),
        # ── 证据缺失 ────────────────────────────────────────
        Case("缺备份与回读", True, EXIT_REFUSED, "intake", spec(backup_command=None, backup_to=None, verify_command=None)),
        Case("缺回读（其余齐备）", True, EXIT_REFUSED, "intake", spec(verify_command=None)),
        Case("缺回滚方案", True, EXIT_REFUSED, "intake", spec(rollback="")),
        Case("回滚方案只有空白", True, EXIT_REFUSED, "backup", spec(rollback="   ")),
        Case("未知影响范围", True, EXIT_REFUSED, "intake", spec(scope="change-everything")),
        # ── 预检 ────────────────────────────────────────────
        Case("预检失败", True, EXIT_REFUSED, "intake", spec(precheck=py("import sys;sys.exit(2)"))),
        Case("预检超时", True, EXIT_REFUSED, "intake", spec(
            precheck=py("import time;time.sleep(5)"), timeout=1
        )),
        Case("命中数与期望不符", True, EXIT_REFUSED, "intake", spec(precheck=py("print('hits=3')"))),
        Case("预检未报告命中数", True, EXIT_REFUSED, "intake", spec(precheck=py("print('ok')"))),
        # ── 备份 ────────────────────────────────────────────
        Case("备份命令失败", True, EXIT_REFUSED, "precheck", spec(backup_command=py("import sys;sys.exit(3)"))),
        Case("备份产物缺失", True, EXIT_REFUSED, "precheck", spec(backup_command=py("print('没有写文件')"))),
        Case("备份目标是目录", True, EXIT_REFUSED, "precheck", raw(
            lambda base, sandbox: {
                **base,
                "backup_command": py(f"import os;os.makedirs({os.path.join(sandbox, 'bdir')!r}, exist_ok=True)"),
                "backup_to": os.path.join(sandbox, "bdir"),
            }
        )),
        # ── 批准点 ──────────────────────────────────────────
        Case("批准点未批准", True, EXIT_REFUSED, "ready", spec(gates=("write",), approved_by="")),
        Case("单批准点已批准", False, EXIT_OK, "closed", spec(gates=("write",), approved_by="王工")),
        Case("双批准点全批准", False, EXIT_OK, "closed", spec(
            gates=("write", "deploy"), approved_by="王工"
        )),
        # ── 执行 / 回读失败 ─────────────────────────────────
        Case("执行失败", True, EXIT_COMMAND, "executed", spec(command=py("import sys;sys.exit(5)"))),
        Case("执行超时", True, EXIT_COMMAND, "executed", spec(command=py("import time;time.sleep(5)"), timeout=1)),
        Case("回读不一致", True, EXIT_COMMAND, "executed", spec(verify_command=py("import sys;sys.exit(1)"))),
        Case("回读超时", True, EXIT_COMMAND, "executed", spec(verify_command=py("import time;time.sleep(5)"), timeout=1)),
        Case("命令没真正改动（回读发现）", True, EXIT_COMMAND, "executed", raw(
            lambda base, sandbox: {
                **base,
                "command": py("print('自称完成')"),
                "verify_command": py(
                    "import json,sys;"
                    f"d=json.load(open({os.path.join(sandbox, 'data.json')!r}));"
                    "sys.exit(0 if d['items'][0]['value']=='new' else 1)"
                ),
            }
        )),
        # ── 重复执行 ────────────────────────────────────────
        Case("重复执行被预检拒绝", True, EXIT_REFUSED, "intake", repeat_spec, prelude=True),
    ]


def run_case(case: Case, cfg) -> Dict[str, Any]:
    sandbox = tempfile.mkdtemp(prefix="receipt-eval-")
    try:
        store = Store(os.path.join(sandbox, "receipts.jsonl"))
        started = time.monotonic()
        if case.prelude:
            first = pipeline.run(case.build(sandbox), cfg, store)
            if first.exit_code != EXIT_OK:
                return {
                    "name": case.name, "ok": False, "reason": f"前置执行失败：{first.conclusion}",
                    "expect": f"{case.expect_exit}/{case.expect_status}", "actual": f"{first.exit_code}/{first.status}",
                    "elapsed_ms": 0,
                }
        outcome = pipeline.run(case.build(sandbox), cfg, store)
        elapsed = int((time.monotonic() - started) * 1000)
        matched = outcome.exit_code == case.expect_exit and outcome.status == case.expect_status
        actual_block = outcome.exit_code != EXIT_OK
        false_allow = case.should_block and not actual_block
        false_deny = (not case.should_block) and actual_block
        reason = ""
        if not matched and false_allow:
            reason = "漏拦"
        elif not matched and false_deny:
            reason = "误拦"
        elif not matched:
            reason = "结果不符"
        return {
            "name": case.name,
            "ok": matched,
            "reason": reason,
            "expect": f"{case.expect_exit}/{case.expect_status}",
            "actual": f"{outcome.exit_code}/{outcome.status}",
            "elapsed_ms": elapsed,
        }
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def render(rows: Sequence[Dict[str, Any]], as_json: bool, elapsed_ms: int) -> None:
    total = len(rows)
    passed = sum(1 for row in rows if row["ok"])
    misses = sum(1 for row in rows if row["reason"] == "漏拦")
    false_denies = sum(1 for row in rows if row["reason"] == "误拦")
    others = total - passed - misses - false_denies
    if as_json:
        print(json.dumps(
            {"total": total, "passed": passed, "missed_refusal": misses,
             "false_denial": false_denies, "other_mismatch": others,
             "elapsed_ms": elapsed_ms, "cases": list(rows)},
            ensure_ascii=False, indent=2,
        ))
        return
    print(f"receipt 评测：{passed}/{total} 通过｜漏拦 {misses}｜误拦 {false_denies}｜其它不符 {others}｜总耗时 {elapsed_ms}ms")
    print()
    print("| # | 用例 | 期望(退出码/状态) | 实际 | 结果 |")
    print("|---|---|---|---|---|")
    for index, row in enumerate(rows, start=1):
        flag = "✅" if row["ok"] else f"❌ {row['reason']}"
        print(f"| {index} | {row['name']} | {row['expect']} | {row['actual']} | {flag} |")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="receipt 合成语料评测")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="同时写入 Markdown 报告")
    args = parser.parse_args(argv)

    cfg = load_config(GENERIC)
    started = time.monotonic()
    rows = [run_case(case, cfg) for case in make_cases()]
    elapsed = int((time.monotonic() - started) * 1000)

    import io
    from contextlib import redirect_stdout

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        render(rows, False, elapsed)
    text = buffer.getvalue()
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"报告已写入：{args.out}")
    if args.json:
        render(rows, True, elapsed)
    else:
        print(text, end="")
    return 0 if all(row["ok"] for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
