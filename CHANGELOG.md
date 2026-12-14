# 变更记录

## v1.0.1（2026-12-14）· M0：机器可读输出

- `receipt run --json`：输出稳定 JSON 契约（ticket_id/status/exit_code/conclusion/message/receipt_path/
  backup_sha256/expected_hits/observed_hits/executed/stages），退出码契约不变。
- `receipt plan --json`：输出 ready/observed_hits/path/command/precheck/preview/rollback 等字段。
- `receipt show --json`：输出工单状态、证据字段、批准点与完整事件历史（与 `--html` 互斥）。
- 新增 4 条 JSON 契约测试（严格 `json.loads` 整个 stdout、拒绝场景仍输出 JSON、退出码不变）。
- 测试 363 → 367；版本 1.0.1。

## v1.0.0（2026-12-11）· Agent 闭环、HTML 回执与分发就绪

- **叙事减法**：主 README（中英）聚焦核心执行链（`adapter → plan → run → receipt → search → integrity`），
  服务台账/月报 docx/脱敏详细文档收纳至 `docs/service-ledger.md`（代码与测试完整保留）。
- **本地只读 MCP（`receipt mcp`）**：纯标准库 JSON-RPC 2.0 stdio，暴露 `receipt_plan`、`receipt_dry_run`、
  `receipt_search`、`receipt_integrity`，**协议层物理禁止 `--execute`**；配合 `guardrail-kit` 实现
  *Agent prepares, human executes, receipt proves* 闭环。
- **单文件 HTML 回执（`receipt show --html [--out FILE]`）**：零依赖、内联样式、防 XSS 转义，支持离线打开与打印 PDF。
- **分发与合规基础设施**：PyPI Trusted Publishing（`.github/workflows/release.yml`）、复合 GitHub Action（`action.yml`）、
  `Dockerfile` 与 `docs/compliance-mapping.md`（10 项变更控制与审计要求映射表）。
- 测试 357 → 363；评测 26/26；版本 1.0.0。

## v0.9.1（2026-12-10）· 外部锚点

- `receipt integrity --anchor <file>`：把当前链尾哈希追加到仓库外 JSONL（可放另一台机器/审计邮箱），
  只允许在事实源健康时锚定。
- `receipt integrity --check-anchor <file>`：比对当前链尾与最后一条锚点；不一致即退出 1（可发现蓄意重写/回滚）。
- 新增 1 条 CLI 测试；测试 356 → 357；版本 0.9.1。

## v0.9.0（2026-12-10）· 变更方案（影响预览）

- 新增 `receipt plan`：只读预检 + 影响预览 → Markdown 方案（命中数、样例行、命令、回滚、审批清单）。
  不写事实源、不改数据；预检失败/命中不符仍出方案但标记「不可提交」并写明原因。
- 适配器新增 `preview.sql` / `preview.sh`（前 20 行只读预览），生成的 README 补「先出方案」用法。
- `read_hits` 从 pipeline 抽到 `runner/exec.py`，plan 与 run 共用同一套 `hits=N` 解析。
- 测试 348 → 356；版本 0.9.0。

## v0.8.1（2026-12-10）· 工单桥 + 事实源检索

- `receipt run --ticket-id JIRA-123`：外部工单号写进 opened 事件、回执（「外部工单」行）与台账问题列。
- 新增 `receipt search`：对只追加 JSONL 做检索，支持关键词 / 执行人 / 工单 / 事件类型 / 时间窗口 / `--limit` / `--json`。
- 新增 `report/search.py`（不建索引，直接过滤事件）；7 条检索单测 + 2 条端到端测试。
- 测试 338 → 348；版本 0.8.1。

## v0.8.0（2026-12-10）· 数据库适配器：一条 WHERE 生成四件套

- 新增 `receipt adapter postgres|mysql|sqlite --table ... --where ...`：生成
  `precheck/backup/verify` 的 `.sql` + `.sh`、`rollback.md` 与 README（含完整 `receipt run` 命令）。
- SQL 放独立文件，不在 shell 里拼字符串（WHERE 里的引号/`$` 不会被解释）；连接信息只走环境变量。
- 预检严格输出 `hits=N`（配合 `--expect-hits`）；备份为空即失败（对应「没有备份不执行」）。
- 校验：表名白名单、WHERE 非空；12 条测试（渲染 / CLI / `bash -n` / SQLite 端到端跑通四道门槛）。
- 测试 326 → 338；版本 0.8.0。

## v0.7.5（2026-12-10）· 首屏重写 + 诚实边界

