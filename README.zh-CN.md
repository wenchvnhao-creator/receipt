# receipt

[English](README.md) | **中文**

![ci](https://github.com/wenchvnhao-creator/receipt/actions/workflows/ci.yml/badge.svg) ![license](https://img.shields.io/badge/license-Apache--2.0-blue) ![python](https://img.shields.io/badge/python-3.8%2B-brightgreen) ![deps](https://img.shields.io/badge/dependencies-0-brightgreen) ![eval](https://img.shields.io/badge/eval-26%2F26-brightgreen)

**一个 CLI：给「会改东西」的命令加四道闸门——预检 → 备份 → 执行 → 回读——跑完留下可验证的回执。**

**面向流程严格的组织设计：** 国有企业、事业单位、大型企业——变更要审批、要备份、要回读、要留痕，经得起审计。

> 没有备份不执行，没有回读不算完成。

`receipt run` 包装那条真正改数据的命令；你还要给它证据：只读预检（带期望命中数 `hits=N`）、备份、回读验证、回滚方案。
任何一项缺失，**主命令不会启动**。每次运行产出一份 Markdown 回执：命令、退出码、备份 sha256、命中数、下一步，
可直接贴进工单或事故复盘。
Agent 侧配套：[guardrail-kit](https://github.com/wenchvnhao-creator/guardrail-kit)，在 agent 调用工具前拦下危险操作。

![demo](docs/demo.gif)

<p align="center"><sub>真实输出：拒绝 → 干跑 → 执行 → 台账（10 秒）。使用已安装的 <code>receipt</code> 命令；GIF 不显示时看 <a href="docs/demo.png">静态首帧</a>。</sub></p>

## 适合谁用？

| 你是… | 结论 |
|---|---|
| 经常手工改生产数据（SQL、脚本、迁移、配置） | ✅ 适用 |
| 想留下「谁、何时、用什么备份、改成了什么」的证据 | ✅ 适用 |
| 受内控/审计约束，变更必须留痕（国企、事业单位、大型企业常见） | ✅ 适用 |
| 已经在用 Yearning / Bytebase / Archery 做 SQL 审批 | ✅ 继续用；receipt 补它们建模不了的操作 |
| 想要 Web UI、多角色权限、自动审批流 | ❌ 不是这个项目 |
| 需要 PDF/OCR/实体名脱敏 | ❌ 不在范围内 |

## 为流程严格、重视审计的组织而设计

`receipt` 是按大型组织里**正式的变更控制流程**长的：变更先备好证据，执行前先校验证据，事后记录要经得起审计。

| 你的流程要求 | `receipt` 提供什么 | 留下了什么证据 |
|---|---|---|
| 执行前必须审批 | `--gate` + `--approved-by`；执行是单独的显式 `--execute` | 批准点与批准人写进回执与台账 |
| 没有备份不许改 | 主命令启动**之前**，备份文件必须存在且非空 | 回执里记录备份路径与 sha256 |
| 影响范围必须声明 | `--scope` 必填；未声明一律拒绝 | 回执与台账里记录范围档位 |
| “跑过了”不算完成 | `--verify` 必填；回读非 0 不闭环 | 回执里记录回读结论 |
| 事实不能被悄悄改掉 | 只追加 JSONL 事实源 + 哈希链 | `receipt integrity`、`--digest` 可供外部留档 |
| 每个数字都要能追溯 | 报告数字 → 事件 → 原始消息的溯源链 | `receipt trace` |
| 证据要能带出去 | 单文件 Markdown 回执，或导出 docx | 回执 / docx，可直接贴进工单或审计底稿 |
| 数据不能出内网 | 纯本地、不联网、零第三方依赖 | 核心层没有任何网络调用 |

诚实边界：它**不是**审批平台，也**不是**沙箱；它是产生证据的**执行层**，设计上与 Yearning/Bytebase、既有工单系统配合使用。

## 30 秒离线试跑

```bash
git clone https://github.com/wenchvnhao-creator/receipt.git
cd receipt
python3 cli.py demo      # 完整状态机，含四条拒绝路径
```

Python 3.8+，零第三方依赖，不需要联网。

## 快速开始：门住一条命令

```bash
python3 cli.py run \
  --intent "规范化示例数据" \
  --precheck "python3 examples/run/precheck.py data.json" --expect-hits 1 \
  --backup   "python3 examples/run/backup.py data.json /tmp/b.json" --backup-to /tmp/b.json \
  --verify   "python3 examples/run/verify.py data.json" \
  --rollback "按备份文件复制回去" --scope record-only \
  -- python3 examples/run/migrate.py data.json

# ✓ 干跑：已预检 + 已备份，未执行（默认；加 --execute 才真正执行）
# → 回执：receipts/T-20261209-001.md
```

需要批准时加 `--gate write --approved-by <姓名>`；否则停在「待执行」，什么都不执行。
加 `--ticket-id JIRA-123` 可关联外部工单：工单号会写进事实源、回执与台账。

## 检索证据

```bash
receipt search --term users --since 2026-12-01T00:00:00+08:00 --by ops
receipt search --ticket JIRA-123 --json
```

直接检索只追加的 JSONL（无索引）：关键词、执行人、工单号、事件类型、时间窗口。
不用再 grep 一堆 Markdown 就能回答「上个月谁动过这张表」。

## 你会拿到什么

每次运行写一份 `receipts/T-<日期>-<序号>.md`（标签来自 `config/`，默认中文口径）：

```markdown
| 项目 | 值 |
|---|---|
| 工单 | T-20261209-001 |
| 结论 | 成功闭环 |
| 影响范围 | 只改数据 |
| 预检命中 | 期望 1 / 实际 1 |
| 说明 | 已完成并闭环 |
```

同样的内容进入只追加的 JSONL 事实源，台账视图由它一条命令重新生成。

## 安装

```bash
# 30 秒确认装上了
pip install -e . && receipt --version

# 尚未发布到 PyPI（预留分发名 `receipt-kit`；发布后 `pip install receipt-kit`，命令仍是 receipt）：

# 老环境（setuptools < 61 / 无 wheel）：
python3 setup.py develop
```

也可以不安装：`python3 cli.py run ...` 与 `receipt run ...` 完全等价。

## 适配器：生成四件套

四个脚本全要自己写，是采用成本最高的一环。`receipt adapter` 用一条 WHERE 条件为
PostgreSQL / MySQL / SQLite 生成它们：

```bash
receipt adapter postgres \
  --table public.users \
  --where "status = 'pending'" \
  --after-where "status = 'migrated'" \
  --out adapters/users
```

会生成 `precheck.sql`、`backup.sql`、`verify.sql`、`precheck.sh`、`backup.sh`、`verify.sh`、
`rollback.md`，以及一份 README（里面是可直接复制修改的 `receipt run` 命令）。连接信息只走环境变量
（`RECEIPT_PG_DSN`、`RECEIPT_MYSQL_*`、`RECEIPT_SQLITE_DB`），不会写进仓库。
生成的是**模板**：WHERE 条件与期望行数需要你按实际变更核对。

## 审批前先出方案

审批人需要看到「到底会改什么」，而不是一串命令。`receipt plan` 只跑只读命令，生成一份 Markdown 方案：
命中数、样例数据、要执行的命令、回滚方案、审批检查清单。

```bash
receipt plan --intent "迁移用户表" \
  --precheck "bash adapters/users/precheck.sh" --expect-hits 2 \
  --preview "bash adapters/users/preview.sh" \
  --rollback "按备份 CSV 还原" --scope record-only \
  --out plan.md -- ./migrate.py
```

它不写事实源、不改数据；真正执行仍然走 `receipt run`。预检失败或命中数不符时，方案照样生成，
但会标记为**不可提交**并写明原因。

## 为什么不直接用现成的变更/工单系统？

审批平台（Jira、Yearning、Archery、Bytebase、自建审批机器人）管的是**申请**：谁提的、谁批的、什么时候执行。它们擅长这个，而且你大概率已经有一套。

receipt 做的是另一件事：**真正把变更跑完，并带证据回来**。它不是替代品，可以是你现有流程的最后一公里：

```
工单已批准 → receipt run --execute ...
          → 回执挂回工单（intent、台账引用）
```

工单系统给不了的三个性质：

1. **任何命令，不只 SQL**——文件迁移、配置修改、凭证替换、批量清理；
2. **开跑之前就拒绝**——闸门在命令执行前判定，不是等工单点完"完成"之后；
3. **一份可携带的产物**——命令、退出码、备份 sha256、回读结论、数字出处，能贴进工单，也能贴进事故复盘。

如果你已经有 Yearning/Bytebase 管 SQL，继续用。把 receipt 用在它们建模不了的操作上，或者当作挂回它们工单的执行记录。

## 四道门槛

| 阶段 | 门槛 | 不过会怎样 |
|---|---|---|
| 预检 | `--precheck` 退出码必须为 0；声明 `--expect-hits` 时，stdout 必须输出 `hits=N` 且与期望相等 | 中止，连备份都不做 |
| 备份 | `--backup-to` 指向的文件必须存在且非空 | 拒绝执行，主命令不启动 |
| 批准 | 有 `--gate` 就必须给 `--approved-by` | 停在待执行 |
| 回读 | `--verify` 必须给，且退出码为 0 | 不闭环，按回滚方案处理 |

再加两个约束：`--rollback` 必填（写进回执与台账）；命令**不经 shell**（管道/通配符不生效，要 shell 语义请显式 `bash -c`，回执里看得见）。

全文出现的两个词：**事实源**是一个只追加的 JSONL 文件——事实只写在这里；**视图**是从它生成的一切（台账、Markdown/文本/JSON 报告、docx）。改错靠追加事件，不是去改视图。

## 为什么不是「多写个备份脚本」

- 脚本靠自觉，receipt 靠机制：**证据不全就不启动主命令**，不是提示一下就继续；
- 执行历史进 append-only 事实源，每一步都能 `trace` 回事件；
- 回执与台账是同一份事实源的**视图**，不存在两版对不上。

## 可验证性：自带评测，不只是测试

```bash
python3 tools/eval.py                 # 26 个合成用例
# receipt 评测：26/26 通过｜漏拦 0｜误拦 0｜其它不符 0｜总耗时 ~2.7s
```

每个用例都声明**期望的退出码 + 最终状态**，跑的是真实 pipeline：

| 场景 | 期望 |
|---|---|
| 完整证据 | 0 / 已闭环 |
| 默认干跑 | 0 / 待执行（未执行） |
| 缺备份 / 缺回读 / 缺回滚 | 1 / 未进入下一步 |
| 预检失败 | 1 / 已登记（什么都不做） |
| 备份失败或产物为空 | 1 / 已预检 |
| 批准点未批准 | 1 / 待执行 |
| 执行失败 / 回读不一致 / 超时 | 3 / 已执行（不闭环） |
| 重复执行（数据已改过） | 1 / 已登记（预检拦下） |

有任一「漏拦 / 误拦 / 结果不符」即退出码 1——**数字可以自己复现**，语料全部合成，不连数据库。

## 第三方依赖

运行时**零第三方依赖**（Python 标准库）；仓库内不含任何第三方代码；示例与测试数据全部合成。

## 真实套路演练

`examples/address-change/` 用全合成数据把真实运维的**套路 A（地址字段修改）**跑了一遍：
两处地址（主档 + 关联快照）、三档范围、双保险 WHERE、解密回读、防呆预检、备份 CSV。
三档范围各是一条 `run` 命令，另附「重复执行被拒」与「回读不一致不闭环」两个失败演示。

```bash
python3 examples/address-change/seed.py /tmp/demo.db --force
# 然后照 examples/address-change/README.md 里的命令跑 A / B / C 三档
```

## 它也能做服务台账

同一套引擎把「聊天记录 → 工单 → 状态机 → 月报」也覆盖了：建档必须留原话、每步进入条件缺证据即拒绝、报告里每个数字能点回原始消息。
见下文「从聊天记录建档」「月报与溯源」。不用那部分也完全可以只把 receipt 当"危险操作保险"用。



```bash
bash quickstart.sh              # 全合成数据，产物落在临时目录
bash quickstart.sh ./demo-out   # 指定产物目录
```

依次跑：状态机演示（含四条拒绝路径）→ 聊天建单 → CSV 格式转换 → 月报（含数字出处）→
溯源 → 门禁自测 →（可选）全量测试。不需要网络，不需要安装依赖。

## 快速开始（10 分钟）

只需要 Python 3.8+，没有任何需要安装的依赖。

```bash
# 1. 看一遍完整链路：建档 → 预检 → 备份 → 待执行 → 待批准 → 执行 → 验证 → 入账 → 闭环
#    中途会故意触发四条拒绝路径，证明"缺证据就进不了下一步"
python3 cli.py demo

# 2. 开始用自己的数据
python3 cli.py new --kind data-change --source wechat \
  --text "您好，记录 A 的条目顺序错了，麻烦换一下（记录号 REC-0001）"

# 3. 按主链推进：每一步都要带证据（工单号以第 2 步打印出来的为准）
python3 cli.py advance --id T-20261209-001 --to precheck \
  --evidence "read_scope=select id,seq from record where ticket='REC-0001'" \
  --evidence expected_hits=2

# 4. 随时查看当前状态、证据与流转历史
python3 cli.py show --id T-20261209-001

# 5. 校验事实源完整性（行号连续性、时间戳格式、字段完整）
python3 cli.py integrity
```

`demo` 不需要任何参数，跑完会打印最终状态与事实源校验结果。

## 脱敏与自证干净（M1）

交付链路上有三道关，缺一不可：

```bash
# 1. 正向脱敏：证件号/手机号遮蔽，姓名按"精确名单"替换为 对象A、对象B…
python3 cli.py redact --in 群聊节选.md --out 群聊节选_脱敏.md --names names.txt
#   命令内部会立刻用源敏感集合回扫产物，命中不为 0 就退出码 1

# 2. 反向核查：独立于脱敏实现，用源敏感集合回扫产物（表格与正文分开数）
python3 cli.py verify --raw 群聊节选.md --product 月报.md --names names.txt

# 3. 交付前门禁：凭据/私钥/证件号/手机号/公网 IP 全扫，FAIL 即非零退出
python3 cli.py scan --path 交付物目录/
python3 cli.py scan --selftest     # 内置 19 条自测，正例与误报反例同等重要
```

`names.txt` 一行一个姓名，`#` 开头为注释。

**不重造脱敏**：本仓库自带的是"最小兜底"（证件号校验位、手机号、精确姓名名单），
够用且零依赖。PDF 红章、手写签名、Word 占位符这类深水区交给外部脱敏服务，
将来通过进程边界（MCP/HTTP）调用，不把它的代码并入本仓库——AGPL 组件尤其如此。

## 从聊天记录建档（M2）

```bash
# 1. 先看草稿，不落盘：类型、对象标识、原话、首响是否达标
python3 cli.py draft --in examples/chat/sample-chat.md
python3 cli.py draft --in examples/chat/sample-chat.md --json   # 便于管道与二次处理

# 2. 确认后建档到事实源（同一段聊天重复导入会自动跳过）
python3 cli.py ingest --in examples/chat/sample-chat.md --source wechat

# 3. 之后随时按原始时间戳重算首响与闭环，可逐条回原文核对
python3 cli.py sla --id T-20261209-001
```

三条纪律：

- **没有原话不建档**（宁缺勿造）；空消息、纯表情、只说"谢谢"的消息都会被跳过并写明原因。
- **我方发言不作为工单来源**；判不出类型且没有对象标识就跳过，不猜。
- 对象标识（记录号/工单号）由配置里的正则提取，取不到就留空，不臆造。

时间戳支持三种格式：ISO（`2026-12-09 10:02`）、中文日期（`2026年12月9日 10:05`）、
月-日（`12-09 10:20`，必须配 `--year`——缺年份的时间戳一律不接受）。

## 月报与溯源（M3）

```bash
# 1. 生成月报：每个数字都带算法与事件出处，产物自带「数字出处」附录
python3 cli.py report --month 2026-12 --out 月报.md

# 2. 同一份事实源，三种视图，数字只算一次（所以不可能两版对不上）
python3 cli.py report --format text
python3 cli.py report --format json

# 3. 把任一数字的出处展开到原始消息
python3 cli.py trace --seq 3
python3 cli.py trace --check     # 全量自检：每个事件都能回溯到工单与原始消息
```

- 指标表里的「出处」列是事件序号，附录逐条列出「事件 → 原始消息时间 → 原话摘录」。
- 原话摘录在进报告前先脱敏（证件号/手机号自动遮蔽；姓名需 `--names` 名单）。
- **生成后自动跑敏感门禁**：FAIL 就拒绝落盘、退出码 1——不会产出带敏感内容的"交付物"。

## 交付物：Markdown 与 docx（M4）

```bash
python3 cli.py report --month 2026-12 --out 月报.md
python3 cli.py report --month 2026-12 --format docx --out 月报.docx
```

docx 用标准库 `zipfile` 直接写 OOXML（`[Content_Types].xml` + `_rels/.rels` + `word/document.xml`），
不引 python-docx 之类的第三方依赖；内容与 Markdown 同源，数字必然一致（N8）。
写出前会从 docx 里抽回文字再跑一遍敏感门禁。

## 接入你自己的导出格式（M4）

```bash
python3 cli.py convert --in 导出的聊天.csv  --from csv   --out chat.md
python3 cli.py convert --in 导出的消息.jsonl --from jsonl --out chat.md
```

- CSV：表头至少三列，支持中英文列名（时间/time、说话人/speaker、内容/text）。
- JSONL：每行 `{"at": "...", "speaker": "...", "text": "..."}`，键名同样支持中文。
- 转换会解析并**补齐年份与时区**，产物自包含，后续 `draft` / `ingest` 不用再带 `--year`。

## 九态状态机

```
intake → precheck → backup → ready → executed → verified → ledgered → closed
                                    ↘ blocked（仅当存在未批准的批准点）
```

每个状态的进入条件（提炼自真实运维的纪律）：

| 状态 | 进入条件 |
|---|---|
| 已登记 `intake` | 有来源 + 原话 |
| 已预检 `precheck` | 有只读查询范围 + 期望命中数 |
| 已备份 `backup` | 备份文件已生成（**文件真的存在**） |
| 待执行 `ready` | 有变更方案 + 回滚方案 + **影响范围档位** |
| 已执行 `executed` | 有执行人 + 执行时间 + 备份仍在 |
| 已验证 `verified` | 有回读比对结论 |
| 已入账 `ledgered` | 台账引用非空 |
| 已闭环 `closed` | 处理结果在配置的结果枚举内 |
| 待批准 `blocked` | 仅当存在未批准的批准点 |

两条最值钱的纪律：

1. **影响范围未声明即为空，不许默认全改。**
2. **批准点非空时只能停在待批准，系统不自行推进**——批准也只是解除阻塞，推进仍要人再下一条命令。

## 换一个行业，核心代码零改动

所有业务词汇都在配置里：状态显示名、工单类型、来源渠道、处理结果、批准点、影响范围档位、阈值。

```bash
python3 cli.py config                               # 当前口径
python3 cli.py --config config/sample.cleaning.json config   # 家政保洁派工口径
```

`config/sample.cleaning.json` 是与 `default.zh-CN.json` 完全不同的一套词汇（接单/看现场/派工/回访/完工），
用同一份 `src/receipt_kit/core/` 跑同一条状态机——测试 `tests/test_config.py::ConfigSwapTests` 就在断言这件事。

## 事实源与安全

- 事实源是一个 JSONL 文件，**只追加**：没有 update、没有 delete。修正靠追加更正事件。
- **写锁**：同机多进程追加通过旁路锁文件串行化（POSIX fcntl / Windows msvcrt），默认最多等 10 秒，超时报错而不是交错写入。
- **哈希链**：每行带 `prev` 与 `h`，`integrity` 能发现被改动或删除的行（改一行、删一行都会报链断裂/哈希不符）。
- **外部锚点**：`receipt integrity --anchor <文件>` 把当前链尾哈希追加到仓库外的文件（另一台机器、工单、审计邮箱）；
  `--check-anchor <文件>` 在事实源与最后锚点不一致时报错——这是让「蓄意重写」变得可发现的方式。
  诚实边界：没有外部锚点，**防误改/误删，不防蓄意重写**（对手可以把整条链重算一遍）。
  对外举证时把 `receipt integrity --digest` 输出的链尾哈希与回执一起交给第三方留档。
- **每次写入前自动备份**，写入后校验"行数 = 写前 + 1"，不一致立即报错并给出备份路径。
- 时间戳一律带年份与时区（`2026-12-09T10:00:00+08:00`）；"月-日"格式会被直接拒绝——跨年统计出错的经典原因。
- 核心层不联网、不碰数据库、不引第三方包；`tests/test_purity.py` 用 AST 扫描 import 来保证这条不被悄悄破坏。
- 仓库内测试数据**全部合成**，不含任何真实个人信息；合成样本在 `tools/pii-allowlist.txt` 里显式登记。
- 发布前自检：`python3 tools/release_check.py . --deny-file <客户标识词表>`（词表放仓库外），FAIL 必须为 0。

## 诚实边界

这是一个本地、单用户的小工具。采用前请先知道它**不**做什么：

- **审批是留痕，不是认证。** `--approved-by` 是自由文本，谁都能填任意名字；审计若要求可信批准，
  必须由你们的身份系统或工单系统给出签名。
- **不是沙箱。** 它只按证据决定是否放行，不限制命令本身能做什么。
- **只说哈希链本身没有外部锚点。** 能发现误改误删，挡不住蓄意重写（对手可以重算整条链）；
  要防篡改需把链尾哈希交给外部日志留档。
- **命令不经 shell。** 管道、通配符、重定向都不生效；需要时显式 `bash -c`。
- **单文件、单用户。** 一份只追加 JSONL，没有团队视图、集中保留策略，目前也没有检索命令。
- **适配器是模板。** `receipt adapter` 会为 PostgreSQL/MySQL/SQLite 生成脚本，但仍需你自己核对；
  仓库本身不连任何数据库。
- **只有单向工单关联。** `--ticket-id` 会把工单号写进事实源与回执；状态还不会回流工单系统。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 业务规则拒绝（缺证据、跳步、批准点未过、备份缺失） |
| 2 | 配置或事实源错误（JSON 非法、文件损坏、路径不对） |
| 3 | 被包装的命令失败、回读不一致或超时 |

脚本与 CI 只看退出码，不看输出里的对勾。

## 目录结构

```
src/receipt_kit/          安装后唯一的顶级包（不再污染 core / report / runner 命名空间）
├── core/                 机制层：config / schema / store / gate / clock / errors
│                         以及 redact、verify、parser、classifier、sla、provenance
├── report/               产出层：scan（交付门禁）、render（Markdown/文本/JSON）、docx、ledger
├── runner/               执行层：run 四段编排 + 回执渲染（唯一允许 subprocess 的层）
├── adapters/             接入层：csv / jsonl 导出格式 → 统一聊天文本
├── cli.py                命令行实现
└── config/               随包配置（与仓库根 config/ 字节一致，测试保证）
cli.py                    零安装入口（3 行 shim，保留 `python3 cli.py ...` 用法）
config/                   口径配置：default.zh-CN.json、sample.cleaning.json、generic.zh-CN.json
tools/                    发布前自检（客户标识 + PII）、合成语料评测（eval.py）、MANIFEST 生成
tests/                    357 条测试，重点是"该拒绝时一定拒绝""该扫出来就一定扫出"
examples/                 合成示例（状态机、聊天记录、危险操作、地址修改演练）
quickstart.sh             一条命令跑通全链（无网络、无依赖）
```

## 当前进度

| 阶段 | 内容 | 状态 |
|---|---|---|
| M0 | 配置 + 状态机 + 事实源 + 批准点 + CLI | ✅ 已完成 |
| M1 | 脱敏 + 反向核查 + 交付前扫描 | ✅ 已完成（最小兜底后端） |
| M2 | 文本解析 + 类型判定 + 时间指标 | ✅ 已完成 |
| M3 | 溯源链 + 渲染 | ✅ 已完成（Markdown/文本/JSON） |
| M4 | 适配器 + 示例 + 文档 | ✅ 已完成 |
| M5 | 危险操作回执 `run` + 台账视图（原型） | ✅ 可运行 |

设计方案上**不重造多格式脱敏**：已有成熟方案（可逆占位符气闸）负责"内容出不出去"，
本项目只做它不做的两件事——**反向核查**（用源敏感集合回扫产物）与**过程留痕**。

M1 已落地的是"最小兜底"后端：证件号校验位、手机号、精确姓名名单。外部脱敏服务接入仍等 D-4 决策
（见 `docs/DECISIONS.md`），接的时候只走进程边界，不进源码树。

变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

[Apache-2.0](LICENSE)，全文与 Apache 官方发布文本逐字一致。

代码依据真实运维现场提炼的**机制**从零重写，不复制任何既有工程源码；
归属确认（职务作品 / 客户合同 IP 条款）仍是项目所有人的决定，见 [docs/DECISIONS.md](docs/DECISIONS.md)。
