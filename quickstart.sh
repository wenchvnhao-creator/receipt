#!/usr/bin/env bash
# servicetrail 快速链路：不需要安装任何依赖，只要 python3（3.8+）。
# 用法：bash quickstart.sh [工作目录]
set -euo pipefail
cd "$(dirname "$0")"

WORK="${1:-}"
if [ -z "$WORK" ]; then
  WORK="$(mktemp -d)"
fi
mkdir -p "$WORK"

python3 - <<'PY'
import sys
assert sys.version_info >= (3, 8), "需要 Python 3.8+，当前 %s" % (sys.version.split()[0],)
print("Python", sys.version.split()[0])
PY

step() { printf '\n=== %s ===\n' "$1"; }

step "① 九态状态机：缺证据就进不了下一步（含四条拒绝路径）"
python3 cli.py demo --dir "$WORK/demo" > "$WORK/demo.log"
grep -E "拒绝演示|^最终状态|事实源校验|拒绝路径演示" "$WORK/demo.log" || true

step "② 聊天记录 → 工单（没有原话不建档）"
python3 cli.py ingest --in examples/chat/sample-chat.md --source wechat --store "$WORK/tickets.jsonl" \
  > "$WORK/ingest.log"
grep -E "已建档|首响" "$WORK/ingest.log" || true

step "③ 平台导出格式转换（CSV → 统一聊天文本）"
python3 cli.py convert --in examples/chat/sample-chat.csv --from csv --out "$WORK/chat-from-csv.md"

step "④ 危险操作回执：默认干跑，只预检+备份，不执行"
cp examples/run/data.json "$WORK/data.json"
python3 cli.py run --store "$WORK/receipts.jsonl" \
  --receipt-dir "$WORK/receipts" --log-dir "$WORK/receipts/logs" \
  --intent "规范化示例数据（干跑）" \
  --precheck "python3 examples/run/precheck.py $WORK/data.json" --expect-hits 1 \
  --backup "python3 examples/run/backup.py $WORK/data.json $WORK/backup.json" \
  --backup-to "$WORK/backup.json" \
  --verify "python3 examples/run/verify.py $WORK/data.json" \
  --rollback "按备份文件复制回去" --scope record-only \
  -- python3 examples/run/migrate.py "$WORK/data.json" | head -7
python3 cli.py ledger --store "$WORK/receipts.jsonl" --out "$WORK/台账.md"

step "⑤ 月报：每个数字带出处，落盘前自动过敏感门禁"
python3 cli.py report --store "$WORK/tickets.jsonl" --month 2026-12 --out "$WORK/月报.md" | head -3
python3 cli.py report --store "$WORK/tickets.jsonl" --month 2026-12 --format docx --out "$WORK/月报.docx" | head -2

step "⑥ 溯源：把数字展开到原始消息"
python3 cli.py trace --store "$WORK/tickets.jsonl" --seq 1 | tail -2
python3 cli.py trace --store "$WORK/tickets.jsonl" --check

step "⑦ 交付前门禁自测"
python3 cli.py scan --selftest

if [ "${SERVICETRAIL_QUICKSTART_SKIP_TESTS:-0}" != "1" ]; then
  step "⑧ 全部测试（可选，约 3 秒；设置 SERVICETRAIL_QUICKSTART_SKIP_TESTS=1 可跳过）"
  python3 -m unittest discover -s tests -q 2>&1 | tail -2
fi

printf '\n✅ 全链跑通。产物在：%s\n' "$WORK"
printf '   %s\n' "$WORK/月报.md" "$WORK/月报.docx" "$WORK/tickets.jsonl" "$WORK/台账.md" "$WORK/receipts"
