"""数据库适配器：为 PostgreSQL / MySQL / SQLite 生成「预检 / 备份 / 回读 / 回滚」四件套。

设计原则（为什么只生成脚本、不连库）：

1. **凭证不进仓库**：连接信息一律走环境变量，生成的脚本里不出现 DSN；
2. **SQL 放独立 .sql 文件**：脚本不拼 SQL 字符串，避免 WHERE 里的引号/`$` 被 shell 解释；
3. **预检必须输出 `hits=N`**：与 `receipt run --expect-hits` 的契约对齐；
4. **备份必须非空**：空备份会让 receipt 拒绝执行，脚本自己先失败；
5. **标识符白名单**：表名只接受 `[A-Za-z_][A-Za-z0-9_.$]*`，WHERE 由使用者负责正确性。

生成结果（一个目录）：

    README.md       用这批脚本跑 receipt run 的完整命令
    precheck.sql    只读计数（WHERE 命中行数）
    backup.sql      导出命中行的整行数据
    verify.sql      变更后回读计数（after_where）
    precheck.sh     预检入口：输出 hits=N
    backup.sh       备份入口：backup.sh OUT.csv
    verify.sh       回读入口：verify.sh EXPECTED_COUNT
    rollback.md     回滚说明（人工执行，receipt 不自动回滚）
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

DIALECTS = ("postgres", "mysql", "sqlite")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.$]*$")


class AdapterError(Exception):
    """适配器参数错误（表名非法、WHERE 为空等）。"""


@dataclass
class DbAdapterSpec:
    dialect: str
    table: str
    where: str
    after_where: str = ""
    out: str = ""
    name: str = ""
    expect_after: int = 0

    def resolved_name(self) -> str:
        if self.name:
            return self.name
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.table).strip("-").lower()
        return f"{self.dialect}-{slug or 'table'}"

    def resolved_out(self) -> str:
        return self.out or os.path.join(".receipt-adapters", self.resolved_name())


def validate(spec: DbAdapterSpec) -> None:
    if spec.dialect not in DIALECTS:
        raise AdapterError(f"不支持的方言：{spec.dialect}（可选：{'、'.join(DIALECTS)}）")
    if not _IDENT.match(spec.table or ""):
        raise AdapterError(
            f"表名不合法：{spec.table!r}；只允许字母/数字/_/.（可带 schema，如 public.users）"
        )
    if not (spec.where or "").strip():
        raise AdapterError("--where 不能为空：预检必须能数清命中行数")
    if ";" in (spec.where or "").rstrip().rstrip(";"):
        raise AdapterError("--where 里不要带分号（脚本会自行补 ;）")
    if spec.after_where and ";" in spec.after_where.rstrip().rstrip(";"):
        raise AdapterError("--after-where 里不要带分号")


def _where(spec: DbAdapterSpec, after: bool = False) -> str:
    clause = (spec.after_where if after and spec.after_where else spec.where).strip()
    return clause.rstrip(";")


def _count_sql(spec: DbAdapterSpec, after: bool = False) -> str:
    return f"SELECT count(*) FROM {spec.table} WHERE {_where(spec, after)};\n"


def _select_sql(spec: DbAdapterSpec) -> str:
    return f"SELECT * FROM {spec.table} WHERE {_where(spec)};\n"


PREVIEW_ROWS = 20


def _preview_sql(spec: DbAdapterSpec) -> str:
    return f"SELECT * FROM {spec.table} WHERE {_where(spec)} LIMIT {PREVIEW_ROWS};\n"


def _pg_env() -> str:
    return ': "${RECEIPT_PG_DSN:?请设置 RECEIPT_PG_DSN，例如 postgresql://user@host:5432/db}"'


def _mysql_env() -> str:
    return (
        ': "${RECEIPT_MYSQL_HOST:?请设置 RECEIPT_MYSQL_HOST}"\n'
        ': "${RECEIPT_MYSQL_USER:?请设置 RECEIPT_MYSQL_USER}"\n'
        ': "${RECEIPT_MYSQL_DATABASE:?请设置 RECEIPT_MYSQL_DATABASE}"\n'
        'mysql() { MYSQL_PWD="${RECEIPT_MYSQL_PWD:-}" command mysql '
        '--host="$RECEIPT_MYSQL_HOST" --user="$RECEIPT_MYSQL_USER" '
        '--database="$RECEIPT_MYSQL_DATABASE" "$@"; }'
    )


def _sqlite_env() -> str:
    return ': "${RECEIPT_SQLITE_DB:?请设置 RECEIPT_SQLITE_DB（SQLite 数据库文件路径）}"'


def _precheck_sh(spec: DbAdapterSpec) -> str:
    common = """#!/usr/bin/env bash
# 预检：统计 WHERE 命中行数，输出机器可读的 hits=N（receipt --expect-hits 会校验）
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"""
    if spec.dialect == "postgres":
        body = f"""{_pg_env()}
