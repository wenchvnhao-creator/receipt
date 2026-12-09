# 套路 A 演练：证书邮寄地址修改（全合成）

对应真实现场的 `docs/05 · 套路 A`：

| 现场做法 | 本演练 |
|---|---|
| 两处地址：主档 + 报名快照 | `examinee` / `examinee_registration` 两张表 |
| 三档范围，必须显式声明 | `record-and-snapshot` / `record-only` / `no-change` |
| 双保险 WHERE（主键 + 旧密文） | `WHERE id=? AND address=<旧址密文>` |
| 解密回读逐字段比对 | `verify.py` 打 ✔/❌，不一致退出 1 |
| 备份整行 CSV 是硬性交付物 | `backup.py` 导出两表整行 CSV，带 sha256 |
| 防呆预检：命中 0 行中止 | `precheck.py` 退出 2，receipt 拒绝执行 |

数据全部合成（地址是虚构地名、电话 `000-0000`），用 SQLite 模拟两表，用**可逆编码**模拟 AES 密文——只为演示「不能 LIKE、旧密文进 WHERE、必须解密回读」这三条纪律，不涉及真实加密。

## 准备演示库

```bash
python3 examples/address-change/seed.py /tmp/demo.db --force
```

## 三档范围（每档一条 receipt run）

```bash
DB=/tmp/demo.db

# ① 主档 + 快照（预检期望 2 行）
python3 cli.py run --store /tmp/r.jsonl --receipt-dir /tmp/rc --log-dir /tmp/logs \
  --intent "证书邮寄地址修改（套路A·主档+快照）" \
  --precheck "python3 examples/address-change/precheck.py $DB record-and-snapshot" --expect-hits 2 \
  --backup "python3 examples/address-change/backup.py $DB /tmp/备份_地址修改.csv" --backup-to /tmp/备份_地址修改.csv \
  --verify "python3 examples/address-change/verify.py $DB record-and-snapshot" \
  --rollback "按备份 CSV 的密文原值逐行改回" --scope record-and-snapshot --by ops01 \
  --execute -- python3 examples/address-change/migrate.py $DB record-and-snapshot --execute

# ② 只改主档，快照保持旧值（预检期望 1 行）
… --scope record-only --expect-hits 1 …

# ③ 不改数据（预检期望 0 行；migrate 直接返回，回读确认两表都是旧值）
… --scope no-change --expect-hits 0 …
```

## 两个失败演示

**重复执行被拒**：A 档跑完再跑一次，预检命中 0 行 → 退出 2 → receipt 记「预检未通过，未执行」，不会重复改。

**回读不一致不闭环**：只改主档，却用「主档+快照」的 verify 回读 → 退出 1 → receipt 记「回读未通过，未闭环」，状态停在已执行。

## 为什么值得跑一遍

这套演练把 receipt 的四道门槛和 docs/05 的六段式逐条对上：
预检（②）→ 备份（①）→ 预演/执行（④）→ 解密回读（⑤）→ 台账行（⑥）；
范围三档（①③）与批准点也在同一条命令里显式声明。
