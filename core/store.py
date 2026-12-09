"""C2 store：JSONL 事实源，只追加、写前备份、写后行数校验。

为什么不是 Markdown：既有工程四套台账并存、25 个报告脚本各生成一份，
根因是"没有单一事实源"。这里把事实源反转——JSONL 是源，Markdown/docx 只是视图。

必须修掉的三个既有缺陷：
1. 日期无年份 → 这里用 clock.require_iso 卡死，不带年份直接拒绝写入。
2. 列位硬索引 → 这里一行一个事件对象，按字段名取值，不存在列位问题。
3. 多卷手动合并 → 这里只有一份 append-only 文件，不产生"归档卷"。
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .clock import now_iso, require_iso
from .errors import StoreError


class StoreIntegrityError(StoreError):
    """写后校验失败。异常里必须带备份路径，否则无法回滚（G-06）。"""

    def __init__(self, message: str, backup_path: Optional[str] = None):
        self.backup_path = backup_path
        if backup_path:
            message = f"{message}；备份在 {backup_path}，可执行 rollback 恢复"
        super().__init__(message)


@dataclass
class AppendResult:
    backup_path: Optional[str]
    line_no: int
    event: Dict[str, Any]


class Store:
    """单个 JSONL 文件就是一个事实源。不提供 update / delete。"""

    def __init__(self, path: str):
        if not isinstance(path, str) or not path.strip():
            raise StoreError("事实源路径不能为空")
        self._path = os.path.abspath(path)

    @property
    def path(self) -> str:
        return self._path

    def exists(self) -> bool:
        return os.path.exists(self._path)

    # ── 读 ──────────────────────────────────────────────────
    def read_raw_lines(self) -> List[str]:
        if not self.exists():
            return []
        with open(self._path, "r", encoding="utf-8") as handle:
            return [line for line in handle.read().splitlines() if line.strip()]

    def read_events(self) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        for index, line in enumerate(self.read_raw_lines(), start=1):
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise StoreError(
                    f"事实源第 {index} 行不是合法 JSON：{exc.msg}（文件 {self._path}）"
                ) from exc
            if not isinstance(event, dict):
                raise StoreError(f"事实源第 {index} 行不是对象：{line[:80]}")
            events.append(event)
        return events

    # ── 写 ──────────────────────────────────────────────────
    def append(self, event: Dict[str, Any], at: Optional[str] = None) -> AppendResult:
        """追加一个事件。写前备份，写后校验行数 = 写前 + 1。"""
        if not isinstance(event, dict):
            raise StoreError("append 只接受事件对象")
        if "seq" in event or "v" in event:
            raise StoreError("seq/v 由 store 统一分配，调用方不得自行填写")

        before_lines = self.read_raw_lines()
        before = len(before_lines)
        self._ensure_parent_dir()

        # 写前备份（N7）：只有已有内容才需要备份，首次创建无内容可丢。
        backup_path = self._backup(at) if before else None

        payload: Dict[str, Any] = dict(event)
        payload["v"] = 1
        payload["seq"] = before + 1
        payload["at"] = at or payload.get("at") or now_iso()
        try:
            require_iso(payload["at"])
        except ValueError as exc:
            raise StoreError(
                f"拒绝写入：{exc}（旧台账的 \"月-日\" 不带年份格式在此一律不接受）"
            ) from exc

        line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with open(self._path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

        after = len(self.read_raw_lines())
        if after != before + 1:
            raise StoreIntegrityError(
                f"写后行数校验失败：写前 {before} 行，写后 {after} 行（应为 {before + 1}）",
                backup_path=backup_path,
            )
        try:
            written = json.loads(self.read_raw_lines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise StoreIntegrityError(
                f"写后回读失败：{exc}", backup_path=backup_path
            ) from exc
        if written.get("seq") != before + 1:
            raise StoreIntegrityError(
                f"写后 seq 不一致：期望 {before + 1}，实际 {written.get('seq')}",
                backup_path=backup_path,
            )
        return AppendResult(backup_path=backup_path, line_no=before + 1, event=payload)

    def _backup(self, at: Optional[str]) -> str:
        stamp = at or now_iso()
        try:
            require_iso(stamp)
        except ValueError:
            stamp = now_iso()
        safe = (
            stamp.replace("-", "")
            .replace(":", "")
            .replace("+", "p")
            .replace("/", "-")
            .replace(" ", "_")
        )
        target = f"{self._path}.{safe}.bak"
        counter = 1
        while os.path.exists(target):
            target = f"{self._path}.{safe}.{counter}.bak"
            counter += 1
        shutil.copyfile(self._path, target)
        return target

    # ── 校验与回滚 ──────────────────────────────────────────
    def integrity(self) -> List[str]:
        """返回问题清单；空列表表示事实源健康。"""
        problems: List[str] = []
        events = self.read_events()
        for index, event in enumerate(events, start=1):
            if event.get("seq") != index:
                problems.append(f"第 {index} 行 seq 不连续：期望 {index}，实际 {event.get('seq')!r}")
            if event.get("v") != 1:
                problems.append(f"第 {index} 行版本号异常：{event.get('v')!r}")
            timestamp = event.get("at")
            try:
                require_iso(timestamp)
            except ValueError as exc:
                problems.append(f"第 {index} 行时间戳不合规：{exc}")
            if not event.get("type"):
                problems.append(f"第 {index} 行缺少 type 字段")
        return problems

    def restore(self, backup_path: str) -> int:
        """回滚到某个备份。只接受 .bak 文件，避免误把事实源覆盖成别的东西。"""
        if not backup_path or not backup_path.endswith(".bak"):
            raise StoreError(f"只接受 .bak 备份文件，收到：{backup_path!r}")
        if not os.path.exists(backup_path):
            raise StoreError(f"备份文件不存在：{backup_path}")
        self._ensure_parent_dir()
        shutil.copyfile(backup_path, self._path)
        return len(self.read_raw_lines())

    def _ensure_parent_dir(self) -> None:
        parent = os.path.dirname(self._path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