- 默认 README 改为英文（中文版 `README.zh-CN.md`），首屏重写：一句话定位、适合/不适合表、30 秒离线 demo、回执样例。
- 新增「为流程严格、重视审计的组织而设计」：需求 → 机制 → 留下什么证据 对照表。
- 仓库内行业业务属性全部泛化（示例、表名、编号、commit 信息），新增 `tools/check_history.py` 推送前检查。
- README 新增「诚实边界」：审批是留痕不是认证、不是沙箱、哈希链无外部锚点、命令不经 shell、单机单文件、适配器仅示例。
- 修正 PyPI 表述（尚未发布，仅源码安装）与测试数字（326）。
- 版本 0.7.5。

## v0.7.4（2026-12-10）· 修 Linux 非 UTF-8 locale 下中文参数崩溃

- CI 日志实证：非 UTF-8 locale 下 `sys.argv` 中文被 surrogateescape，写事实源哈希时 `UnicodeEncodeError`。
- CLI 入口新增 `_repair_argv()`；新增 surrogate 还原单测。版本 0.7.4。

## v0.7.3（2026-12-10）· CI：Python 3.8 改跑 ubuntu-22.04

- `ubuntu-latest` 已切 24.04，setup-python 装不出 3.8；3.8 固定 ubuntu-22.04，关闭 fail-fast。

## v0.7.2（2026-12-10）· 修 C locale 下中文输出崩溃

- workflow 统一 `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8`；新增 packaging job。
- CLI 主动把 stdout/stderr 切 UTF-8；新增 ASCII locale 回归测试。

## v0.7.1（2026-12-10）· 补齐 sdist 打包

- 新增 `MANIFEST.in`：sdist 带上 `receipt_kit/config/*.json` 与许可证/文档；补 url/author 元数据。
- 验收：sdist 装进干净 venv 后 `receipt --version` / `demo` / config 全部正常。

## v0.7.0（2026-12-10）· --expect-hits 真校验

- 声明 `--expect-hits` 后预检必须输出 `hits=N`：读不到拒绝、不等拒绝并带实际值。
- 回执打印「预检命中：期望 X / 实际 Y」；新增 `integrity --digest`；评测 24 → 26 例。
- 文档写明哈希链「防误改误删，不防蓄意重写」。

## v0.6.0（2026-12-10）· 包重构：src/receipt_kit

- 四个顶级包（core/report/runner/adapters）收进单一 `receipt_kit`，消除 site-packages 命名空间污染。
- 配置三级解析（环境变量 → 仓库根 → 包内）；运行期产物默认落在当前目录。
- 根 `cli.py` 保留为 3 行 shim，`python3 cli.py` 与 quickstart 用法不变。

## v0.5.1（2026-12-09）· 分发名改为 receipt-kit

- PyPI 上 `receipt` 已被占用；`receipt-kit` 可用。命令与品牌不变。

## v0.5.0（2026-12-09）· 写锁 + 哈希链

- 同机多进程写入串行化（fcntl/msvcrt，10s 超时）；每个事件带 prev/h 哈希链。
- `integrity` 能发现改行/删行；restore 持锁，避免边写边回滚。

## v0.4.0（2026-12-09）· 发布准备

- 评测扩到 24 例（含误伤/边界）；备份目标必须是普通文件；README 徽章、SECURITY、CONTRIBUTING、发布说明。

## v0.3.6（2026-12-09）· 首屏补齐

- 新增「为什么不直接用变更/工单系统」、事实源/视图白话解释、30 秒安装确认、GIF 静态首帧。

## v0.3.5（2026-12-09）· 完整英文 README

- `README.en.md` 全文英文；中英互链；中文版补退出码 3 与测试数。

## v0.3.4（2026-12-09）· 首屏演示

- `docs/demo.gif`（10 秒真实命令演示）+ `receipt --version`；README 首屏加演示图与英文 quick start。

## v0.3.3（2026-12-09）· 自带评测 + CI

- `tools/eval.py`（14 个合成用例，漏拦/误拦统计）；GitHub Actions 矩阵；第三方依赖披露。

## v0.3.2（2026-12-09）· D-1 归属确认 + 发布自检

- 项目所有人确认三档发布口径：核心代码可发（Apache-2.0）、方法论泛化可发、客户系统细节不得出现；
  记录写入 `docs/DECISIONS.md`，发布清单 D-1 项关闭。
- 新增 `tools/release_check.py`：发布前扫客户标识（词表放仓库外）+ PII（证件号/手机号），FAIL 即阻断；
  合成测试数据用 `tools/pii-allowlist.txt` 豁免并注明来源。
- 新增 `tests/test_release_check.py` 8 条；测试总数 299。
- 实测：该自检对本仓库 FAIL 0（WARN 22 处均为「记录/业务」等行业通用词，不阻断）。

## v0.3.1（2026-12-09）· 套路 A 合成演练

- 新增 `examples/address-change/`：用 SQLite 两表 + 可逆编码，演练真实运维的凭证地址修改。
- 三档范围（主档+快照 / 只改主档 / 不改）、双保险 WHERE、防呆预检、解密回读、备份 CSV 全部落地。
- 失败演示：重复执行被预检拒绝；只改主档却按两表回读 → 不闭环。
- 新增 `tests/test_drill.py` 8 条；测试总数 291。
- 个人沉淀区两份文档同步更名为 receipt（PRD 升 V1.1）。

