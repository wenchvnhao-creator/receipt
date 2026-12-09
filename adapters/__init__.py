"""A1 adapters：各平台导出格式 → 统一中间格式（csv / jsonl）。"""

from __future__ import annotations

from .formats import CONVERTERS, FORMATS, AdapterError, convert

__all__ = ["CONVERTERS", "FORMATS", "AdapterError", "convert"]
