"""runner：外部命令执行层（唯一允许起子进程的地方）。

分层理由：core/ 的纪律是「不联网、不起进程、只做纯计算」，用 AST 测试锁死。
但「给危险操作上保险」必须真的执行外部命令，所以单独开一层：
  - runner 可以 subprocess；
  - core 仍然禁止 subprocess；
  - runner 不 import report，只依赖 core。

安全边界：argv 直接执行，**不经过 shell**（管道/通配符/重定向不生效）。
需要 shell 语义时由使用者显式写 `bash -c "..."`，风险自担、且在回执里可见。
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

# 回执里展示的输出上限；完整输出在日志文件里
DISPLAY_LIMIT = 4000


class RunnerError(Exception):
    """执行层自身的错误（命令不存在、参数为空等）。"""


@dataclass(frozen=True)
class CommandResult:
    label: str
    argv: Tuple[str, ...]
    exit_code: int
    duration_ms: int
    timed_out: bool
    stdout_path: str
    stderr_path: str
    stdout_excerpt: str
    stderr_excerpt: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


_HITS_PATTERN = re.compile(r"^\s*hits\s*=\s*(\d+)\s*$", re.MULTILINE)


def read_hits(result: "CommandResult") -> Optional[int]:
    """从预检输出里读最后一处 `hits=N`（完整日志优先，回退到截断摘要）。"""
    text = ""
    path = getattr(result, "stdout_path", "") or ""
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            text = ""
    if not text:
        text = getattr(result, "stdout_excerpt", "") or ""
    matches = _HITS_PATTERN.findall(text)
    return int(matches[-1]) if matches else None


def _read_excerpt(path: str) -> str:
    if not path or not os.path.exists(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(DISPLAY_LIMIT)
    except OSError:
        return ""
    return text.strip()


def run_argv(
    argv: Sequence[str],
    label: str,
    cwd: Optional[str] = None,
    timeout: int = 600,
    log_dir: Optional[str] = None,
) -> CommandResult:
    """执行一个命令，输出落日志文件，返回结构化结果。超时按失败处理。"""
    args = [str(item) for item in argv]
    if not args or not args[0]:
        raise RunnerError(f"[{label}] 命令为空")
    if timeout <= 0:
        raise RunnerError(f"[{label}] 超时时间必须为正数")

    stdout_path = stderr_path = ""
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        stdout_path = os.path.join(log_dir, f"{label}.out.log")
        stderr_path = os.path.join(log_dir, f"{label}.err.log")

    started = time.monotonic()
    timed_out = False
    try:
        if log_dir:
            out_handle = open(stdout_path, "w", encoding="utf-8")
            err_handle = open(stderr_path, "w", encoding="utf-8")
        else:
            out_handle = subprocess.DEVNULL  # type: ignore[assignment]
            err_handle = subprocess.DEVNULL  # type: ignore[assignment]
        try:
            completed = subprocess.run(
                args,
                cwd=cwd,
                stdout=out_handle,
                stderr=err_handle,
                timeout=timeout,
                check=False,
            )
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = -9
        finally:
            if log_dir:
                out_handle.close()
                err_handle.close()
    except FileNotFoundError as exc:
        raise RunnerError(f"[{label}] 找不到可执行文件：{args[0]}（{exc}）") from exc
    except PermissionError as exc:
        raise RunnerError(f"[{label}] 没有执行权限：{args[0]}（{exc}）") from exc

    duration_ms = int((time.monotonic() - started) * 1000)
    return CommandResult(
        label=label,
        argv=tuple(args),
        exit_code=exit_code,
        duration_ms=duration_ms,
        timed_out=timed_out,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        stdout_excerpt=_read_excerpt(stdout_path),
        stderr_excerpt=_read_excerpt(stderr_path),
    )


def sha256_file(path: str) -> str:
    """备份文件的指纹，写进回执，用来证明「备份的是这一份」。"""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