## v0.3.0（2026-12-09）· 更名为 receipt

- 项目名定为 **receipt**（中文「回执」）：`servicetrail` 讲「服务」，开发者第一眼对不上自己的危险脚本。
- 首屏重写：一句话「危险命令照跑，但要留下回执」+ 60 秒命令 + 「它防住什么」对照表 + 四道门槛。
- 可安装：`pyproject.toml` + `setup.cfg` + `setup.py`，控制台入口 `receipt`（`setup.py develop` 在 setuptools 58 下实测可用）。
- CLI 描述改为回执口径；`run`/`ledger` 仍是默认入口，聊天台账降为可选能力。
- 全仓把 `servicetrail` 改为 `receipt`（配置 project 字段、测试断言、文档）。

## v0.2.0（2026-12-09）· 危险操作回执（原型）

- 新增 `runner/` 执行层（唯一允许 subprocess 的层，core 仍纯）：
  `run` 一条命令完成 **预检 → 备份 → 执行 → 回读**，默认干跑，`--execute` 才真正执行。
- 四道硬门槛：预检非 0 中止、备份不存在/为空拒绝、缺回滚方案拒绝、缺回读命令拒绝。
- 批准点：`--gate` 需 `--approved-by`，否则停在待执行。
- 自动产出：`receipts/<工单号>.md`（执行链 + 证据 + sha256 + 台账行 + 数字出处）。
- 新增 `ledger` 命令：台账从事实源整表重生成（四段式：范围→变更→验证→备份/回滚）。
- 失败也留痕：预检失败/备份失败/执行失败/回读不一致/超时，均写事件并出回执，退出码区分。
- 新增通用口径 `config/generic.zh-CN.json`（不绑行业），run/ledger 默认使用。
- 示例 `examples/run/`：全合成数据 + 预检/备份/迁移/回读四个脚本。
- 测试 283 条（新增 16 条 run 测试 + CLI 集成 + 纯度分层：runner 例外、core 禁子进程）。
- 文档：`docs/run-验收对照.md`，对照六段式骨架与台账缺口。

## v0.1.0（2026-12-09）

首个完整版本：M0–M4 全部落地，纯标准库、无网络、业务语义全部走配置。

### M0 · 状态机与事实源

- 九态状态机：`intake → precheck → backup → ready → executed → verified → ledgered → closed`
  （`blocked` 为侧态），每态有进入条件，缺证据即拒绝并指出缺哪条。
- JSONL 只追加事实源：写前备份、写后行数校验、可按备份回滚；日期强制 ISO 8601 带年份。
- 影响范围三档：未声明即 `null`，不许默认全改。
- 批准点：非空时只能停在待批准；批准只解除阻塞，推进仍要人下令。
- `demo` 一次演示四条拒绝路径。

### M1 · 脱敏与自证干净

- 正向脱敏：证件号（校验位 + 生日判定）、手机号、**精确姓名名单**；不留占位字样。
- 反向核查：用源敏感集合回扫产物，表格与正文分别计数，命中即拒绝。
- 交付前门禁：私钥、明文凭据、连接串、云 AccessKey、证件号、手机号、公网 IP、占位残留；
  FAIL 非零退出。内置 19 条自测，其中 9 条是**误报反例**。

### M2 · 从聊天到工单

- 三种时间戳（ISO / 中文日期 / 月-日，缺年份必须 `--year`）；续行并入上一条；说话人认不出记"未知"。
- 类型判定：配置化关键字规则；没有原话不建档；我方发言不成单；拿不准记 `other`。
- SLA：首响/闭环由原始时间戳计算，阈值走配置，可逐条回原文复核。
- 批量建档逐条列明细：成功 / 重复 / 失败 / 未建档（含原因），有失败即退出码 1（N16）。

### M3 · 溯源与报告

- 每个报告数字都带算法与事件引用，可展开到原始消息时间戳与原话摘录。
- Markdown / 纯文本 / JSON 三视图同源渲染；原话摘录先脱敏再进报告。
- 报告写出前自动过门禁，FAIL 拒绝落盘。

### M4 · 交付形态与接入

- docx：标准库 `zipfile` 直写 OOXML，与 Markdown 数字同源。
- 适配器：CSV（中英文列名）/ JSONL → 统一聊天文本，产物自包含。
- `quickstart.sh`：一条命令跑通全链，无网络、无依赖。
- `LICENSE`：Apache-2.0 官方全文（逐字一致）。

### 验证基线

- 当时 263 条测试（含误报反例、溯源自检、干净副本快速链路）。
- `python3 cli.py scan --path .`：FAIL 0 / WARN 0。
