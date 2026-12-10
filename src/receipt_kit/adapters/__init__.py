"""适配器：A1 导出格式转换（csv/jsonl）+ 数据库四件套脚本生成。"""

from __future__ import annotations

from . import db
from .formats import CONVERTERS, FORMATS, AdapterError, convert

__all__ = ["CONVERTERS", "FORMATS", "AdapterError", "convert", "db"]
