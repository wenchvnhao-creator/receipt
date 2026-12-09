"""C2 store：JSONL 事实源，只追加、写前备份、写后行数校验。

为什么不是 Markdown：既有工程四套台账并存、25 个报告脚本各生成一份，
根因是"没有单一事实源"。这里把事实源反转——JSONL 是源，Markdown/docx 只是视图。

必须修掉的三个既有缺陷：
1. 日期无年份 → 这里用 clock.require_iso 卡死，不带年份直接拒绝写入。
2. 列位硬索引 → 这里一行一个事件对象，按字段名取值，不存在列位问题。
3. 多卷手动合并 → 这里只有一份 append-only 文件，不产生"归档卷"。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .clock import now_iso, require_iso
from .errors import StoreError

try:  # POSIX
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore

try:  # Windows
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore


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


def _event_hash(event: Dict[str, Any]) -> str:
    """事件内容哈希：覆盖除 ``h`` 之外的全部字段（含 prev）。"""
    payload = {key: value for key, value in event.items() if key != "h"}
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Store:
    """单个 JSONL 文件就是一个事实源。不提供 update / delete。

    两条完整性保证：
    1. **写锁**：同机多进程追加通过旁路锁文件串行化（POSIX fcntl / Windows msvcrt），
       默认最多等 10 秒，超时即报错而不是交错写入。
    2. **哈希链**：每个事件带 ``prev``（上一行哈希）与 ``h``（本行哈希），
       任何一行被改动或删除都会让 ``integrity()`` 报"哈希不匹配/链断裂"。
    """

    def __init__(self, path: str, lock_timeout: float = 10.0):
        if not isinstance(path, str) or not path.strip():
            raise StoreError("事实源路径不能为空")
        self._path = os.path.abspath(path)
        self._lock_path = self._path + ".lock"
        self._lock_timeout = float(lock_timeout)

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
    @contextlib.contextmanager
    def _locked(self):
        """旁路锁文件上的排它锁；超时抛 StoreError。"""
        self._ensure_parent_dir()
        handle = open(self._lock_path, "a+", encoding="utf-8")
        acquired = False
        try:
            deadline = time.monotonic() + self._lock_timeout
            while True:
                try:
                    if fcntl is not None:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    elif msvcrt is not None:  # pragma: no cover - Windows
                        handle.seek(0)
                        if os.path.getsize(self._lock_path) == 0:
                            handle.write("\0")
                            handle.flush()
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    acquired = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise StoreError(
                            f"等待事实源写锁超时（{self._lock_timeout:.1f}s）：{self._lock_path}。"
                            "另一个进程正在写同一个文件；请串行执行或调大 lock_timeout。"
                        )
                    time.sleep(0.05)
            yield
        finally:
            if acquired:
                try:
                    if fcntl is not None:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    elif msvcrt is not None:  # pragma: no cover - Windows
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            handle.close()

    def append(self, event: Dict[str, Any], at: Optional[str] = None) -> AppendResult:
        """追加一个事件。先取写锁，写前备份，写后校验行数 = 写前 + 1。"""
        with self._locked():
            return self._append_locked(event, at)

    def _append_locked(self, event: Dict[str, Any], at: Optional[str] = None) -> AppendResult:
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

        # 哈希链：prev 指向上一条事件的 h；首条为 ""。
        previous_hash = ""
        if before:
            try:
                previous_hash = str(json.loads(before_lines[-1]).get("h") or "")
            except json.JSONDecodeError:
                previous_hash = ""
        payload["prev"] = previous_hash
        payload["h"] = _event_hash(payload)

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
        expected_prev = ""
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
            prev = event.get("prev")
            digest = event.get("h")
            if not isinstance(prev, str) or not isinstance(digest, str):
                problems.append(f"第 {index} 行缺少哈希链字段（prev/h），无法证明未被改动")
                continue
            if prev != expected_prev:
                problems.append(f"第 {index} 行哈希链断裂：prev 与上一行不一致（可能被删除或重排）")
            if _event_hash(event) != digest:
                problems.append(f"第 {index} 行内容与哈希不符（可能被改动）")
            expected_prev = digest
        return problems

    def restore(self, backup_path: str) -> int:
        """回滚到某个备份。只接受 .bak 文件，避免误把事实源覆盖成别的东西。"""
        if not backup_path or not backup_path.endswith(".bak"):
            raise StoreError(f"只接受 .bak 备份文件，收到：{backup_path!r}")
        if not os.path.exists(backup_path):
            raise StoreError(f"备份文件不存在：{backup_path}")
        with self._locked():
            shutil.copyfile(backup_path, self._path)
            return len(self.read_raw_lines())

    def _ensure_parent_dir(self) -> None:
        parent = os.path.dirname(self._path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
