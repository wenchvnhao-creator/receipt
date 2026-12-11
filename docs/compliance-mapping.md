# 变更控制与审计要求映射表

[← 返回主 README（中文）](../README.zh-CN.md) | [English README](../README.md)

本表用于将 `receipt` 的工程机制映射到大型组织常见的**变更管理、内部控制与安全审计**控制项（例如等保 2.0 运维管理、ISO 27001 变更控制、ITGC 变更管理），方便合规/审计人员快速对号入座。

> 诚实声明：`receipt` 是**本地执行证据层**，不是身份认证系统、不是审批流平台、也不是运行期沙箱。
> 下表“需配合”列明确标出了它不负责的部分。

| 控制域 | 常见审计/内控要求 | `receipt` 提供的机制 | 留下的可核查证据 | 需配合（边界） |
|---|---|---|---|---|
| **变更方案与影响评估** | 变更前须明确影响范围与回滚方案，供审批人评估 | `receipt plan` 只读预检 + `--preview` 抽样；`--scope` 与 `--rollback` 必填，未声明拒绝 | `plan.md`（命中数、样例行、命令、回滚、审批清单） | 方案内容真实性由发起人与审批人把关 |
| **变更审批** | 高危变更执行前须获授权批准 | `--gate` + `--approved-by`；未批准时停在 `ready`/`blocked`，不启动主命令；`--ticket-id` 关联外部工单 | 回执与台账中的批准点、批准人、外部工单号 | `--approved-by` 是留痕字段而非身份认证；强认证需由工单系统/IdP 承担 |
| **变更前备份** | 改数据前必须完成可验证备份 | `--backup` + `--backup-to`；主命令启动前校验备份文件**存在、是普通文件且非空** | 回执中的备份路径、字节数、SHA-256 指纹 | 备份文件的异地保存与恢复演练需外部制度保障 |
| **最小影响面（防误操作）** | 变更命中行数须与预期一致，防止条件写宽 | `--expect-hits` 强校验预检 stdout 的 `hits=N`；不等或未报告即拒绝执行 | 回执中的「期望 X / 实际 Y」记录与预检日志 | SQL WHERE 条件本身的业务逻辑正确性需人审 |
| **变更后验证** | 变更完成须经回读确认，失败不得闭环 | `--verify` 必填且退出码必须为 0；失败或超时返回退出码 3，状态停在 `executed`（不闭环） | 回执中的回读退出码、耗时与完整日志路径 | 验证脚本需覆盖关键业务不变量 |
| **执行过程留痕** | 记录谁、何时、执行了什么命令、结果如何 | 只追加 JSONL 事实源；每次运行自动产出 Markdown 回执，支持 `receipt show --html` 单文件导出 | `receipts/T-*.md`、单文件 HTML 回执、台账视图 | — |
| **日志防篡改** | 防止事后静默修改或删除变更记录 | 事件级 `prev`/`h` 哈希链 + 写锁；`receipt integrity --anchor` 追加链尾哈希到外部文件，`--check-anchor` 校验 | `receipt integrity` 校验报告与外部锚点文件 | 单机无外部锚点时不防蓄意重写；须将锚点文件存至异机/只读存储 |
| **可追溯与检索** | 审计抽查时能快速定位特定时间/对象/执行人的变更 | `receipt search`（按关键词/执行人/工单/时间检索）与 `receipt trace`（事件溯源） | 检索 JSON/表格输出与事件序列 | — |
| **数据不出内网** | 敏感变更与运维证据不得外泄至公网服务 | 纯本地运行、零第三方依赖、核心层 AST 纯度测试禁止网络模块 | `tests/test_purity.py` 自动化守卫 | 回执/日志外发由使用者自行控制 |
| **AI Agent 协同安全** | 允许 AI 辅助准备，但禁止 AI 未经人工批准直接改生产 | `receipt mcp` 仅暴露 `plan`/`dry_run`/`search`/`integrity`，协议层物理禁止 `--execute`；配合 `guardrail-kit` 拦截高危调用 | MCP 干跑回执 + `guardrail-kit` 审计日志 | 需在 Agent 客户端配置中禁用裸 shell 执行或启用门禁 |

## 审计抽查常用命令

```bash
# 1. 查某段时间某张表/某人的全部变更
receipt search --store data/receipts.jsonl --term users --since 2026-12-01T00:00:00+08:00

# 2. 校验事实源完整性并比对外部锚点
receipt integrity --store data/receipts.jsonl --check-anchor /secure/anchors/receipt-anchor.jsonl

# 3. 导出单张工单的单文件 HTML 回执（可直接交审计）
receipt show --store data/receipts.jsonl --id T-20261210-001 --html --out audit-T-20261210-001.html

# 4. 从事实源一键重生成台账
receipt ledger --store data/receipts.jsonl --out ledger.md
```
