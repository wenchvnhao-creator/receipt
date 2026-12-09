"""测试公共夹具：只用全合成数据，不含任何真实个人信息（G-08）。"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
for path in (SRC, ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)

from receipt_kit.core import schema  # noqa: E402
from receipt_kit.core.config import load_config  # noqa: E402

DEFAULT_CONFIG = os.path.join(ROOT, "config", "default.zh-CN.json")
CLEANING_CONFIG = os.path.join(ROOT, "config", "sample.cleaning.json")

FIXED_AT = "2026-12-09T10:00:00+08:00"
# 合成原话：用"考生 A"+假准考证号，不含姓名/证件号/手机号
SYNTHETIC_TEXT = "老师好，考生 A 的视频顺序错了，麻烦换一下（准考证 KS-0001）"


def default_cfg():
    return load_config(DEFAULT_CONFIG)


def cleaning_cfg():
    return load_config(CLEANING_CONFIG)


def normalize(event, seq, at=FIXED_AT):
    payload = dict(event)
    payload["v"] = 1
    payload["seq"] = seq
    payload.setdefault("at", at)
    return payload


def opened(cfg, ticket_id="T-0001", kind="data-change", source="wechat", text=SYNTHETIC_TEXT):
    return normalize(schema.open_ticket(cfg, ticket_id, kind, source, text, at=FIXED_AT, by="ops"), 1)


def replay(events):
    return schema.Ticket.from_events(events[0]["ticket"], events)


def always_exists(_path):
    """测试默认认为"备份文件存在"，避免依赖真实磁盘；需要缺备份时显式传 never_exists。"""
    return True


def never_exists(_path):
    return False


def append_transition(events, cfg, target, evidence=None, at=FIXED_AT, by="ops", probe=always_exists):
    """在内存里推进一步，返回新的事件列表（不落盘，便于测试状态机）。"""
    ticket = replay(events)
    kwargs = {"evidence": evidence, "at": at, "by": by}
    if probe is not None:
        kwargs["probe"] = probe
    event = schema.advance(cfg, ticket, target, **kwargs)
    return events + [normalize(event, len(events) + 1, at=at)]


