"""C12 config：口径集中配置。

设计约束（N14）：核心代码不得出现任何行业词汇。渠道、结果、工单类型、批准点、
影响范围档位、阈值、字段显示名全部来自配置文件；换一份配置即可换一个行业，
core/ 一行不改。

配置文件为 UTF-8 JSON，纯标准库解析（不引第三方）。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Tuple

# 状态机结构属于机制，不属于行业，因此固定在代码里；状态"显示名"属于口径，放配置。
STATES: Tuple[str, ...] = (
    "intake",
    "precheck",
    "backup",
    "ready",
    "executed",
    "verified",
    "ledgered",
    "closed",
    "blocked",
)

REQUIRED_KEYS = (
    "schemaVersion",
    "locale",
    "states",
    "sources",
    "results",
    "kinds",
    "gates",
    "scopeLevels",
)

# 核心字段的兜底显示名：配置未覆盖时也能给出可读提示，不让裸键名漏到界面上。
FALLBACK_FIELD_LABELS = {
    "kind": "工单类型",
    "source": "来源渠道",
    "original_text": "原始记录",
    "read_scope": "只读取证范围",
    "expected_hits": "期望命中数",
    "backup_path": "备份文件",
    "change_plan": "变更方案",
    "rollback_plan": "回滚方案",
    "scope": "影响范围档位",
    "executor": "执行人",
    "executed_at": "执行时间",
    "verify_result": "回读比对结论",
    "ledger_ref": "台账引用",
    "result": "处理结果",
}

FALLBACK_STATE_LABELS = {
    "intake": "已登记",
    "precheck": "已预检",
    "backup": "已备份",
    "ready": "待执行",
    "executed": "已执行",
    "verified": "已验证",
    "ledgered": "已入账",
    "closed": "已闭环",
    "blocked": "待批准",
}


class ConfigError(Exception):
    """配置缺失、格式错误或引用不一致。按 G-03/G-04：立即失败并说清缺什么。"""


TZ_RE = re.compile(r"^[+-]\d{2}:\d{2}$")
REDACTION_KINDS = ("id_card", "phone", "name")
REDACTION_STRATEGIES = {
    "id_card": ("mask", "remove"),
    "phone": ("mask", "remove"),
    "name": ("label", "mask", "remove"),
}


@dataclass(frozen=True)
class Config:
    path: str
    locale: str
    project: str
    states: Mapping[str, str]
    fields: Mapping[str, str]
    sources: Mapping[str, str]
    results: Mapping[str, str]
    kinds: Mapping[str, str]
    gates: Mapping[str, Mapping[str, str]]
    scope_levels: Tuple[Tuple[str, str], ...]
    thresholds: Mapping[str, Any]
    redaction: Mapping[str, Any]
    timezone: str
    classify: Mapping[str, Any]
    sla: Mapping[str, Any]
    report: Mapping[str, Any]
    raw: Mapping[str, Any]

    # ── 显示名 ───────────────────────────────────────────────
    def state_label(self, state: str) -> str:
        return self.states.get(state) or FALLBACK_STATE_LABELS.get(state, state)

    def field_label(self, key: str) -> str:
        return self.fields.get(key) or FALLBACK_FIELD_LABELS.get(key, key)

    def source_label(self, source: str) -> str:
        return self.sources.get(source, source)

    def result_label(self, result: str) -> str:
        return self.results.get(result, result)

    def kind_label(self, kind: str) -> str:
        return self.kinds.get(kind, kind)

    def gate_label(self, gate_id: str) -> str:
        gate = self.gates.get(gate_id) or {}
        return gate.get("label") or gate_id

    # ── 枚举查询 ─────────────────────────────────────────────
    def scope_ids(self) -> Tuple[str, ...]:
        return tuple(item[0] for item in self.scope_levels)

    def scope_label(self, scope_id: str) -> str:
        for sid, label in self.scope_levels:
            if sid == scope_id:
                return label
        return scope_id

    def known_kind(self, kind: str) -> bool:
        return kind in self.kinds

    def known_source(self, source: str) -> bool:
        return source in self.sources

    def known_result(self, result: str) -> bool:
        return result in self.results

    def known_gate(self, gate_id: str) -> bool:
        return gate_id in self.gates

    # ── 报告口径（M3）──────────────────────────────────────
    @property
    def report_title(self) -> str:
        return str(self.report.get("title") or "服务台账月报")

    def metric_label(self, key: str, fallback: str) -> str:
        labels = self.report.get("metricLabels") or {}
        return str(labels.get(key) or fallback)

    # ── 解析与 SLA 口径（M2）────────────────────────────────
    @property
    def our_speakers(self) -> Tuple[str, ...]:
        return tuple(self.sla.get("ourSpeakers") or ())

    @property
    def classify_rules(self) -> Tuple[Mapping[str, Any], ...]:
        return tuple(self.classify.get("rules") or ())

    @property
    def default_kind(self) -> str:
        return str(self.classify.get("defaultKind") or "")

    @property
    def object_pattern(self):
        pattern = self.classify.get("objectPattern")
        if not pattern:
            return None
        return re.compile(pattern)

    @property
    def object_label(self) -> str:
        return str(self.classify.get("objectLabel") or "对象标识")

    @property
    def first_response_minutes(self) -> int:
        value = self.thresholds.get("firstResponseMinutes")
        return int(value) if isinstance(value, (int, float)) else 0

    def is_ours(self, speaker: str) -> bool:
        return (speaker or "").strip() in self.our_speakers

    # ── 脱敏口径（M1）───────────────────────────────────────
    @property
    def name_label_template(self) -> str:
        return self.redaction.get("nameLabelTemplate") or "对象{n}"

    @property
    def redaction_strategies(self) -> Mapping[str, str]:
        return self.redaction.get("strategies") or {}


def _as_label_map(data: Any, where: str) -> Dict[str, str]:
    if not isinstance(data, dict) or not data:
        raise ConfigError(f"{where} 必须是非空对象（id → 显示名）")
    out: Dict[str, str] = {}
    for key, value in data.items():
        if not isinstance(key, str) or not key.strip():
            raise ConfigError(f"{where} 含非法 id：{key!r}")
        if isinstance(value, str):
            label = value
        elif isinstance(value, dict) and isinstance(value.get("label"), str):
            label = value["label"]
        else:
            raise ConfigError(f"{where}.{key} 需要字符串，或形如 {{\"label\": \"…\"}} 的对象")
        if not label.strip():
            raise ConfigError(f"{where}.{key} 的显示名不能为空")
        out[key] = label
    return out


def _as_gate_map(data: Any) -> Dict[str, Dict[str, str]]:
    if not isinstance(data, dict) or not data:
        raise ConfigError("gates 必须是非空对象（批准点 id → {label, approverRole?}）")
    out: Dict[str, Dict[str, str]] = {}
    for gate_id, value in data.items():
        if not isinstance(gate_id, str) or not gate_id.strip():
            raise ConfigError(f"gates 含非法 id：{gate_id!r}")
        if isinstance(value, str):
            value = {"label": value}
        if not isinstance(value, dict) or not isinstance(value.get("label"), str) or not value["label"].strip():
            raise ConfigError(f"gates.{gate_id} 必须有非空 label")
        item = {"label": value["label"]}
        role = value.get("approverRole")
        if role is not None:
            if not isinstance(role, str) or not role.strip():
                raise ConfigError(f"gates.{gate_id}.approverRole 必须是非空字符串")
            item["approverRole"] = role
        out[gate_id] = item
    return out


def _as_scope_levels(data: Any) -> Tuple[Tuple[str, str], ...]:
    if not isinstance(data, list) or len(data) < 2:
        raise ConfigError("scopeLevels 至少要有两档（显式声明才有意义）")
    seen = set()
    levels = []
    for index, item in enumerate(data):
        if isinstance(item, str):
            item = {"id": item, "label": item}
        if not isinstance(item, dict):
            raise ConfigError(f"scopeLevels[{index}] 必须是对象或字符串")
        scope_id = item.get("id")
        label = item.get("label")
        if not isinstance(scope_id, str) or not scope_id.strip():
            raise ConfigError(f"scopeLevels[{index}].id 必须是非空字符串")
        if not isinstance(label, str) or not label.strip():
            raise ConfigError(f"scopeLevels[{index}].label 必须是非空字符串")
        if scope_id in seen:
            raise ConfigError(f"scopeLevels 档位 id 重复：{scope_id}")
        seen.add(scope_id)
        levels.append((scope_id, label))
    return tuple(levels)


def _as_timezone(data: Any) -> str:
    value = data if data is not None else "+08:00"
    if not isinstance(value, str) or not TZ_RE.match(value):
        raise ConfigError(f"timezone 必须是 ±HH:MM 形式，例如 +08:00；收到 {value!r}")
    return value


def _as_classify(data: Any, kinds: Mapping[str, str]) -> Dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError("classify 必须是对象")
    out: Dict[str, Any] = {}

    pattern = data.get("objectPattern")
    if pattern is not None:
        if not isinstance(pattern, str) or not pattern.strip():
            raise ConfigError("classify.objectPattern 必须是非空字符串（正则）")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"classify.objectPattern 不是合法正则：{exc}") from exc
        out["objectPattern"] = pattern

    label = data.get("objectLabel")
    if label is not None:
        if not isinstance(label, str) or not label.strip():
            raise ConfigError("classify.objectLabel 必须是非空字符串")
        out["objectLabel"] = label

    default_kind = data.get("defaultKind")
    if default_kind is not None:
        if default_kind not in kinds:
            raise ConfigError(
                f"classify.defaultKind={default_kind!r} 不在 kinds 里；可用：{', '.join(kinds)}"
            )
        out["defaultKind"] = default_kind

    rules = data.get("rules")
    if rules is not None:
        if not isinstance(rules, list) or not rules:
            raise ConfigError("classify.rules 必须是非空数组（顺序即优先级）")
        clean_rules = []
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                raise ConfigError(f"classify.rules[{index}] 必须是对象")
            kind = rule.get("kind")
            if kind not in kinds:
                raise ConfigError(
                    f"classify.rules[{index}].kind={kind!r} 不在 kinds 里；可用：{', '.join(kinds)}"
                )
            keywords = rule.get("keywords")
            if not isinstance(keywords, list) or not keywords:
                raise ConfigError(f"classify.rules[{index}].keywords 必须是非空数组")
            for keyword in keywords:
                if not isinstance(keyword, str) or not keyword.strip():
                    raise ConfigError(f"classify.rules[{index}] 含空关键字")
            clean_rules.append({"kind": kind, "keywords": list(keywords)})
        out["rules"] = clean_rules
    return out


def _as_sla(data: Any) -> Dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError("sla 必须是对象")
    out: Dict[str, Any] = {}
    speakers = data.get("ourSpeakers")
    if speakers is not None:
        if not isinstance(speakers, list) or not speakers:
            raise ConfigError("sla.ourSpeakers 必须是非空数组（用来区分我方与客户）")
        for speaker in speakers:
            if not isinstance(speaker, str) or not speaker.strip():
                raise ConfigError("sla.ourSpeakers 含空值")
        out["ourSpeakers"] = [speaker.strip() for speaker in speakers]
    return out


def _as_report(data: Any) -> Dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError("report 必须是对象")
    out: Dict[str, Any] = {}
    title = data.get("title")
    if title is not None:
        if not isinstance(title, str) or not title.strip():
            raise ConfigError("report.title 必须是非空字符串")
        out["title"] = title
    labels = data.get("metricLabels")
    if labels is not None:
        if not isinstance(labels, dict):
            raise ConfigError("report.metricLabels 必须是对象（指标键 → 显示名）")
        clean: Dict[str, str] = {}
        for key, value in labels.items():
            if not isinstance(key, str) or not isinstance(value, str) or not value.strip():
                raise ConfigError("report.metricLabels 的键与值都必须是非空字符串")
            clean[key] = value
        out["metricLabels"] = clean
    return out


def _as_redaction(data: Any) -> Dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError("redaction 必须是对象")
    out: Dict[str, Any] = {}
    template = data.get("nameLabelTemplate")
    if template is not None:
        if not isinstance(template, str) or "{n}" not in template:
            raise ConfigError("redaction.nameLabelTemplate 必须是字符串且包含 {n}，例如 对象{n}")
        out["nameLabelTemplate"] = template
    strategies = data.get("strategies")
    if strategies is not None:
        if not isinstance(strategies, dict):
            raise ConfigError("redaction.strategies 必须是对象")
        clean: Dict[str, str] = {}
        for kind, strategy in strategies.items():
            if kind not in REDACTION_KINDS:
                raise ConfigError(
                    f"redaction.strategies 含未知类型 {kind!r}；可用：{', '.join(REDACTION_KINDS)}"
                )
            if strategy not in REDACTION_STRATEGIES[kind]:
                raise ConfigError(
                    f"redaction.strategies.{kind} 不支持 {strategy!r}；"
                    f"可用：{', '.join(REDACTION_STRATEGIES[kind])}"
                )
            clean[kind] = strategy
        out["strategies"] = clean
    return out


def config_from_dict(data: Mapping[str, Any], path: str = "<inline>") -> Config:
    if not isinstance(data, dict):
        raise ConfigError("配置根节点必须是对象")
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ConfigError(f"配置缺字段：{', '.join(missing)}（参考 config/default.zh-CN.json）")
    if data.get("schemaVersion") != 1:
        raise ConfigError(f"不支持的 schemaVersion：{data.get('schemaVersion')!r}（当前仅支持 1）")

    states = _as_label_map(data["states"], "states")
    unknown_states = [item for item in states if item not in STATES]
    if unknown_states:
        raise ConfigError(f"states 含未知状态：{', '.join(unknown_states)}；可用：{', '.join(STATES)}")
    for state in STATES:
        if state not in states:
            raise ConfigError(f"states 缺少状态 {state} 的显示名（N12 要求状态必须带业务语义）")

    fields_data = data.get("fields") or {}
    if not isinstance(fields_data, dict):
        raise ConfigError("fields 必须是对象（字段名 → 显示名）")
    fields = dict(FALLBACK_FIELD_LABELS)
    fields.update(_as_label_map(fields_data, "fields") if fields_data else {})

    thresholds = data.get("thresholds") or {}
    if not isinstance(thresholds, dict):
        raise ConfigError("thresholds 必须是对象")
    for key, value in thresholds.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"thresholds.{key} 必须是数值")

    locale = data.get("locale")
    if not isinstance(locale, str) or not locale.strip():
        raise ConfigError("locale 必须是非空字符串")

    project = data.get("project") or "receipt"
    if not isinstance(project, str):
        raise ConfigError("project 必须是字符串")

    kinds = _as_label_map(data["kinds"], "kinds")

    return Config(
        path=path,
        locale=locale,
        project=project,
        states=states,
        fields=fields,
        sources=_as_label_map(data["sources"], "sources"),
        results=_as_label_map(data["results"], "results"),
        kinds=kinds,
        gates=_as_gate_map(data["gates"]),
        scope_levels=_as_scope_levels(data["scopeLevels"]),
        thresholds=thresholds,
        redaction=_as_redaction(data.get("redaction")),
        timezone=_as_timezone(data.get("timezone")),
        classify=_as_classify(data.get("classify"), kinds),
        sla=_as_sla(data.get("sla")),
        report=_as_report(data.get("report")),
        raw=data,
    )


def load_config(path: str) -> Config:
    if not os.path.exists(path):
        raise ConfigError(f"找不到配置文件：{path}")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{path}（第 {exc.lineno} 行：{exc.msg}）") from exc
    return config_from_dict(data, path=path)


def _has_default(path: str) -> bool:
    return os.path.isfile(os.path.join(path, "default.zh-CN.json"))


def config_dir() -> str:
    """配置目录：环境变量 → 包内（安装后）→ 仓库根（源码运行）。"""
    env = os.environ.get("RECEIPT_CONFIG_DIR")
    if env:
        if not _has_default(env):
            raise ConfigError(f"RECEIPT_CONFIG_DIR 指向的目录里没有 default.zh-CN.json：{env}")
        return env

    # 1) 源码运行：向上找**仓库根**（以 pyproject.toml / setup.cfg 为标记），用仓库根的 config/
    #    这样用户改 config/ 立刻生效，不会被包内副本遮住。
    current = os.path.dirname(os.path.abspath(__file__))
    while True:
        candidate = os.path.join(current, "config")
        marker = any(os.path.isfile(os.path.join(current, name)) for name in ("pyproject.toml", "setup.cfg"))
        if marker and _has_default(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent

    # 2) 安装后：receipt_kit/config（随包数据）
    packaged = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config")
    if _has_default(packaged):
        return packaged

    raise ConfigError(
        "找不到配置目录：安装包内没有 config/，当前目录以上也没有。"
        "请设置 RECEIPT_CONFIG_DIR，或用 --config 指定配置文件。"
    )


def default_config_path() -> str:
    return os.path.join(config_dir(), "default.zh-CN.json")
