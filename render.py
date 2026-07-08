"""
Rendering: turn an InspectResult into the screenshot-worthy "lineage card"
(self-contained HTML), an optional workflow-graph image (Graphviz when the
`dot` binary is available), and a copy-pasteable Mermaid diagram.

All HTML is inline-styled and dependency-free so it renders identically on a
fresh machine and inside a Hugging Face Space, and so a screenshot of the
"recover your lineage" moment looks the same everywhere.
"""

from __future__ import annotations

import html
import os
import tempfile
from typing import Any

import config
from contract import InspectResult

# Category → accent colour for node chips and graph fills.
_CATEGORY_COLOR = {
    "loaders": "#6366f1",     # indigo
    "conditioning": "#0ea5e9",  # sky
    "sampling": "#f59e0b",    # amber
    "image": "#10b981",       # emerald
    "io": "#64748b",          # slate
    "control": "#ec4899",     # pink
    "custom": "#a855f7",      # violet
}
_DEFAULT_COLOR = "#64748b"


def _esc(text: Any) -> str:
    return html.escape(str(text)) if text is not None else ""


def _chip(label: str, color: str, sub: str | None = None) -> str:
    sub_html = (
        f'<span style="opacity:.7;font-weight:400"> · {_esc(sub)}</span>' if sub else ""
    )
    return (
        f'<span style="display:inline-block;margin:3px 5px 3px 0;padding:4px 10px;'
        f"border-radius:999px;background:{color}1a;color:{color};border:1px solid {color}55;"
        f'font-size:13px;font-weight:600;white-space:nowrap">{_esc(label)}{sub_html}</span>'
    )


def _section(title: str, body_html: str) -> str:
    if not body_html.strip():
        return ""
    return (
        f'<div style="margin:14px 0 0">'
        f'<div style="font-size:12px;text-transform:uppercase;letter-spacing:.08em;'
        f'color:#94a3b8;font-weight:700;margin-bottom:6px">{_esc(title)}</div>'
        f"{body_html}</div>"
    )


def render_lineage_html(result: InspectResult, backend_detail: str) -> str:
    """The hero result card."""
    # Header badge
    badge = (
        '<span style="display:inline-block;padding:4px 12px;border-radius:999px;'
        'background:#10b98122;color:#10b981;border:1px solid #10b98155;'
        'font-weight:700;font-size:13px">✓ Workflow recovered</span>'
    )

    # Prompts
    prompts_html = ""
    if result.prompts.positive:
        prompts_html += _prompt_block("Positive prompt", result.prompts.positive, "#10b981")
    if result.prompts.negative:
        prompts_html += _prompt_block("Negative prompt", result.prompts.negative, "#f43f5e")
    prompts_section = _section("Prompts", prompts_html) if prompts_html else ""

    # Generation params
    stats = []
    if result.sampler:
        stats.append(_stat("Sampler", result.sampler))
    if result.seed is not None:
        stats.append(_stat("Seed", result.seed))
    node_count = (result.workflow_graph or {}).get("node_count")
    if node_count:
        stats.append(_stat("Nodes", node_count))
    stats_section = (
        _section("Generation", '<div style="display:flex;flex-wrap:wrap;gap:8px">'
                 + "".join(stats) + "</div>")
        if stats else ""
    )

    # Models
    models_html = "".join(
        _chip(m.name, _CATEGORY_COLOR["loaders"], sub=m.type) for m in result.models
    )
    models_section = _section("Models", models_html)

    # LoRAs
    def _lora_sub(lo) -> str | None:
        if lo.strength_model is not None:
            return f"strength {lo.strength_model}"
        return None

    loras_html = "".join(
        _chip(lo.name, "#a855f7", sub=_lora_sub(lo)) for lo in result.loras
    )
    loras_section = _section("LoRAs", loras_html)

    # Custom nodes
    custom_html = "".join(_chip(c, _CATEGORY_COLOR["custom"]) for c in result.custom_nodes)
    custom_section = _section("Custom nodes", custom_html)

    # Node chips (graph order as returned by the backend)
    pipeline_section = _render_pipeline(result)

    # Warnings
    warn_section = ""
    if result.warnings:
        items = "".join(f"<li>{_esc(w)}</li>" for w in result.warnings)
        warn_section = (
            '<div style="margin-top:14px;font-size:12px;color:#94a3b8">'
            f'<ul style="margin:0;padding-left:18px">{items}</ul></div>'
        )

    provenance = (
        f'<div style="margin-top:12px;font-size:11px;color:#64748b">'
        f"Recovered via {_esc(backend_detail)}.</div>"
    )

    inner = (
        badge
        + prompts_section
        + stats_section
        + models_section
        + loras_section
        + custom_section
        + pipeline_section
        + warn_section
        + provenance
    )

    return (
        '<div style="font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;'
        "background:#0f172a;color:#e2e8f0;border:1px solid #1e293b;border-radius:16px;"
        f'padding:20px 22px;line-height:1.5">{inner}</div>'
    )


