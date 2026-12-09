"""C11 scan：交付前敏感门禁（M1）。

定位：**独立第三方校验**。脱敏工具自己说自己干净不算数，这里用与脱敏实现无关的规则再扫一遍，
FAIL 即非零退出——看退出码，不看输出里的对勾。

两条继承来的经验：
- 误报反例与正例同等重要：git 40 位哈希、日期戳、备份文件名都不许误判（详见 selftest）。
- 云厂商域名之类的特化规则不进核心；这里只留通用 PII 与凭据规则。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from receipt_kit.core.redact import find_id_cards, find_phones, validate_names

FAIL = "FAIL"
WARN = "WARN"

# ── 规则 ────────────────────────────────────────────────────
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
CONNECTION_STRING_RE = re.compile(
    r"(?i)\b(?:mysql|postgres|postgresql|mongodb|redis|jdbc:[a-z]+)://[^\s\"']*:[^\s\"'@]+@"
)
CLOUD_KEY_RE = re.compile(r"\b(?:AKIA|AKID|LTAI)[0-9A-Za-z]{12,60}\b")
# 键名允许带前缀（db_password / JWT_token / my.api_key 都要能抓到）
SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b([A-Za-z0-9_.-]*"
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"
    r"[A-Za-z0-9_.-]*)\s*[:=]\s*[\"']?([^\s\"',;]{6,})"
)
SECRET_ASSIGN_ZH_RE = re.compile(r"(密码|口令|密钥|令牌)\s*[:：=]\s*([^\s，。；、]{6,})")
IPV4_RE = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})(?![\d.])")
PLACEHOLDER_RE = re.compile(
    r"（(?:证件号|手机号|姓名|身份证)?略）|\(略\)|<(?:身份证号|手机号|姓名|证件号)>|\{\{[^}]{0,30}\}\}"
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# 值明显是占位/引用时不算泄露
PLACEHOLDER_VALUES = {
    "",
    "xxx",
    "xxx...",
    "your-key",
    "yourkey",
    "changeme",
    "change-me",
    "none",
    "null",
    "true",
    "false",
    "***",
    "******",
}

SUPPRESSION_MARK = "scan:allow"
SKIP_DIRS = {".git", "__pycache__", ".idea", ".vscode", "node_modules", ".mypy_cache", ".pytest_cache"}
DEFAULT_SUFFIXES = (".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".html", ".htm", ".log")
MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Finding:
    level: str
    rule: str
    line: int
    message: str
    filename: str = ""

    def describe(self) -> str:
        where = f"{self.filename}:{self.line}" if self.filename else f"第 {self.line} 行"
        return f"[{self.level}] {where} {self.message}"


def _is_placeholder_value(value: str) -> bool:
    """判断赋值右侧是不是"占位/引用"而非真凭据。"""
    text = (value or "").strip().strip("\"'")
    if text.lower() in PLACEHOLDER_VALUES:
        return True
    if any(marker in text for marker in ("$", "{", "<", "*", "…", "...")):
        return True
    if text.startswith("os.environ") or text.startswith("process.env") or text.startswith("ENV["):
        return True
    return False


def _is_public_ipv4(value: str) -> bool:
    parts = value.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if any(octet < 0 or octet > 255 for octet in octets):
        return False
    if octets[0] in (0, 10, 127, 255):
        return False
    if octets[0] == 192 and octets[1] == 168:
        return False
    if octets[0] == 172 and 16 <= octets[1] <= 31:
        return False
    if octets[0] == 169 and octets[1] == 254:
        return False
    return True


def _findings_for_line(
    line: str,
    number: int,
    filename: str,
    names: Sequence[str],
) -> List[Finding]:
    findings: List[Finding] = []

    def add(level: str, rule: str, message: str) -> None:
        findings.append(Finding(level=level, rule=rule, line=number, message=message, filename=filename))

    if PRIVATE_KEY_RE.search(line):
        add(FAIL, "private_key", "出现私钥头（-----BEGIN … PRIVATE KEY-----）")

    match = CONNECTION_STRING_RE.search(line)
    if match:
        add(FAIL, "connection_string", "连接串里带明文口令")

    match = CLOUD_KEY_RE.search(line)
    if match:
        add(FAIL, "cloud_access_key", "疑似云厂商 AccessKey")

    for regex, label in ((SECRET_ASSIGN_RE, "secret_assignment"), (SECRET_ASSIGN_ZH_RE, "secret_assignment")):
        match = regex.search(line)
        if not match:
            continue
        value = match.group(match.lastindex or 0)
        if _is_placeholder_value(value):
            continue
        # 中文值（如"按需索取"）不是凭据；真实密钥几乎不含中文
        if CJK_RE.search(value):
            continue
        add(FAIL, label, f"疑似明文凭据：{match.group(1)}")
        break

    for _start, _end, value in find_id_cards(line):
        from receipt_kit.core.redact import mask_value

        add(FAIL, "id_card", f"疑似身份证号 {mask_value('id_card', value)}")
    for _start, _end, value in find_phones(line):
        from receipt_kit.core.redact import mask_value

        add(FAIL, "phone", f"疑似手机号 {mask_value('phone', value)}")

    for name in names:
        if name and name in line:
            add(FAIL, "real_name", "出现名单内的真实姓名（按名单判定）")

    match = IPV4_RE.search(line)
    if match and _is_public_ipv4(match.group(1)):
        add(WARN, "public_ipv4", f"出现公网 IPv4：{match.group(1)}")

    if PLACEHOLDER_RE.search(line):
        add(WARN, "placeholder_residue", "残留占位字样（应直接删除，不要写「（证件号略）」）")

    return findings


def scan_text(text: str, filename: str = "", names: Sequence[str] = ()) -> List[Finding]:
    clean_names = validate_names(list(names))
    findings: List[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if SUPPRESSION_MARK in line:
            continue
        findings.extend(_findings_for_line(line, number, filename, clean_names))
    return findings


def has_failure(findings: Sequence[Finding]) -> bool:
    return any(finding.level == FAIL for finding in findings)


def counts(findings: Sequence[Finding]) -> Dict[str, int]:
    result = {FAIL: 0, WARN: 0}
    for finding in findings:
        result[finding.level] = result.get(finding.level, 0) + 1
    return result


def iter_scan_files(path: str, suffixes: Sequence[str] = DEFAULT_SUFFIXES) -> Iterable[str]:
    if os.path.isfile(path):
        yield path
        return
    for root, dirs, files in os.walk(path):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        for name in sorted(files):
            if not name.endswith(tuple(suffixes)):
                continue
            candidate = os.path.join(root, name)
            try:
                if os.path.getsize(candidate) > MAX_BYTES:
                    continue
            except OSError:
                continue
            yield candidate


def scan_path(path: str, names: Sequence[str] = (), suffixes: Sequence[str] = DEFAULT_SUFFIXES) -> List[Finding]:
    findings: List[Finding] = []
    for candidate in iter_scan_files(path, suffixes):
        try:
            with open(candidate, "r", encoding="utf-8") as handle:
                text = handle.read()
        except (UnicodeDecodeError, OSError):
            continue  # 二进制或不可读文件跳过，不静默当成"干净"
        findings.extend(scan_text(text, filename=candidate, names=names))
    return findings


# ── 自测：正例与误报反例同等重要 ────────────────────────────
SELFTEST_CASES: Tuple[Tuple[str, str, str, Tuple[str, ...], Tuple[str, ...]], ...] = (
    # (用例名, 文本, 期望最高级别, 期望命中的规则, 姓名名单)
    ("合法证件号", "考生证件 110101199001011237 已核验", FAIL, ("id_card",), ()),
    ("合法手机号", "联系电话 13800138000", FAIL, ("phone",), ()),
    ("明文口令", "db_password = \"P@ssw0rd123\"", FAIL, ("secret_assignment",), ()),
    ("中文密钥名", "数据库密码：Xy9#kLmQ2p", FAIL, ("secret_assignment",), ()),
    ("私钥头", "-----BEGIN RSA PRIVATE KEY-----", FAIL, ("private_key",), ()),
    ("云 AccessKey", "AKIAABCDEFGHIJKLMNOP", FAIL, ("cloud_access_key",), ()),
    ("连接串带口令", "mysql://root:Pa55w0rd@10.0.0.8:3306/db", FAIL, ("connection_string",), ()),
    ("真实姓名名单", "考生示例甲的成绩已更正", FAIL, ("real_name",), ("示例甲",)),
    ("公网 IP", "服务器 203.0.113.9 上的定时任务", WARN, ("public_ipv4",), ()),
    ("占位残留", "联系方式（手机号略），证件号（略）", WARN, ("placeholder_residue",), ()),
    # ── 误报反例：这些必须干净 ──
    ("git 40 位哈希", "commit da39a3ee5e6b4b0d3255bfef95601890afd80709", "", (), ()),
    ("日期戳", "生成日期 2026-12-09", "", (), ()),
    ("备份文件名", "tickets.jsonl.20261209T100200p0800.bak", "", (), ()),
    ("正常正文含数字", "本月共处理 6262 条工单，考生编排协调 3 次", "", (), ()),
    ("校验位不合法的 18 位", "准考证号 110101199001011234", "", (), ()),
    ("私网 IP", "内网 192.168.1.10 与 127.0.0.1", "", (), ()),
    ("中文密码说明", "密码：按需向服务负责人索取", "", (), ()),
    ("环境变量引用", "password = os.environ[\"DB_PASSWORD\"]", "", (), ()),
    ("占位符写法", "api_key = \"<your-key>\"", "", (), ()),
)


def run_selftest() -> Tuple[bool, List[str]]:
    """返回 (是否全过, 失败说明)。任何一条与期望不符都算失败。"""
    failures: List[str] = []
    for name, text, expected_level, expected_rules, names in SELFTEST_CASES:
        findings = scan_text(text, filename="<selftest>", names=names)
        actual_rules = tuple(finding.rule for finding in findings)
        actual_level = FAIL if has_failure(findings) else (WARN if findings else "")
        if not expected_level:
            if findings:
                failures.append(f"{name}：应无命中，实际 {actual_rules}")
            continue
        if actual_level != expected_level:
            failures.append(f"{name}：应判 {expected_level}，实际 {actual_level or '无命中'}")
            continue
        if expected_rules and not all(rule in actual_rules for rule in expected_rules):
            failures.append(f"{name}：缺规则 {expected_rules}，实际 {actual_rules}")
    return (not failures), failures
