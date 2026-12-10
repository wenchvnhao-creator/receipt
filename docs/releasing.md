# 发布步骤（GitHub 私有 → 公开 → PyPI）

> 当前状态：`receipt` 已推到 `github.com/wenchvnhao-creator/receipt`（私有），tag `v0.7.1`；PyPI 尚未发布。
> 分发名是 `receipt-kit`，命令仍是 `receipt`。

## 1. 建私有仓库并推送

方式 A：网页（不需要装工具）

1. 打开 https://github.com/new
2. Repository name: `receipt`；Visibility: **Private**；不要勾选 README/LICENSE/gitignore
3. 本地执行：

```bash
cd ~/receipt
git remote add origin git@github.com:wenchvnhao-creator/receipt.git
git push -u origin main --tags
```

方式 B：装 `gh` 后一条命令

```bash
brew install gh && gh auth login
cd ~/receipt
gh repo create receipt --private --source=. --remote=origin --push
git push origin --tags
```

## 1.5 推送前：检查提交信息与内容

```bash
python3 tools/check_history.py --deny-file ../release-deny.txt   # commit / tag 信息
python3 tools/release_check.py . --deny-file ../release-deny.txt # 文件内容 + PII
```

两条都必须 0 命中 / FAIL 0。**已公开仓库上旧的 commit 对象与 Actions 日志无法通过强推清除**：
推错了敏感信息，最彻底的做法是删除仓库并重建。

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

### 包名状态（2026-12-10 实测）

| 名字 | PyPI | npm |
|---|---|---|
| `receipt` | 已被占用（200） | 已被占用（200） |
| `receipt-kit` | 可用（404） | 可用（404） |

分发名已定为 `receipt-kit`，命令行仍是 `receipt`。

### 打包验收（发布前必跑）

```bash
python3 -m venv /tmp/pack-venv && /tmp/pack-venv/bin/pip install wheel
/tmp/pack-venv/bin/python setup.py bdist_wheel -d /tmp/dist
/tmp/pack-venv/bin/python setup.py sdist -d /tmp/dist

# wheel 顶层只能有 receipt_kit（不能有 core/report/runner/adapters）
python3 -c "import glob,zipfile; w=glob.glob('/tmp/dist/*.whl')[0]; print(sorted({n.split('/')[0] for n in zipfile.ZipFile(w).namelist()}))"

# sdist 必须包含配置，并能装进干净 venv 后正常跑
tar -tzf /tmp/dist/*.tar.gz | grep -c "receipt_kit/config/.*json"   # 应为 3
python3 -m venv /tmp/sdist-venv && /tmp/sdist-venv/bin/pip install /tmp/dist/*.tar.gz
/tmp/sdist-venv/bin/receipt --version && /tmp/sdist-venv/bin/receipt demo --dir /tmp/sdist-demo
```


## 5. 发布后自查

```bash
# 从远端重新 clone 到临时目录，验证不依赖本地残留
git clone git@github.com:wenchvnhao-creator/receipt.git /tmp/receipt-check
cd /tmp/receipt-check && bash quickstart.sh /tmp/receipt-demo
```

## 另一个仓库

`guardrail-kit` 同理，建议私有仓库名 `guardrail-kit`：

```bash
cd ~/guardrail-kit
git remote add origin git@github.com:wenchvnhao-creator/guardrail-kit.git
git push -u origin main --tags
```