def _prompt_block(label: str, text: str, color: str) -> str:
    return (
        f'<div style="margin:6px 0;padding:10px 12px;border-left:3px solid {color};'
        f'background:#1e293b66;border-radius:0 8px 8px 0">'
        f'<div style="font-size:11px;color:{color};font-weight:700;margin-bottom:2px">'
        f'{_esc(label)}</div>'
        f'<div style="font-size:14px;color:#e2e8f0;white-space:pre-wrap">{_esc(text)}</div>'
        f"</div>"
    )


def _stat(label: str, value: Any) -> str:
    return (
        '<div style="background:#1e293b;border-radius:10px;padding:8px 14px;min-width:90px">'
        f'<div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">'
        f'{_esc(label)}</div>'
        f'<div style="font-size:16px;font-weight:700;color:#f1f5f9">{_esc(value)}</div></div>'
    )


def _render_pipeline(result: InspectResult) -> str:
    nodes = (result.workflow_graph or {}).get("nodes") or []
    if not nodes:
        return ""
    chips = []
    for n in nodes:
        color = _CATEGORY_COLOR.get(n.get("category", "custom"), _DEFAULT_COLOR)
        chips.append(_chip(n.get("type", "?"), color, sub=f"#{n.get('id')}"))
    body = '<div style="display:flex;flex-wrap:wrap;align-items:center">' + "".join(chips) + "</div>"
    return _section(f"Graph — {len(nodes)} nodes", body)


# ---------------------------------------------------------------------------
# Graph image (Graphviz) + Mermaid fallback
# ---------------------------------------------------------------------------
def render_graph_image(result: InspectResult) -> str | None:
    """Render the workflow DAG to a PNG via Graphviz. Returns a file path, or
    None if Graphviz (the `dot` binary or python package) is unavailable."""
    nodes = (result.workflow_graph or {}).get("nodes") or []
    connections = (result.workflow_graph or {}).get("connections") or []
    if not nodes:
        return None
    try:
        import graphviz  # noqa: WPS433
    except ImportError:
        return None

    dot = graphviz.Digraph(format="png")
    dot.attr(rankdir="LR", bgcolor="#0f172a", pad="0.3", nodesep="0.35", ranksep="0.6")
    dot.attr(
        "node",
        shape="box",
        style="filled,rounded",
        fontname="Helvetica",
        fontsize="11",
        fontcolor="white",
        color="#0f172a",
        margin="0.14,0.08",
    )
    dot.attr("edge", color="#475569", arrowsize="0.7")

    for n in nodes:
        color = _CATEGORY_COLOR.get(n.get("category", "custom"), _DEFAULT_COLOR)
        label = f"{n.get('type', '?')}\\n#{n.get('id')}"
        dot.node(str(n.get("id")), label=label, fillcolor=color)

    for c in connections:
        dot.edge(str(c.get("source_node_id")), str(c.get("target_node_id")))

    try:
        out_dir = tempfile.mkdtemp(prefix="wfgraph_")
        path = dot.render(filename="graph", directory=out_dir, cleanup=True)
        return path if os.path.exists(path) else None
    except Exception:
        # `dot` binary missing at render time, etc.
        return None


def render_mermaid(result: InspectResult) -> str:
    """A copy-pasteable Mermaid `graph LR` (paste into mermaid.live for a
    shareable diagram even when Graphviz isn't installed)."""
    nodes = (result.workflow_graph or {}).get("nodes") or []
    connections = (result.workflow_graph or {}).get("connections") or []
    if not nodes:
        return ""
    lines = ["graph LR"]
    for n in nodes:
        nid = _mermaid_id(n.get("id"))
        label = _mermaid_label(f"{n.get('type', '?')} #{n.get('id')}")
        lines.append(f'  {nid}["{label}"]')
    for c in connections:
        src = _mermaid_id(c.get("source_node_id"))
        tgt = _mermaid_id(c.get("target_node_id"))
        lines.append(f"  {src} --> {tgt}")
    return "\n".join(lines)


def _mermaid_id(node_id: Any) -> str:
    return "n" + "".join(ch if ch.isalnum() else "_" for ch in str(node_id))


def _mermaid_label(text: str) -> str:
    """Sanitize a node label for a quoted Mermaid string. Node types come from
    the uploaded file, so strip everything that could break the diagram syntax
    or smuggle markup into a Mermaid renderer."""
    cleaned = "".join(ch for ch in text if ch.isalnum() or ch in " ._:#/-")
    return cleaned[:60] or "node"


def cta_html() -> str:
    """The one-line install/save CTA shown under every result."""
    return (
        '<div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:10px;align-items:center">'
        f'<a href="{_esc(config.INSTALL_NODE_URL)}" target="_blank" rel="noopener" '
        'style="text-decoration:none;padding:9px 16px;border-radius:10px;'
        'background:#6366f1;color:white;font-weight:700;font-size:14px">▶ Install the node</a>'
        f'<a href="{_esc(config.SAVE_TO_BRAND_URL)}" target="_blank" rel="noopener" '
        'style="text-decoration:none;padding:9px 16px;border-radius:10px;'
        'background:#1e293b;color:#e2e8f0;border:1px solid #334155;font-weight:700;font-size:14px">'
        f'☁ Save &amp; sync to {_esc(config.BRAND)}</a>'
        f'<span style="font-size:13px;color:#94a3b8">{_esc(config.CTA_LINE)}</span>'
        "</div>"
    )
