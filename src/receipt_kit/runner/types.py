"""runner 的公共类型：把「一次危险操作」拆成可记录的阶段与结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from receipt_kit.runner.exec import CommandResult

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_ENV = 2
EXIT_COMMAND = 3

CONCLUSION_LABELS = {
    "closed": "成功闭环",
    "verified": "已回读未入账",
    "executed": "已执行但未完成",
    "ready": "待批准，未执行",
    "backup": "干跑：已预检+备份，未执行",
    "intake": "被拒绝，未执行",
}


@dataclass
class RunSpec:
    intent: str
    command: Sequence[str]
    rollback: str
    scope: str
    kind: str = "change"
    source: str = "cli"
    ticket_ref: str = ""
    precheck: Optional[Sequence[str]] = None
    expect_hits: Optional[int] = None
    backup_command: Optional[Sequence[str]] = None
    backup_to: Optional[str] = None
    verify_command: Optional[Sequence[str]] = None
    gates: Sequence[str] = ()
    approved_by: str = ""
    by: str = ""
    timeout: int = 600
    cwd: Optional[str] = None
    execute: bool = False
    receipt_dir: str = "receipts"
    log_dir: str = "receipts/logs"


@dataclass
class Stage:
    key: str
    label: str
    result: Optional[CommandResult] = None
    skipped: bool = False
    note: str = ""


@dataclass
class RunOutcome:
    ticket_id: str
    status: str
    exit_code: int
    message: str
    receipt_path: str
    stages: List[Stage] = field(default_factory=list)
    backup_sha256: str = ""
    backup_size: int = 0
    started_at: str = ""
    finished_at: str = ""
    events_written: int = 0
    conclusion_label: str = ""
    expected_hits: Optional[int] = None
    observed_hits: Optional[int] = None

    @property
    def conclusion(self) -> str:
        return self.conclusion_label or CONCLUSION_LABELS.get(self.status, self.status)
