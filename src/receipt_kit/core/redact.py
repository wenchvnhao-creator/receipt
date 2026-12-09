"""C4 redact：脱敏后端（M1）。

设计口径（继承既有工程的两条教训）：
1. **禁止宽泛正则替换姓名**——曾把"考生编排协调"误删成"考生排协调"。
   这里只按**精确名单**逐个替换，不做"考生+任意字"这类模式。
2. **不留占位字样**——默认策略是"遮蔽/改名"，不是往正文里塞"（证件号略）"。

可插拔后端：本模块自带的是"最小兜底"（证件号校验位 / 手机号 / 精确姓名名单），
够用且零依赖。更深的脱敏（PDF 红章、手写签名、Word 占位符）不在这里重造——
M1 之后接外部脱敏服务时，仍通过进程边界调用，不把它的代码并入本仓库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .errors import Refused

# ── 识别规则 ────────────────────────────────────────────────
# 证件号：18 位，6 位地区 + 8 位生日 + 3 位顺序 + 1 位校验。
# 前后必须是"非字母数字"，否则会被嵌在哈希/文件名里误判。
ID_RE = re.compile(
    r"(?<![0-9A-Za-z])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?![0-9A-Za-z])"
)
# 手机号：1[3-9] 开头 11 位；同样要求边界，避免把 git 哈希里的数字串当手机号。
PHONE_RE = re.compile(r"(?<![0-9A-Za-z])(1[3-9]\d{9})(?![0-9A-Za-z])")

_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_CHECK_CODES = "10X98765432"

STRATEGIES = ("mask", "remove", "label")
DEFAULT_STRATEGIES = {"id_card": "mask", "phone": "mask", "name": "label"}
DEFAULT_NAME_LABEL_TEMPLATE = "对象{n}"

_MASKERS = {
    "id_card": lambda value: value[:6] + "*" * 8 + value[-4:],
    "phone": lambda value: value[:3] + "****" + value[-4:],
}


class RedactError(Exception):
    """脱敏失败。拒绝必须说明原因（G-04）。"""


def is_valid_id_card(value: str) -> bool:
    """校验位 + 生日合理性。用来区分"真证件号"与"准考证号"这类 18 位数字。"""
    if not isinstance(value, str):
        return False
    candidate = value.strip().upper()
    if len(candidate) != 18 or not candidate[:17].isdigit():
        return False
    if candidate[17] not in "0123456789X":
        return False
    birthday = candidate[6:14]
    try:
        year, month, day = int(birthday[:4]), int(birthday[4:6]), int(birthday[6:8])
        date(year, month, day)
    except ValueError:
        return False
    if not 1900 <= year <= 2100:
        return False
    total = sum(int(digit) * weight for digit, weight in zip(candidate[:17], _WEIGHTS))
    return _CHECK_CODES[total % 11] == candidate[17]


def find_id_cards(text: str) -> List[Tuple[int, int, str]]:
    return [
        (match.start(), match.end(), match.group(1).upper())
        for match in ID_RE.finditer(text)
        if is_valid_id_card(match.group(1))
    ]


def find_phones(text: str) -> List[Tuple[int, int, str]]:
    return [(match.start(), match.end(), match.group(1)) for match in PHONE_RE.finditer(text)]


def mask_value(kind: str, value: str) -> str:
    masker = _MASKERS.get(kind)
    if masker is None:
        return "*" * len(value)
    return masker(value)


# ── 源敏感集合（正向脱敏与反向核查共用同一份定义）──────────
@dataclass
class SensitiveSet:
    values: Dict[str, List[str]] = field(default_factory=dict)

    def add(self, kind: str, value: str) -> None:
        bucket = self.values.setdefault(kind, [])
        if value not in bucket:
            bucket.append(value)

    def extend(self, kind: str, items: Iterable[str]) -> None:
        for item in items:
            self.add(kind, item)

    def all_values(self) -> List[str]:
        out: List[str] = []
        for items in self.values.values():
            for item in items:
                if item not in out:
                    out.append(item)
        return out

    def count(self) -> int:
        return sum(len(items) for items in self.values.values())

    def summary(self) -> Dict[str, int]:
        return {kind: len(items) for kind, items in self.values.items() if items}


def validate_names(names: Sequence[str]) -> List[str]:
    """姓名名单必须显式枚举；单字姓名过于危险（会误伤短语），直接拒绝。"""
    cleaned: List[str] = []
    for raw in names:
        name = (raw or "").strip()
        if not name:
            continue
        if name in cleaned:
            continue
        if len(name) < 2:
            raise RedactError(
                f"姓名名单里的 {name!r} 只有 1 个字：单字替换会误伤正常短语，"
                "请只列完整姓名（这是「禁止宽泛正则替换姓名」的延伸）"
            )
        cleaned.append(name)
    return cleaned


def collect_sensitive(raw_text: str, names: Sequence[str] = ()) -> SensitiveSet:
    """从源材料里取出敏感集合：证件号、手机号、以及显式给出的姓名名单。"""
    found = SensitiveSet()
    found.extend("id_card", [value for _, _, value in find_id_cards(raw_text)])
    found.extend("phone", [value for _, _, value in find_phones(raw_text)])
    for name in validate_names(list(names)):
        if name in raw_text:
            found.add("name", name)
    return found


# ── 正向脱敏 ────────────────────────────────────────────────
@dataclass
class RedactResult:
    text: str
    hits: Dict[str, int]
    mapping: Dict[str, str] = field(default_factory=dict)  # 标签 → 原值，仅内存，不落盘
    strategies: Dict[str, str] = field(default_factory=dict)

    def summary(self) -> Dict[str, int]:
        return {kind: count for kind, count in self.hits.items() if count}


def _label_for(index: int) -> str:
    """0 → A，25 → Z，26 → AA。"""
    letters = ""
    value = index
    while True:
        letters = chr(ord("A") + value % 26) + letters
        value = value // 26 - 1
        if value < 0:
            return letters


def _candidates(
    text: str,
    names: Sequence[str],
    strategies: Mapping[str, str],
    label_template: str,
) -> List[Tuple[int, int, str, str]]:
    candidates: List[Tuple[int, int, str, str]] = []
    if strategies.get("id_card", "mask") != "label":
        for start, end, value in find_id_cards(text):
            candidates.append((start, end, "id_card", value))
    if strategies.get("phone", "mask") != "label":
        for start, end, value in find_phones(text):
            candidates.append((start, end, "phone", value))
    if strategies.get("name", "label") != "skip":
        for name in names:
            for match in re.finditer(re.escape(name), text):
                candidates.append((match.start(), match.end(), "name", name))
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    return candidates


def _replacement(kind: str, value: str, strategies: Mapping[str, str], labels: Dict[str, str], label_template: str) -> str:
    strategy = strategies.get(kind, "mask")
    if strategy == "remove":
        return ""
    if kind == "name" or strategy == "label":
        if value not in labels:
            labels[value] = label_template.format(n=_label_for(len(labels)))
        return labels[value]
    return mask_value(kind, value)


def redact_text(
    text: str,
    names: Sequence[str] = (),
    strategies: Optional[Mapping[str, str]] = None,
    name_label_template: str = DEFAULT_NAME_LABEL_TEMPLATE,
) -> RedactResult:
    """正向脱敏。返回脱敏文本与命中统计；命中为 0 时文本原样返回。"""
    if not isinstance(text, str):
        raise RedactError("脱敏只接受文本")
    chosen = dict(DEFAULT_STRATEGIES)
    if strategies:
        for kind, strategy in strategies.items():
            if kind not in DEFAULT_STRATEGIES:
                raise RedactError(f"未知的脱敏对象类型：{kind!r}；可用：{', '.join(DEFAULT_STRATEGIES)}")
            allowed = ("mask", "remove") if kind in ("id_card", "phone") else ("label", "remove", "mask")
            if strategy not in allowed:
                raise RedactError(
                    f"{kind} 不支持策略 {strategy!r}；可用：{', '.join(allowed)}"
                )
            chosen[kind] = strategy
    if "{n}" not in name_label_template:
        raise RedactError("姓名标签模板必须包含 {n} 占位，例如 对象{n}")

    clean_names = validate_names(list(names))
    hits: Dict[str, int] = {}
    labels: Dict[str, str] = {}
    pieces: List[str] = []
    cursor = 0
    for start, end, kind, value in _candidates(text, clean_names, chosen, name_label_template):
        if start < cursor:
            continue  # 已被更长的匹配覆盖
        pieces.append(text[cursor:start])
        pieces.append(_replacement(kind, value, chosen, labels, name_label_template))
        cursor = end
        hits[kind] = hits.get(kind, 0) + 1
    pieces.append(text[cursor:])
    redacted = "".join(pieces)

    # 自证：脱敏后的文本不得再含合法证件号/手机号
    leftover_ids = [value for _, _, value in find_id_cards(redacted)]
    leftover_phones = [value for _, _, value in find_phones(redacted)]
    if leftover_ids or leftover_phones:
        raise RedactError(
            f"脱敏后仍有残留（证件号 {len(leftover_ids)} 个、手机号 {len(leftover_phones)} 个），"
            "说明规则有缺口，已中止输出"
        )
    return RedactResult(
        text=redacted,
        hits=hits,
        mapping=labels,
        strategies=chosen,
    )


def strategy_options() -> Dict[str, Sequence[str]]:
    return {kind: STRATEGIES for kind in DEFAULT_STRATEGIES}


def require_no_refusal(reasons: Sequence[str], action: str) -> None:
    """把脱敏前置校验失败统一成 Refused，便于 CLI 走同一条退出码通道。"""
    if reasons:
        raise Refused(reasons, action=action)
