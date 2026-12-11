"""单文件 HTML 回执视图：零外部依赖、内联样式、可离线打开或打印为 PDF。

定位：Markdown 适合贴进 GitHub / 工单系统，HTML 适合直接发给同事、审批人或审计员浏览器打开。
数据源仍是同一份只追加 JSONL，本模块只做只读渲染，不修改任何状态。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from receipt_kit.core.config import Config
from receipt_kit.core.schema import Ticket


def _esc(value: Any) -> str:
    text = str(value if value is not None else "")
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _badge_class(status: str) -> str:
    if status == "closed":
        return "badge-ok"
    if status == "blocked":
        return "badge-warn"
    return "badge-info"


def _event_label(cfg: Config, event: Dict[str, Any]) -> str:
    kind = str(event.get("type") or "")
    if kind == "opened":
        raw_kind = str((event.get("data") or {}).get("kind") or "")
        return f"建档（{cfg.kind_label(raw_kind)}）"
    if kind == "transitioned":
        src = cfg.state_label(str(event.get("from") or ""))
        dst = cfg.state_label(str(event.get("to") or ""))
        return f"{src} → {dst}"
    if kind == "approved":
        data = event.get("data") or {}
        gate_id = str(data.get("gate") or "")
        return f"批准：{cfg.gate_label(gate_id)}（{data.get('approver') or event.get('by') or '—'}）"
    if kind == "note":
        return f"备注：{event.get('note') or ''}"
    return kind or "事件"


def render_ticket_html(
    cfg: Config,
    ticket: Ticket,
    info: Dict[str, Any],
    tail_digest: str = "",
) -> str:
    """把单张工单渲染成自包含 HTML 字符串。"""
    status = str(info.get("status") or "")
    badge_cls = _badge_class(status)

    evidence_rows: List[str] = []
    for label, value, key in info.get("fields") or ():
        if key in ("kind", "source"):
            continue
        evidence_rows.append(
            f"<tr><th>{_esc(label)}</th><td><code>{_esc(value)}</code></td></tr>"
        )
    if not evidence_rows:
        evidence_rows.append("<tr><td colspan='2' class='muted'>暂无证据字段</td></tr>")

    gate_section = ""
    gates: Sequence[Any] = info.get("gates") or ()
    if gates:
        gate_rows = "".join(
            f"<tr><td>{_esc(label)}</td><td>{_esc(state)}</td></tr>"
            for _gate_id, label, state in gates
        )
        gate_section = f"""
  <section class="card">
    <h2>批准点</h2>
    <table>
      <thead><tr><th>批准点</th><th>状态</th></tr></thead>
      <tbody>{gate_rows}</tbody>
    </table>
  </section>"""

    timeline_rows: List[str] = []
    for event in ticket.history:
        seq = event.get("seq", "")
        at = event.get("at", "")
        by = event.get("by", "") or "—"
        digest = str(event.get("h") or "")[:12]
        label = _event_label(cfg, event)
        timeline_rows.append(
            f"<tr><td>#{_esc(seq)}</td><td>{_esc(at)}</td><td>{_esc(label)}</td>"
            f"<td>{_esc(by)}</td><td><code>{_esc(digest or '—')}</code></td></tr>"
        )

    next_label = info.get("next_state_label") or "无（已闭环）"
    scope_html = (
        f"<div class='meta-item'><span>影响范围</span><strong>{_esc(info['scope_label'])}</strong></div>"
        if info.get("scope_label")
        else ""
    )
    digest_note = f"链尾哈希：<code>{_esc(tail_digest[:16])}…</code>" if tail_digest else "只读视图"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>回执 · {_esc(info.get('ticket'))}</title>
<style>
  :root {{ --bg:#f6f8fa; --card:#fff; --fg:#1f2328; --muted:#656d76; --border:#d0d7de; --ok:#1a7f37; --ok-bg:#dafbe1; --warn:#9a6700; --warn-bg:#fff8c5; --info:#0969da; --info-bg:#ddf4ff; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--fg); font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
  .wrap {{ max-width:920px; margin:0 auto; }}
  header {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:16px; }}
  h1 {{ margin:0; font-size:20px; }}
  h2 {{ margin:0 0 12px; font-size:15px; border-bottom:1px solid var(--border); padding-bottom:6px; }}
  .badge {{ padding:4px 10px; border-radius:999px; font-weight:600; font-size:12px; }}
  .badge-ok {{ background:var(--ok-bg); color:var(--ok); }}
  .badge-warn {{ background:var(--warn-bg); color:var(--warn); }}
  .badge-info {{ background:var(--info-bg); color:var(--info); }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:8px; padding:16px 20px; margin-bottom:16px; }}
  .meta {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; }}
  .meta-item span {{ display:block; font-size:12px; color:var(--muted); }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; width:180px; }}
  code {{ background:#f6f8fa; padding:1px 5px; border-radius:4px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; word-break:break-all; }}
  .muted {{ color:var(--muted); }}
  footer {{ font-size:12px; color:var(--muted); text-align:center; margin-top:20px; }}
  @media print {{ body {{ background:#fff; padding:0; }} .card {{ break-inside:avoid; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>变更回执 · {_esc(info.get('ticket'))}</h1>
    <span class="badge {badge_cls}">{_esc(info.get('status_label'))}</span>
  </header>
  <section class="card meta">
    <div class="meta-item"><span>类型</span><strong>{_esc(info.get('kind_label'))}</strong></div>
    <div class="meta-item"><span>来源</span><strong>{_esc(info.get('source_label'))}</strong></div>
    {scope_html}
    <div class="meta-item"><span>下一步</span><strong>{_esc(next_label)}</strong></div>
  </section>
  <section class="card">
    <h2>证据</h2>
    <table><tbody>{''.join(evidence_rows)}</tbody></table>
  </section>{gate_section}
  <section class="card">
    <h2>流转时间线（只追加事实源）</h2>
    <table>
      <thead><tr><th>序号</th><th>时间</th><th>动作</th><th>执行人</th><th>事件哈希</th></tr></thead>
      <tbody>{''.join(timeline_rows)}</tbody>
    </table>
  </section>
  <footer>由 receipt 事实源生成（只读视图，请勿手改） · {digest_note}</footer>
</div>
</body>
</html>
"""
