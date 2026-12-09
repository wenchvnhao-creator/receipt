"""docx 渲染：用标准库 zipfile 直接写 OOXML，不引第三方依赖。

为什么不用 python-docx：核心与产出层都坚持零第三方依赖（G-01），
一份最小可用 .docx 只需要三个部件：
  [Content_Types].xml、_rels/.rels、word/document.xml
表格与标题用最基础的 OOXML 表达，Word / WPS / LibreOffice 都能打开。

口径仍然只有一个来源：内容来自 report/render.py 的 ReportModel，
所以 docx 里的数字与 Markdown 里的数字必然一致（N8）。
"""

from __future__ import annotations

import io
import zipfile
from typing import Iterable, List, Optional, Sequence

from receipt_kit.report.render import ReportModel

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)

# 固定 zip 内部时间戳，保证同样的模型产出同样的字节（便于测试与复现）
_ZIP_DATE = (2026, 1, 1, 0, 0, 0)

_FORBIDDEN = {
    "\x00": "",
    "\x01": "",
    "\x02": "",
    "\x03": "",
    "\x04": "",
    "\x05": "",
    "\x06": "",
    "\x07": "",
    "\x08": "",
    "\x0b": "",
    "\x0c": "",
    "\x0e": "",
    "\x0f": "",
}


class DocxError(Exception):
    """docx 生成失败。"""


def _escape(text: object) -> str:
    value = str(text if text is not None else "")
    for bad, replacement in _FORBIDDEN.items():
        value = value.replace(bad, replacement)
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _run(text: object, bold: bool = False, size: Optional[int] = None) -> str:
    properties: List[str] = []
    if bold:
        properties.append("<w:b/>")
    if size:
        properties.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    rpr = f"<w:rPr>{''.join(properties)}</w:rPr>" if properties else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_escape(text)}</w:t></w:r>'


def _paragraph(text: object, bold: bool = False, size: Optional[int] = None,
               align: str = "", space_after: int = 120) -> str:
    properties = [f'<w:spacing w:after="{space_after}"/>']
    if align:
        properties.append(f'<w:jc w:val="{align}"/>')
    return f"<w:p><w:pPr>{''.join(properties)}</w:pPr>{_run(text, bold=bold, size=size)}</w:p>"


def _heading(text: object, level: int = 2) -> str:
    size = {1: 40, 2: 30, 3: 26}.get(level, 26)
    return _paragraph(text, bold=True, size=size, space_after=160)


def _cell(text: object, width: int, bold: bool = False) -> str:
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr>'
        f"{_paragraph(text, bold=bold, space_after=60)}</w:tc>"
    )


def _table(rows: Sequence[Sequence[object]], widths: Sequence[int], header: bool = True) -> str:
    borders = (
        '<w:tblBorders>'
        + "".join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
            for side in ("top", "left", "bottom", "right", "insideH", "insideV")
        )
        + "</w:tblBorders>"
    )
    parts = [
        "<w:tbl>",
        f'<w:tblPr><w:tblW w:w="0" w:type="auto"/>{borders}</w:tblPr>',
    ]
    for index, row in enumerate(rows):
        parts.append("<w:tr>")
        for column, cell in enumerate(row):
            width = widths[column] if column < len(widths) else widths[-1]
            parts.append(_cell(cell, width, bold=header and index == 0))
        parts.append("</w:tr>")
    parts.append("</w:tbl>")
    return "".join(parts)


def _document_body(model: ReportModel) -> str:
    body: List[str] = []
    body.append(_paragraph(model.title, bold=True, size=40, align="center", space_after=200))
    body.append(_paragraph(f"口径：{model.period}", size=20, align="center", space_after=60))
    body.append(_paragraph(f"生成时间：{model.generated_at or '—'}", size=20, align="center"))
    body.append(_paragraph(
        f"事实源：{model.event_count} 个事件 / {model.ticket_count} 条工单",
        size=20, align="center", space_after=240))

    body.append(_heading("一、概览"))
    rows: List[List[object]] = [["指标", "数值", "算法", "出处"]]
    for metric in model.metrics:
        rows.append([
            metric.label,
            metric.display(),
            metric.formula,
            "、".join(f"#{citation.seq}" for citation in metric.citations[:6])
            + (f" 等 {len(metric.citations)} 条" if len(metric.citations) > 6 else "")
            or "—",
        ])
    body.append(_table(rows, widths=[2400, 1400, 3000, 2200]))

    body.append(_paragraph("", space_after=80))
    body.append(_heading("二、工单明细"))
    rows = [["工单", "类型", "状态", "咨询时间", "首响（分钟）", "首响判定", "闭环时间"]]
    for row in model.tickets:
        rows.append([
            row.ticket,
            row.kind_label,
            row.status_label,
            row.asked_at or "—",
            "—" if row.reply_minutes is None else row.reply_minutes,
            row.verdict_label,
            row.closed_at or "—",
        ])
    body.append(_table(rows, widths=[1800, 1100, 1000, 2200, 1000, 1000, 2200]))

    body.append(_paragraph("", space_after=80))
    body.append(_heading("三、口径"))
    for note in model.notes:
        body.append(_paragraph(f"· {note}", space_after=60))

    body.append(_paragraph("", space_after=80))
    body.append(_heading("四、数字出处"))
    for metric in model.metrics:
        body.append(_paragraph(f"{metric.label}：{metric.display()}", bold=True, space_after=60))
        if not metric.citations:
            body.append(_paragraph("（无引用：该指标为 0 或无可引用事件）", size=18, space_after=80))
            continue
        for citation in metric.citations:
            body.append(_paragraph(f"· {citation.describe()}", size=18, space_after=40))
    return "".join(body)


def build_docx(model: ReportModel) -> bytes:
    body = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:document xmlns:w="{W_NS}"><w:body>'
        f"{_document_body(model)}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
        'w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in (
            ("[Content_Types].xml", CONTENT_TYPES.encode("utf-8")),
            ("_rels/.rels", ROOT_RELS.encode("utf-8")),
            ("word/document.xml", body.encode("utf-8")),
        ):
            info = zipfile.ZipInfo(name, date_time=_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, payload)
    return buffer.getvalue()


def write_docx(path: str, model: ReportModel) -> int:
    payload = build_docx(model)
    with open(path, "wb") as handle:
        handle.write(payload)
    return len(payload)


def extract_text(data: bytes) -> str:
    """从生成的 docx 里取回纯文本，用于交付前扫描与内容一致性测试。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise DocxError(f"不是有效的 docx：{exc}") from exc
    chunks: List[str] = []
    for piece in xml.split("<w:p>")[1:]:
        texts = []
        for segment in piece.split("<w:t")[1:]:
            start = segment.find(">")
            end = segment.find("</w:t>")
            if start != -1 and end != -1:
                texts.append(segment[start + 1:end])
        if texts:
            chunks.append("".join(texts))
    return "\n".join(
        chunk.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
        for chunk in chunks
    )