hits=$(psql "$RECEIPT_PG_DSN" -At -v ON_ERROR_STOP=1 -f "$HERE/precheck.sql")
"""
    elif spec.dialect == "mysql":
        body = f"""{_mysql_env()}
hits=$(mysql --batch --skip-column-names < "$HERE/precheck.sql")
"""
    else:
        body = f"""{_sqlite_env()}
hits=$(sqlite3 "$RECEIPT_SQLITE_DB" -noheader < "$HERE/precheck.sql")
"""
    return common + body + 'echo "hits=${hits}"\n'


def _backup_sh(spec: DbAdapterSpec) -> str:
    common = """#!/usr/bin/env bash
# 备份：导出命中行的整行数据；空备份直接失败（receipt 也会拒绝执行）
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?用法: ./backup.sh OUT.csv}"
"""
    if spec.dialect == "postgres":
        body = f"""{_pg_env()}
psql "$RECEIPT_PG_DSN" -v ON_ERROR_STOP=1 -f "$HERE/backup.sql" > "$out"
"""
    elif spec.dialect == "mysql":
        body = f"""{_mysql_env()}
mysql --batch < "$HERE/backup.sql" > "$out"
"""
    else:
        body = f"""{_sqlite_env()}
sqlite3 -header -csv "$RECEIPT_SQLITE_DB" < "$HERE/backup.sql" > "$out"
"""
    return common + body + '''test -s "$out" || { echo "备份文件为空：$out" >&2; exit 1; }
echo "backup ok: $out ($(wc -c < "$out" | tr -d ' ') bytes)"
'''


def _verify_sh(spec: DbAdapterSpec) -> str:
    common = """#!/usr/bin/env bash
# 回读：变更后按 after_where 重新计数，与期望值不一致即失败
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
expected="${1:?用法: ./verify.sh EXPECTED_COUNT}"
"""
    if spec.dialect == "postgres":
        body = f"""{_pg_env()}
actual=$(psql "$RECEIPT_PG_DSN" -At -v ON_ERROR_STOP=1 -f "$HERE/verify.sql")
"""
    elif spec.dialect == "mysql":
        body = f"""{_mysql_env()}
actual=$(mysql --batch --skip-column-names < "$HERE/verify.sql")
"""
    else:
        body = f"""{_sqlite_env()}
actual=$(sqlite3 "$RECEIPT_SQLITE_DB" -noheader < "$HERE/verify.sql")
"""
    return common + body + '''if [ "$actual" -ne "$expected" ]; then
  echo "verify failed: expected ${expected}, actual ${actual}" >&2
  exit 1
fi
echo "verify ok: ${actual} rows match"
'''


def _preview_sh(spec: DbAdapterSpec) -> str:
    common = """#!/usr/bin/env bash
# 影响预览：只读，打印前 20 行给审批人看（给 receipt plan --preview 用）
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"""
    if spec.dialect == "postgres":
        body = f"""{_pg_env()}
psql "$RECEIPT_PG_DSN" -v ON_ERROR_STOP=1 -f "$HERE/preview.sql"
"""
    elif spec.dialect == "mysql":
        body = f"""{_mysql_env()}
mysql --table < "$HERE/preview.sql"
"""
    else:
        body = f"""{_sqlite_env()}
sqlite3 -header -column "$RECEIPT_SQLITE_DB" < "$HERE/preview.sql"
"""
    return common + body


def _rollback_md(spec: DbAdapterSpec) -> str:
    return f"""# 回滚说明：{spec.dialect} / {spec.table}

回滚是**人工执行**的动作；receipt 只负责在缺少回滚方案时拒绝执行，不会自动回滚。

## 已知信息

- 变更前命中条件：`WHERE {_where(spec)}`
- 回读条件（变更后）：`WHERE {_where(spec, after=True)}`
- 变更前备份：`backup.sh` 导出的 CSV/TSV（整行数据，含主键）

## 回滚步骤（按你的主键调整）

1. 从备份里还原原值：
   - PostgreSQL：`\\copy tmp FROM '备份.csv' WITH (FORMAT csv, HEADER true)` 后用主键 `UPDATE ... FROM tmp`；
   - MySQL：`LOAD DATA LOCAL INFILE ... INTO TABLE ...` 后用主键 `UPDATE ... JOIN`；
   - SQLite：`.import --csv 备份.csv tmp` 后用主键 `UPDATE ... FROM tmp`。
2. 回滚后重跑本次变更前的预检命令，确认命中数回到原值；
3. 把回滚执行人与时间写进工单/回执；需要留痕时用 `receipt new/advance` 另建一张回滚工单。

> 注意：备份是在变更**之前**导出的；如果备份也被覆盖，回滚就失去依据——这是四道门槛里
> 「没有备份不执行」的意义。
"""


def _readme(spec: DbAdapterSpec) -> str:
    name = spec.resolved_name()
    out = spec.resolved_out()
    return f"""# {name}：数据库适配器（{spec.dialect}）

