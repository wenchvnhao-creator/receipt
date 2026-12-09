# servicetrail

> 把散落的服务过程，变成**有状态、有证据、可溯源、可脱敏**的服务记录。

一线服务型运维的日常是：**服务发生在聊天工具里，验收发生在文档里，中间全靠人手工搬运。**
servicetrail 针对的是这段断裂——不是再造一个工单系统，也不是再写一个报告生成器，而是给"服务过程"建一条**只追加的证据链**。

```
聊天/邮件/电话  →  工单对象  →  九态状态机（每步带证据）  →  台账  →  报告（每个数字带出处）
```

## 它解决什么

| 断裂 | 现状 | servicetrail 的做法 |
|---|---|---|
| 记录断裂 | 服务过程沉在群聊里 | 建档必须留**原话**，没原话不建档（宁缺勿造） |
| 证据断裂 | 变更动作与证据分散 | 进入下一步必须**补齐证据**，缺一条就拒绝并说明缺哪条 |
| 交付断裂 | 报告数字靠人工汇总 | JSONL 单一事实源，报告只是**视图** |

## 不是什么

- 不是工单系统：不做分派、流转审批链、超时升级。
- 不是报告生成器：渲染只是视图，事实源只有一份 JSONL。
- 不是 AI 周报：核心层零 LLM、零网络、零第三方依赖。
- 不连你的生产库：它只处理记录，不执行变更。

## 危险操作回执（run）

给危险脚本上保险：**没有备份不执行，没有回读不算完成**，跑完给你一张带出处的回执。

```bash
# 默认干跑：只预检 + 备份，不执行
python3 cli.py run \
  --intent "规范化示例数据" \
  --precheck "python3 examples/run/precheck.py /tmp/data.json" --expect-hits 1 \
  --backup   "python3 examples/run/backup.py /tmp/data.json /tmp/backup.json" \
  --backup-to /tmp/backup.json \
  --verify   "python3 examples/run/verify.py /tmp/data.json" \
  --rollback "按备份文件复制回去" \
  --scope record-only \
  -- python3 examples/run/migrate.py /tmp/data.json

# 确认无误后再真正执行（有批准点就必须给批准人）
… --gate write --approved-by "王工" --execute

# 台账是事实源的视图，随时整表重生成
python3 cli.py ledger --store data/receipts.jsonl --out 台账.md
```

- **四道门槛**：预检通过 → 备份存在且非空 → 有回滚方案 → 有回读命令；缺一条直接拒绝，什么都不做。
- **产物**：`receipts/<工单号>.md`（执行链、证据、sha256、台账行、数字出处）。
- **退出码**：0 成功 / 1 证据不全或被拒 / 2 环境错误 / 3 命令失败或回读不一致。
- **不经 shell**：按参数直接执行，管道与通配符不生效；要 shell 语义请显式 `bash -c`，且能在回执里看见。
- **分层**：执行能力只在 `runner/` 一层；`core/` 仍禁止子进程（AST 测试断言）。

## 一条命令跑通全链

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
  --text "老师好，考生 A 的视频顺序错了，麻烦换一下（准考证 KS-0001）"

# 3. 按主链推进：每一步都要带证据（工单号以第 2 步打印出来的为准）
python3 cli.py advance --id T-20261209-001 --to precheck \
  --evidence "read_scope=select id,seq from video where ticket='KS-0001'" \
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
- 对象标识（准考证号/工单号）由配置里的正则提取，取不到就留空，不臆造。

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

每个状态的进入条件（原样继承自真实运维现场的纪律）：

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
用同一份 `core/` 跑同一条状态机——测试 `tests/test_config.py::ConfigSwapTests` 就在断言这件事。

## 事实源与安全

- 事实源是一个 JSONL 文件，**只追加**：没有 update、没有 delete。修正靠追加更正事件。
- **每次写入前自动备份**，写入后校验"行数 = 写前 + 1"，不一致立即报错并给出备份路径。
- 时间戳一律带年份与时区（`2026-12-09T10:00:00+08:00`）；"月-日"格式会被直接拒绝——跨年统计出错的经典原因。
- 核心层不联网、不碰数据库、不引第三方包；`tests/test_purity.py` 用 AST 扫描 import 来保证这条不被悄悄破坏。
- 仓库内测试数据**全部合成**，不含任何真实个人信息。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 1 | 业务规则拒绝（缺证据、跳步、批准点未过、备份缺失） |
| 2 | 配置或事实源错误（JSON 非法、文件损坏、路径不对） |

脚本与 CI 只看退出码，不看输出里的对勾。

## 目录结构

```
runner/         执行层：run（预检→备份→执行→回读）+ 回执渲染（唯一允许 subprocess 的层）
core/           机制层：config / schema / store / gate / clock / errors
                M1 新增 redact（脱敏后端）、verify（反向核查）
                M2 新增 parser（聊天解析）、classifier（类型判定）、sla（时间指标）
                M3 新增 provenance（数字 → 事件 → 原始消息）
report/         产出层：scan（交付前门禁）、render（Markdown/文本/JSON）、docx（OOXML）、ledger（台账视图）
adapters/       接入层：csv / jsonl 导出格式 → 统一聊天文本
cli.py          命令行入口：demo/new/advance/approve/show/list/integrity/rollback/redact/verify/scan
config/         口径配置：default.zh-CN.json、sample.cleaning.json、generic.zh-CN.json（run 默认）
tests/          283 条测试，重点是"该拒绝时一定拒绝""该扫出来就一定扫出来"
examples/demo/  demo 生成的沙箱（可随时删除）
examples/chat/  合成聊天样例（draft/ingest/convert 可直接用）
examples/run/   合成危险操作示例（预检/备份/迁移/回读）
quickstart.sh   一条命令跑通全链（无网络、无依赖）
docs/           决策记录、M0/M1 验收对照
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

## 许可证

[Apache-2.0](LICENSE)，全文与 Apache 官方发布文本逐字一致。

代码依据真实运维现场提炼的**机制**从零重写，不复制任何既有工程源码；
归属确认（职务作品 / 客户合同 IP 条款）仍是项目所有人的决定，见 [docs/DECISIONS.md](docs/DECISIONS.md)。
