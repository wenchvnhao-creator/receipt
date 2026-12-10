# 贡献指南

## 环境

只需要 Python 3.8+，**没有任何第三方依赖**。

```bash
python3 -m unittest discover -s tests -v    # 全量测试（当前 303 条）
python3 tools/eval.py                       # 评测：24 个用例，要求全过
python3 cli.py scan --selftest              # 交付门禁自测
```

## 改代码前

1. **拒绝路径优先**：这个项目的价值在「该拒绝时一定拒绝」。新增能力时，先想清楚它缺证据时应该拒绝什么，
   再用测试把拒绝固定下来。
2. **核心层保持纯净**：`src/receipt_kit/core/` 不得联网、不得起子进程、不得引入第三方包（`tests/test_purity.py` 会拦）。
   包是单一顶级 `receipt_kit`（src 布局）；不要再往 site-packages 里塞 `core`/`report` 这类通用包名。
   需要执行外部命令的代码放 `src/receipt_kit/runner/`。
3. **业务语义只进配置**：行业词汇、状态显示名、阈值、批准点都在 `config/`，`src/receipt_kit/core/` 里不写。
4. **测试数据必须合成**：不得提交真实姓名、证件号、手机号、客户系统细节。合成值登记进 `tools/pii-allowlist.txt`。

## 提交

- 一次提交只做一件事；提交信息用中文，首行写清「做了什么」，正文可写「为什么」。
- 提交信息与 tag 信息里不得出现客户/行业细节（包括「脱敏时去掉了哪些词」这类描述）。
  推送前跑 `python3 tools/check_history.py --deny-file <仓库外词表>`，必须 0 命中。
- 改了行为就同时改测试与 `CHANGELOG.md`。
- 文档改动请同时更新中英文 README（`README.md`（英文）/ `README.zh-CN.md`（中文））。
- 发布前跑三件事：全量测试、`tools/eval.py`、`tools/release_check.py`（词表在仓库外），三者都必须 0 失败。

## 新增一条评测用例

在 `tools/eval.py` 的 `make_cases()` 里加 `Case(...)`，声明**期望的退出码与最终状态**；
跑 `python3 tools/eval.py` 确认全过。用例应该覆盖真实会出错的边界，而不是重复已有场景。
