# 发布步骤（GitHub 私有 → 公开 → PyPI）

> 当前状态：本地已就绪（tag `v0.5.1`），**远程仓库尚未创建**。
> 分发名是 `receipt-kit`，命令仍是 `receipt`。

## 1. 建私有仓库并推送

方式 A：网页（不需要装工具）

1. 打开 https://github.com/new
2. Repository name: `receipt`；Visibility: **Private**；不要勾选 README/LICENSE/gitignore
3. 本地执行：

```bash
cd ~/Documents/receipt
git remote add origin git@github.com:wenchvnhao-creator/receipt.git
git push -u origin main --tags
```

方式 B：装 `gh` 后一条命令

```bash
brew install gh && gh auth login
cd ~/Documents/receipt
gh repo create receipt --private --source=. --remote=origin --push
git push origin --tags
```

## 2. 确认 CI 跑过

- 打开 `https://github.com/wenchvnhao-creator/receipt/actions`，应看到 `ci` workflow：
  Python 3.8 / 3.11 两个矩阵，跑测试 + 24 例评测 + 门禁自测 + demo。
- 私有仓库的 Actions 需要账号已启用 Actions；若没跑，点开 workflow 手动 `Run workflow`（需在 yml 里加 `workflow_dispatch:`，当前没有，可先 push 一次触发）。

## 3. 从私有转公开（确认后再做）

仓库 Settings → General → Danger Zone → Change visibility → Public。

## 4. 发 PyPI（可选）

```bash
python3 -m pip install --upgrade build twine
python3 -m build
python3 -m twine upload dist/*        # 需要 PyPI token；先占名再传
```

建议用 PyPI 的 **Trusted Publishing**（GitHub Actions OIDC）而不是长期 token；需要先在 PyPI 后台登记仓库与 workflow。

## 5. 发布后自查

```bash
# 从远端重新 clone 到临时目录，验证不依赖本地残留
git clone git@github.com:wenchvnhao-creator/receipt.git /tmp/receipt-check
cd /tmp/receipt-check && bash quickstart.sh /tmp/receipt-demo
```

## 另一个仓库

`guardrail-kit` 同理，建议私有仓库名 `guardrail-kit`：

```bash
cd ~/Documents/guardrail-kit
git remote add origin git@github.com:wenchvnhao-creator/guardrail-kit.git
git push -u origin main --tags
```
