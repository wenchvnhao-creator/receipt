# receipt

**English** | [中文](README.zh-CN.md)

![ci](https://github.com/wenchvnhao-creator/receipt/actions/workflows/ci.yml/badge.svg) ![license](https://img.shields.io/badge/license-Apache--2.0-blue) ![python](https://img.shields.io/badge/python-3.8%2B-brightgreen) ![deps](https://img.shields.io/badge/dependencies-0-brightgreen) ![eval](https://img.shields.io/badge/eval-26%2F26-brightgreen)

**A CLI that runs risky, one-off changes — SQL updates, migrations, config edits — behind four gates, and leaves a receipt behind.**

**Built for strict change control:** state-owned enterprises, public institutions and large organizations where a change
needs approval, a backup, verification and an audit trail.

> No backup, no execution. No verification, no completion.

`receipt run` wraps the command that changes data. You also give it the evidence: a read-only precheck with an
expected row count (`hits=N`), a backup, a read-back verification, and a rollback plan. If any piece is missing,
**the main command is not started**. Every run produces a Markdown receipt with the exact command, exit codes,
backup sha256, hit count and next steps — ready to attach to a ticket or an incident review. The agent-side companion is [guardrail-kit](https://github.com/wenchvnhao-creator/guardrail-kit):
block dangerous tool calls before an agent runs them.

![demo](docs/demo.gif)

<p align="center"><sub>Real output: refused → dry run → execute → ledger (10s). Uses the installed <code>receipt</code> command; <a href="docs/demo.png">static frame</a> if the GIF does not load.</sub></p>

## Should you use it?

| If you… | Then… |
|---|---|
| change production data by hand (SQL, scripts, migrations, config) | ✅ this is for you |
| want proof of what ran, when, by whom, with which backup | ✅ this is for you |
| are subject to internal control or audit and must keep change evidence | ✅ this is for you |
| already use Yearning / Bytebase / Archery for SQL approval | ✅ keep them; use receipt for what they cannot model |
| want a web UI, multi-user roles, automated approvals | ❌ not this project |
| need PDF/OCR/entity-name redaction | ❌ out of scope |

## Designed for strict-process organizations

`receipt` is shaped by the way formal change control actually works in large organizations — the change is prepared in
advance, evidence is checked before execution, and the record must survive an audit.

| What your process requires | What `receipt` provides | What is left behind |
|---|---|---|
| Approval before execution | `--gate` + `--approved-by`; execution is a separate explicit `--execute` step | gate and approver are recorded in the receipt and the ledger |
| A change must not run without a backup | the backup file must exist and be non-empty **before** the command starts | backup path and sha256 in the receipt |
| Scope must be declared, not implied | `--scope` is mandatory; unset means refused | scope tier in the receipt and the ledger |
| "It ran" is not completion | `--verify` is mandatory; a non-zero result does not close the ticket | verification result in the receipt |
| Nothing may be silently edited | append-only JSONL source plus a hash chain | `receipt integrity` and `--digest` for external evidence |
| Every number must be traceable | provenance from a report number to an event to the original message | `receipt trace` |
| Evidence must be portable | a single Markdown receipt, or a docx export | receipt / docx, attachable to a ticket or an audit finding |
| Data must not leave the intranet | local only, no network, zero third-party dependencies | the core layer makes no network calls |

Honest boundaries: this is **not** an approval platform and **not** a sandbox. It is the execution layer that produces
evidence, and it is designed to sit next to systems such as Yearning/Bytebase and your existing ticket queue.

## 30 seconds, offline

```bash
git clone https://github.com/wenchvnhao-creator/receipt.git
cd receipt
python3 cli.py demo      # full state machine, including four refusal paths
```

Python 3.8+, no third-party dependencies, no network.

## Quick start: gate one command

```bash
python3 cli.py run \
  --intent "normalize sample data" \
  --precheck "python3 examples/run/precheck.py data.json" --expect-hits 1 \
  --backup   "python3 examples/run/backup.py data.json /tmp/b.json" --backup-to /tmp/b.json \
  --verify   "python3 examples/run/verify.py data.json" \
  --rollback "copy the backup back" --scope record-only \
  -- python3 examples/run/migrate.py data.json

# ✓ dry run: prechecked + backed up, nothing executed (default; add --execute to run)
# → receipt: receipts/T-20261209-001.md
```

Add `--gate write --approved-by <name>` when the change needs approval; otherwise it stops at "ready" and
nothing is executed. Link the run to an external ticket with `--ticket-id JIRA-123`: the reference is written into
the fact source, the receipt and the ledger.

## Search the evidence

```bash
receipt search --term users --since 2026-12-01T00:00:00+08:00 --by ops
receipt search --ticket JIRA-123 --json
```

Searches the append-only JSONL directly (no index): free-text keyword, executor, ticket reference, event type and
time window. It answers "who touched this table last month" without grepping Markdown files.

## What you get

Every run writes `receipts/T-<date>-<seq>.md` (labels come from `config/`; the Chinese preset is the default):

```markdown
| 项目 | 值 |
|---|---|
| 工单 | T-20261209-001 |
| 结论 | 成功闭环 |
| 影响范围 | 只改数据 |
| 预检命中 | 期望 1 / 实际 1 |
| 说明 | 已完成并闭环 |
```

The same facts go into an append-only JSONL source, and the ledger view is regenerated from it with one command.
Need a browser-ready artifact for a ticket or an auditor? Export a self-contained single-file HTML view:

```bash
receipt show --store data/receipts.jsonl --id T-20261210-001 --html --out receipt.html
```

For CI / container / audit integration, see `action.yml` (GitHub Action), `Dockerfile`, and [docs/compliance-mapping.md](docs/compliance-mapping.md).

## Install

```bash
# 30-second install check
pip install -e . && receipt --version

# not on PyPI yet (the distribution name reserved for it is `receipt-kit`;
# once published: pip install receipt-kit, the command stays `receipt`):

# older environments (setuptools < 61 / no wheel):
python3 setup.py develop
```

No installation needed either: `python3 cli.py run ...` is equivalent to `receipt run ...`.

## Adapters: generate the four scripts

Writing precheck / backup / verify / rollback by hand is the main adoption cost. `receipt adapter` generates them for
PostgreSQL, MySQL and SQLite from one WHERE clause:

```bash
receipt adapter postgres \
  --table public.users \
  --where "status = 'pending'" \
  --after-where "status = 'migrated'" \
  --out adapters/users
```

It writes `precheck.sql`, `backup.sql`, `verify.sql`, `precheck.sh`, `backup.sh`, `verify.sh`, `rollback.md` and a
README containing the exact `receipt run` command. Credentials stay in environment variables
(`RECEIPT_PG_DSN`, `RECEIPT_MYSQL_*`, `RECEIPT_SQLITE_DB`); no connection string is written into the repo.
The generated scripts are templates: review the WHERE clause and expected counts before use.

## Agent workflow: local MCP (read-only / dry-run)

> **Agent prepares, human executes, receipt proves.**

`receipt mcp` starts a zero-dependency local MCP stdio server for Claude Code, Cursor, or any MCP client.
It exposes four tools (`receipt_plan`, `receipt_dry_run`, `receipt_search`, `receipt_integrity`) and **physically
disables `--execute` at the protocol layer** — the schema has no `execute` parameter, and passing it is rejected
with `-32602`.

```json
{ "mcpServers": { "receipt": { "command": "receipt", "args": ["mcp"] } } }
```

Combined with [guardrail-kit](https://github.com/wenchvnhao-creator/guardrail-kit): the guardrail blocks the agent
from running raw destructive commands and points it to `receipt_plan` / `receipt_dry_run`; a human reviews the
plan/receipt and runs `receipt run --execute`.

## Plan before approval

An approver needs to see *what will change*, not just a command string. `receipt plan` runs only read-only commands and
writes a Markdown plan: hit count, sample rows, the exact command, the rollback and a checklist.

```bash
receipt plan --intent "migrate users" \
  --precheck "bash adapters/users/precheck.sh" --expect-hits 2 \
  --preview "bash adapters/users/preview.sh" \
  --rollback "restore from backup CSV" --scope record-only \
  --out plan.md -- ./migrate.py
```

It never touches the fact source or the data; execution still goes through `receipt run`. If the precheck fails or the
hit count mismatches, the plan is written anyway — marked **not submittable**, with the reason.

## Why not just use an existing change/ticket system?

Approval platforms (Jira, Yearning, Archery, Bytebase, an in-house approval bot) manage the **request**: who asked,
who approved, when it runs. They are good at that, and you probably already have one.

`receipt` does a different job: it is the piece that actually runs the change and comes back with proof. It is not a
replacement — it can be the last mile of your existing process:

```
ticket approved → receipt run --execute ...
                → receipt is attached to the ticket (intent, ledger reference)
```

Three properties a ticket system does not give you:

1. **Any command, not just SQL** — file migrations, config changes, certificate rotation, bulk cleanup.
2. **Refuses before it starts** — the gate is evaluated before execution, not after the ticket is marked done.
3. **A portable artifact** — a Markdown receipt with the command, exit codes, backup sha256, verification result and
   provenance, ready to attach to the ticket or the incident review.

If you already use Yearning/Bytebase for SQL, keep them. Use `receipt` for the operations they cannot model, or as
the execution record attached to their ticket.

## The four gates

| Stage | Gate | If it fails |
|---|---|---|
| Precheck | `--precheck` must exit 0; with `--expect-hits`, stdout must print `hits=N` equal to the expected count | Abort — not even a backup is taken |
| Backup | `--backup-to` must exist and be non-empty | Refuse to execute; the command never starts |
| Approval | Any `--gate` requires `--approved-by` | Stop at "ready" |
| Verify | `--verify` is required and must exit 0 | Not closed; follow the rollback plan |

Two more constraints: `--rollback` is mandatory (it goes into the receipt and the ledger), and commands are
executed **without a shell** (pipes, globs and redirections do not work; ask for `bash -c` explicitly and it will be
visible in the receipt).

Two terms used throughout: the **source** is one append-only JSONL file — the only place facts are written; a
**view** is anything generated from it (the ledger, the Markdown/text/JSON report, the docx). Fixing a mistake means
appending an event, not editing a view.

## Why not just write another backup script?

- Scripts rely on discipline. `receipt` relies on mechanism: **the main command is not started at all** when evidence is missing.
- Execution history goes into an append-only source; every step can be expanded with `trace`.
- The receipt and the ledger are **views** of the same source, so two versions cannot disagree.

## Verifiable: a benchmark, not just tests

```bash
python3 tools/eval.py
# receipt eval: 26/26 passed | missed refusals 0 | false denials 0 | other mismatches 0
```

Every case declares the **expected exit code and final state**, and runs the real pipeline:

| Scenario | Expected |
|---|---|
| Complete evidence | 0 / closed |
| Default dry run | 0 / ready (nothing executed) |
| Missing backup / verify / rollback | 1 / stopped before the next state |
| Precheck fails | 1 / registered (nothing done) |
| Backup command fails or produces an empty file | 1 / prechecked |
| Gate without approval | 1 / ready |
| Execute fails / verify mismatches / timeout | 3 / executed (not closed) |
| Re-running an already-applied change | 1 / registered (precheck stops it) |

Any missed refusal, false denial or state mismatch exits 1. The corpus is fully synthetic, needs no database, and
you can reproduce the numbers yourself.

## Worked example: the address-change drill

`examples/address-change/` replays a real operations pattern with synthetic data: two tables (main record plus a
registration snapshot), three explicit scope tiers, double-insurance `WHERE` (primary key + old ciphertext),
post-change read-back, and a backup CSV.

```bash
python3 examples/address-change/seed.py /tmp/demo.db --force
# then follow examples/address-change/README.md for tiers A / B / C
```

## Beyond risky operations

The same append-only fact source and nine-state engine also cover a full service-ledger workflow: chat log ingestion,
reversible-check redaction, monthly reports (Markdown / dependency-free docx) and number-to-event provenance.
To keep this README focused on gating risky changes, those commands are documented in
[docs/service-ledger.md](docs/service-ledger.md) (all code and tests remain in the repository).

## The nine-state machine

```
intake → precheck → backup → ready → executed → verified → ledgered → closed
                                    ↘ blocked（only while approvals are pending）
```

| State | Entry condition |
|---|---|
| `intake` | source + verbatim original message |
| `precheck` | read-only scope + expected hit count |
| `backup` | the backup file really exists |
| `ready` | change plan + rollback plan + explicit scope tier |
| `executed` | executor + execution time + backup still present |
| `verified` | read-back comparison result |
| `ledgered` | ledger reference is not empty |
| `closed` | result is one of the configured values |
| `blocked` | only when approvals are pending |

The two most valuable rules:

1. **Scope unset means empty — never default to "change everything".**
2. **When approvals are pending, the only reachable state is `blocked`.** Approving removes the block; advancing
   still requires another explicit command from a human.

## One codebase, many domains

Every business word lives in config: state labels, ticket kinds, sources, results, approval points, scope tiers,
thresholds. The same `src/receipt_kit/core/` runs a completely different vocabulary:

```bash
python3 cli.py config
python3 cli.py --config config/sample.cleaning.json config
```

## Data and safety

- The source of truth is a single append-only JSONL file: no update, no delete. Corrections are appended events.
- **Write lock**: concurrent appends on the same machine are serialized through a sidecar lock file (POSIX fcntl / Windows msvcrt); default wait is 10s, then it fails rather than interleaving.
- **Hash chain**: every line carries `prev` and `h`; `integrity` detects changed or deleted lines (any edit or removal breaks the chain).
- **External anchoring**: `receipt integrity --anchor <file>` appends the current tail digest to a file you keep
  outside the repo (another host, a ticket, an audit mailbox); `--check-anchor <file>` fails if the source no longer
  matches the last anchored digest — that is how a deliberate rewrite becomes detectable.
  Honest limit: there is no external anchor — it protects against accidental edits and deletions, **not against a deliberate rewrite** (an adversary can recompute the whole chain).
  For external evidence, hand over the tail digest from `receipt integrity --digest` together with the receipt.
- Every write is backed up first; after writing, the line count must be `before + 1`, otherwise it fails with the
  backup path so you can roll back.
- Timestamps always carry a year and a timezone (`2026-12-09T10:00:00+08:00`); month-day formats are rejected —
  a classic cause of cross-year accounting errors.
- The core layer has no network access, no database, no third-party packages; `tests/test_purity.py` scans imports
  with AST so this cannot silently rot.
- All test data is synthetic; synthetic values are explicitly listed in `tools/pii-allowlist.txt`.
- Release check: `python3 tools/release_check.py . --deny-file <private-terms.txt>` (the term list lives outside
  the repo) must report zero failures.

## Honest boundaries

This is a small, local, single-user tool. Before adopting it, know what it does **not** do:

- **Approval is a record, not authentication.** `--approved-by` is free text; anyone can type any name. If an auditor
  needs verified approval, the sign-off must come from your identity provider or ticket system.
- **It is not a sandbox.** It gates execution on evidence; it does not restrict what the command can do.
- **The hash chain alone has no external anchor.** It detects accidental edits and deletions, not a deliberate rewrite
  (an adversary can recompute the whole chain). Hand the tail digest to an external log for real tamper evidence.
- **Commands run without a shell.** Pipes, globs and redirections do not work; use `bash -c` explicitly.
- **Single file, single user.** One append-only JSONL, no team view, no central retention policy, no index yet.
- **Adapters are templates.** `receipt adapter` generates PostgreSQL/MySQL/SQLite scripts, but you still review them;
  the repo ships no live database connection of its own.
- **One-way ticket link only.** `--ticket-id` records the reference in the fact source and the receipt; ticket
  status is not synced back yet.

## Machine-readable output

`run`, `plan` and `show` accept `--json`: stdout becomes strict JSON (parseable as a whole), while the
process exit code contract stays the same (`0/1/2/3`). This is what the agent-gateway consumes instead of
scraping terminal text.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | business rule refused (missing evidence, skipped state, pending approval, missing backup) |
| 2 | configuration or store error (invalid JSON, corrupt file, wrong path) |
| 3 | the wrapped command failed, verification mismatched, or it timed out |

Scripts and CI should read the exit code, not the checkmarks in the output.

## Layout

```
src/receipt_kit/          the only top-level package installed (no `core` / `report` namespace pollution)
├── core/                 mechanisms: config / schema / store / gate / clock / errors
│                         plus redact, verify, parser, classifier, sla, provenance
├── report/               outputs: scan (delivery gate), render (Markdown/text/JSON), docx, ledger
├── runner/               execution: the four-stage run pipeline + receipt rendering (only layer allowed to spawn processes)
├── adapters/             csv / jsonl exports → unified chat text
├── cli.py                CLI implementation
└── config/               packaged presets (byte-identical to repo-root config/, asserted by a test)
cli.py                    zero-install entry point (3-line shim; `python3 cli.py ...` still works)
config/                   presets: default.zh-CN.json, sample.cleaning.json, generic.zh-CN.json
tools/                    release check (private terms + PII), synthetic benchmark (eval.py), MANIFEST generator
tests/                    367 tests, focused on "refuse when you must" and "catch when you must"
examples/                 synthetic demos (state machine, chat logs, risky operation, address-change drill)
quickstart.sh             one command end-to-end, offline, no dependencies
```

## Status

| Milestone | Content | State |
|---|---|---|
| M0 | config + state machine + fact source + approval gate + CLI | done |
| M1 | redaction + reverse verification + delivery scan | done (minimal fallback backend) |
| M2 | text parsing + classification + time metrics | done |
| M3 | provenance + rendering | done (Markdown/text/JSON) |
| M4 | adapters + examples + docs | done |
| M5 | risky-operation `run` + ledger view | working prototype |

This project deliberately does **not** rebuild multi-format redaction: mature reversible-placeholder tools already
handle "does the content leave the machine". It focuses on what they do not — **reverse verification** (rescan the
product with the source sensitive set) and **process evidence** (receipts, ledger, provenance).

Documentation is Chinese-first; this English README is maintained alongside it.

See [CHANGELOG.md](CHANGELOG.md) for the change history.

## License

[Apache-2.0](LICENSE), matching the official Apache text verbatim.

The mechanisms were distilled from a real operations environment and rewritten from scratch; no client source code
was copied. Ownership review remains the project owner's decision — see [docs/DECISIONS.md](docs/DECISIONS.md).