由 `receipt adapter {spec.dialect} --table {spec.table} --where "..."` 生成。
脚本只依赖数据库官方 CLI（`psql` / `mysql` / `sqlite3`），不引第三方库。

## 1. 设置连接（环境变量，不进仓库）

- PostgreSQL：`export RECEIPT_PG_DSN=postgresql://user@host:5432/db`
- MySQL：`export RECEIPT_MYSQL_HOST=... RECEIPT_MYSQL_USER=... RECEIPT_MYSQL_DATABASE=...`
  （密码用 `RECEIPT_MYSQL_PWD`，避免出现在命令行历史里）
- SQLite：`export RECEIPT_SQLITE_DB=/path/to/db.sqlite`

## 2. 先跑预检，拿到命中数

```bash
bash {out}/precheck.sh        # 输出形如 hits=2
```

## 3. 先生成审批方案（只读）

```bash
receipt plan --store data/receipts.jsonl \\
  --intent "（写清这次变更要做什么）" \\
  --precheck "bash {out}/precheck.sh" --expect-hits <上面 hits> \\
  --preview "bash {out}/preview.sh" \\
  --rollback "按 {out}/rollback.md 从备份 CSV 还原" \\
  --scope record-only --out plan.md \\
  -- <真正执行变更的命令>
```

## 4. 用 receipt 门住这次变更

```bash
receipt run --store data/receipts.jsonl \\
  --receipt-dir receipts --log-dir receipts/logs \\
  --intent "（写清这次变更要做什么）" \\
  --precheck "bash {out}/precheck.sh" --expect-hits <把上面 hits 填进来> \\
  --backup   "bash {out}/backup.sh" --backup-to "{out}/{name}-backup.csv" \\
  --verify   "bash {out}/verify.sh <变更后期望行数>" \\
  --rollback "按 {out}/rollback.md 从备份 CSV 还原" \\
  --scope record-only --by 你的名字 \\
  -- <真正执行变更的命令>
```

不加 `--execute` 是干跑（只预检+备份）；确认无误后加 `--execute` 才真正执行。

## 5. 文件说明

| 文件 | 作用 |
|---|---|
| `precheck.sql` / `precheck.sh` | 只读计数，输出 `hits=N` |
| `preview.sql` / `preview.sh` | 只读预览前 20 行（给审批人看） |
| `backup.sql` / `backup.sh` | 导出命中行整行数据；空备份即失败 |
| `verify.sql` / `verify.sh` | 变更后回读计数，不等于期望即失败 |
| `rollback.md` | 回滚说明（人工执行） |

> 生成的脚本是**模板**：WHERE、期望行数、回滚步骤都需要你按实际变更核对后再用。
"""


def render(spec: DbAdapterSpec) -> Dict[str, str]:
    """返回 {文件名: 内容}；不落盘，便于测试与预览。"""
    validate(spec)
    after_sql = _count_sql(spec, after=True) if spec.after_where else _count_sql(spec)
    files = {
        "README.md": _readme(spec),
        "precheck.sql": _count_sql(spec),
        "preview.sql": _preview_sql(spec),
        "backup.sql": _select_sql(spec),
        "verify.sql": after_sql,
        "precheck.sh": _precheck_sh(spec),
        "preview.sh": _preview_sh(spec),
        "backup.sh": _backup_sh(spec),
        "verify.sh": _verify_sh(spec),
        "rollback.md": _rollback_md(spec),
    }
    if spec.dialect == "postgres":
        files["backup.sql"] = (
            f"\\\\copy (SELECT * FROM {spec.table} WHERE {_where(spec)}) "
            "TO STDOUT WITH (FORMAT csv, HEADER true)\n"
        )
    return files


def write(spec: DbAdapterSpec) -> List[str]:
    """落盘并返回文件列表（相对路径）。"""
    files = render(spec)
    out = spec.resolved_out()
    os.makedirs(out, exist_ok=True)
    written: List[str] = []
    for name, content in files.items():
        path = os.path.join(out, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        if name.endswith(".sh"):
            os.chmod(path, 0o755)
        written.append(path)
    return written


def run_template(spec: DbAdapterSpec) -> str:
    """生成可直接复制修改的 receipt run 命令模板。"""
    name = spec.resolved_name()
    out = spec.resolved_out()
    return "\n".join(
        [
            f"receipt run --store data/receipts.jsonl --receipt-dir receipts --log-dir receipts/logs \\",
            f'  --intent "（写清这次变更要做什么）" \\',
            f'  --precheck "bash {out}/precheck.sh" --expect-hits <precheck 输出的 hits> \\',
            f'  --backup   "bash {out}/backup.sh" --backup-to "{out}/{name}-backup.csv" \\',
            f'  --verify   "bash {out}/verify.sh <变更后期望行数>" \\',
            f'  --rollback "按 {out}/rollback.md 从备份 CSV 还原" \\',
            f"  --scope record-only --by 你的名字 \\",
            f"  -- <真正执行变更的命令>",
        ]
    )
