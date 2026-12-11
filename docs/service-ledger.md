# 服务台账、聊天建档、脱敏与月报（扩展能力）

[← 返回主 README（中文）](../README.zh-CN.md) | [English README](../README.md)

`receipt` 的主入口是**危险操作回执**（`adapter` → `plan` → `run` → `receipt` → `search`）。
同一套只追加事实源与九态状态机，也完整支持「聊天记录 → 工单 → 脱敏自证 → 月报（Markdown/docx）→ 溯源」这套服务台账链路。
为了保持主 README 聚焦，这部分详细用法收纳于此；所有功能与测试均在仓库内完整保留。

---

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
