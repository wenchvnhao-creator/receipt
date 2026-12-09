"""统一异常：拒绝必须带"缺什么、怎么补"，不允许只返回失败（G-04）。"""

from __future__ import annotations

from typing import Iterable, List, Optional


class Refused(Exception):
    """一次操作被规则拒绝。reasons 是给人看的说明，逐条列出。"""

    def __init__(self, reasons: Iterable[str], action: str = "", hint: str = ""):
        self.reasons: List[str] = [item for item in reasons if item]
        if not self.reasons:
            self.reasons = ["拒绝执行：未给出原因（这是代码缺陷，请报告）"]
        self.action = action
        self.hint = hint
        head = f"{action}被拒绝" if action else "操作被拒绝"
        body = "；".join(self.reasons)
        message = f"{head}：{body}"
        if hint:
            message = f"{message}。{hint}"
        super().__init__(message)

    def to_dict(self):
        return {"refused": True, "action": self.action, "reasons": self.reasons, "hint": self.hint}


class StoreError(Exception):
    """事实源读写失败。"""


def missing_message(label: str, key: str) -> str:
    """N3/G-04 统一措辞：明确指出缺哪条证据，并给出字段键便于补录。"""
    return f"缺少证据：{label}（{key}）"
