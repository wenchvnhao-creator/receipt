"""C5 verify：反向核查（M1）。

为什么必须有这一层：只靠正向正则会漏。说明段、口径段这类正文最容易藏残留，
只扫表格会得出"0 命中"的假结论——所以表格与正文分别扫，且用**源敏感集合**回扫，
不用脱敏工具自己的结论自证。

口径：命中必须为 0。任何命中都要能定位到行号与区域，方便人去看。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from .redact import SensitiveSet, collect_sensitive, mask_value

TABLE_PREFIXES = ("|", "｜")
KIND_LABELS = {"id_card": "证件号", "phone": "手机号", "name": "姓名"}


@dataclass(frozen=True)
class Hit:
    kind: str
    masked: str
    line: int
    region: str
    preview: str = ""

    def describe(self) -> str:
        label = KIND_LABELS.get(self.kind, self.kind)
        where = f"第 {self.line} 行" + (f"（{self.region}）" if self.region else "")
        return f"{label} {self.masked} 出现在 {where}"


def _normalize(value: str) -> str:
    return re.sub(r"\s+", "", value)


def iter_lines(text: str) -> Iterable[Tuple[str, int, str]]:
    """按行产出 (区域, 行号, 原文)。区域只有"表格"与"正文"两种。"""
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.lstrip()
        region = "表格" if stripped.startswith(TABLE_PREFIXES) else "正文"
        yield region, number, raw


def _kind_map(sensitive: Union[SensitiveSet, Sequence[str], Mapping[str, str]]) -> Dict[str, str]:
    if isinstance(sensitive, SensitiveSet):
        mapping: Dict[str, str] = {}
        for kind, values in sensitive.values.items():
            for value in values:
                mapping[value] = kind
        return mapping
    if isinstance(sensitive, Mapping):
        return {str(value): str(kind) for value, kind in sensitive.items()}
    return {str(value): "custom" for value in sensitive}


def _values(sensitive: Union[SensitiveSet, Sequence[str], Mapping[str, str]]) -> List[str]:
    if isinstance(sensitive, SensitiveSet):
        return sensitive.all_values()
    if isinstance(sensitive, Mapping):
        return [str(key) for key in sensitive]
    return [str(value) for value in sensitive]


def rescan(
    text: str,
    sensitive: Union[SensitiveSet, Sequence[str], Mapping[str, str]],
    min_length: int = 2,
) -> List[Hit]:
    """用敏感值回扫文本。命中列表为空才叫干净。"""
    if not isinstance(text, str):
        raise TypeError("反向核查只接受文本")
    kind_map = _kind_map(sensitive)
    values = [value for value in _values(sensitive) if len(value) >= min_length]
    if not values:
        return []
    normalized_values = [(value, _normalize(value)) for value in values]
    hits: List[Hit] = []
    for region, number, raw in iter_lines(text):
        normalized_line = _normalize(raw)
        for value, needle in normalized_values:
            if needle and needle in normalized_line:
                index = normalized_line.find(needle)
                hits.append(
                    Hit(
                        kind=kind_map.get(value, "custom"),
                        masked=mask_value(kind_map.get(value, "custom"), value)
                        if kind_map.get(value) in ("id_card", "phone")
                        else _mask_name(value),
                        line=number,
                        region=region,
                        preview=raw[max(0, index - 12): index + len(needle) + 12],
                    )
                )
    return hits


def _mask_name(value: str) -> str:
    if len(value) <= 1:
        return "*"
    if len(value) == 2:
        return value[0] + "*"
    return value[0] + "*" * (len(value) - 2) + value[-1]


def summary(hits: Sequence[Hit]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for hit in hits:
        counts[hit.region] = counts.get(hit.region, 0) + 1
    return counts


def verify_pair(
    raw_text: str,
    product_text: str,
    names: Sequence[str] = (),
) -> Tuple[SensitiveSet, List[Hit]]:
    """一站式：从源材料取敏感集合 → 回扫产物。返回 (集合, 命中)。"""
    sensitive = collect_sensitive(raw_text, names)
    return sensitive, rescan(product_text, sensitive)


def report(hits: Sequence[Hit]) -> str:
    if not hits:
        return "反向核查通过：命中 0"
    lines = [f"反向核查未通过：命中 {len(hits)} 处"]
    for hit in hits:
        lines.append(f"  - {hit.describe()}")
    return "\n".join(lines)


def require_clean(hits: Sequence[Hit], action: str = "反向核查") -> None:
    """命中非空即拒绝。用 core.errors.Refused，便于 CLI 统一退出码。"""
    if not hits:
        return
    from .errors import Refused

    reasons = [hit.describe() for hit in hits[:20]]
    if len(hits) > 20:
        reasons.append(f"……另有 {len(hits) - 20} 处未列出")
    raise Refused(reasons, action=action, hint="先定位残留再交付：表格与正文都要看")
