# run 验收对照（危险操作回执 · 原型）

对照 `docs/05` 的**六段式写库骨架**与 `docs/06` 的 R6（台账长期为空），验证：
**把「一个人扛全部」岗位的变更纪律，做成一条可执行、会留证的命令。**

## 一、命令设计

```bash
receipt run \
  --intent "规范化学员名称字段" \
  --precheck "psql -c 'select count(*) from t where name like ''% %'''"   --expect-hits 1 \
  --backup   "./dump.sh /backup/before.csv"     --backup-to /backup/before.csv \
  --verify   "./check.sh" \
  --rollback "按 /backup/before.csv 逐行改回" \
  --scope    record-only \
  -- ./migrate.py
```

- **默认干跑**：只跑预检 + 备份，不执行。加 `--execute` 才真正执行。
- **四道硬门槛**：预检通过 → 备份文件存在且非空 → 有回滚方案 → 有回读命令；缺任一，直接拒绝，什么都不做。
- **批准点**：`--gate write` 时需要 `--approved-by <人>`，否则停在待执行。
- **不经 shell**：命令按参数直接执行；管道/通配符/重定向不生效（要 shell 语义请显式 `bash -c`，并在回执里可见）。

## 二、对照 docs/05 六段式骨架

| docs/05 骨架 | run 的落地 | 验证 |
|---|---|---|
| ① 备份整行 CSV（硬性交付物） | `--backup` + `--backup-to`；文件不存在/为空即拒绝 | `test_backup_file_missing_is_refused` |
| ② 硬编码旧值防呆预检，命中 0 行即中止 | `--precheck`，非 0 退出即中止，未执行任何变更 | `test_precheck_failure_stops_before_backup` |
| ③ 幂等检查（已等于目标则退出 0） | 由用户脚本负责（`--precheck` 里做）；run 原样记录退出码 | 示例 `examples/run/migrate.py` 幂等实现 |
| ④ `--execute` 才写库 | run 自身默认干跑，`--execute` 才执行主命令 | `test_dry_run_does_not_execute` |
| ⑤ 解密回读验证 | `--verify`，非 0 即不闭环 | `test_verify_failure_is_not_closed` |
| ⑥ 台账写回滚路径 | 回执底部直接生成四段式台账行；`ledger` 命令可整表重生成 | `test_ledger_row_after_success`、`test_success_receipt_contains_ledger_row` |
| 范围三档显式声明 | `--scope` 必填，取值来自配置；未声明即拒绝 | `test_unknown_scope_is_refused` |
| 批准点 | `--gate` + `--approved-by`；缺批准人停在待执行 | `test_gate_without_approval_waits` |

## 三、对照 R6：台账不再靠人抄

- 每次 run 产生一份**回执**（`receipts/<工单号>.md`），底部带一行可直接粘贴的四段式台账。
- `ledger --store … --out 台账.md` 能从事实源**整表重生成**，含合计与「人天」粗算。
- 失败也留痕：预检失败、备份失败、执行失败、回读不一致、超时，都会写进事实源并生成回执（结论标签不同）。
- 台账视图对失败单显示「未完成」，不伪装成进行中。

## 四、退出码

| 码 | 含义 | 例子 |
|---|---|---|
| 0 | 成功闭环，或干跑完成 | `test_success_closes_the_chain` |
| 1 | 证据不全/预检失败/备份失败/待批准/被拒绝 | 四条拒绝路径测试 |
| 2 | 环境错误（命令不存在、配置非法、回执写不出） | —— |
| 3 | 命令执行失败 / 回读不一致 / 超时 | `test_execute_failure_is_recorded_but_not_closed` 等 |

脚本与 CI 只看退出码，不看输出里的对勾。

## 五、套路 A 合成演练结果

演练目录：`examples/address-change/`（SQLite 模拟两表 + 可逆编码模拟密文，全合成数据）。
三档范围各跑一条 `run`，结果如下（均有测试断言）：

| 场景 | 预检 | 执行 | 回读 | 结论 |
|---|---|---|---|---|
| 主档 + 快照（`record-and-snapshot`） | 命中 2 行 | 两表各改 1 行 | 两表均为新址 ✔ | 成功闭环 |
| 只改主档（`record-only`） | 命中 1 行 | 主档改 1 行 | 主档新址 ✔、快照旧址 ✔ | 成功闭环 |
| 不改数据（`no-change`） | 命中 0 行 | 不执行 | 两表均为旧址 ✔ | 成功闭环 |
| 重复执行 A 档 | 命中 0 行（期望 2） | 未执行 | — | 拒绝（退出 1） |
| 只改主档却按两表回读 | 命中 1 行 | 主档改 1 行 | 快照仍旧址 ❌ | 不闭环（退出 3） |

测试：`tests/test_drill.py`（8 条）。

## 六、边界（诚实说明）

- **只杀直接子进程**：超时会 kill 主命令，但它派生的后台进程可能残留（生产用应配进程组/容器）。
- **不做解密回读**：真实业务里的 AES 字段解密比对，由 `--verify` 指向的自有脚本完成；run 只认退出码。
- **不做审批流**：批准人是命令行里的一个名字，可信度取决于谁在执行；真要强审批，需要接外部系统。
- **单文件事实源**：与 M0 相同，没有并发锁；多人同时跑 run 需要外部串行（后续可加锁）。
- **核心层仍然纯净**：`src/receipt_kit/core/` 依旧禁止 subprocess（AST 测试断言），执行能力只在 `src/receipt_kit/runner/` 一层。
