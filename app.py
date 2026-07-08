"""
Workflow Recovery — a try-before-install demo.

Drop a ComfyUI-generated PNG and this Space recovers its full lineage: the
prompts, models, LoRAs, seed/sampler, custom nodes, and the workflow graph.

Backend: a hosted "inspect" endpoint when one is configured (config.py /
INSPECT_ENDPOINT_URL), otherwise a self-contained metadata parser so the demo
runs with no backend. Nothing you upload is stored — see the privacy note.

IMPORTANT: the image is taken via gr.File, not gr.Image, on purpose — gr.Image
re-encodes uploads and would strip the very PNG metadata we need to read.
"""

from __future__ import annotations

import html
import os

import gradio as gr

import config
from inspect_client import InspectError, inspect_image
from render import (
    cta_html,
    render_graph_image,
    render_lineage_html,
    render_mermaid,
)

# ---------------------------------------------------------------------------
# Static copy
# ---------------------------------------------------------------------------
# Gradio 6 moved `theme` from the Blocks constructor to launch(); keep it here.
THEME = gr.themes.Soft(primary_hue="indigo", neutral_hue="slate")

# Anchor bundled assets to this file's directory so the app works regardless of
# the launch cwd (HF runs from the repo root; local runs may not).
_HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE_IMAGE = os.path.join(_HERE, "examples", "demo-portrait.png")

HEADER_MD = f"""
# {config.NODE_NAME} — recover a ComfyUI workflow from an image

{config.TAGLINE}
"""

PRIVACY_HTML = (
    '<div style="background:#0f172a;border:1px solid #1e293b;border-radius:12px;'
    'padding:12px 16px;font-size:13px;color:#94a3b8;line-height:1.5">'
    f"🔒 <b style='color:#cbd5e1'>Private by design.</b> {config.PRIVACY_LINE}"
    "</div>"
)

_EMPTY_CARD = (
    '<div style="font-family:ui-sans-serif,system-ui,sans-serif;background:#0f172a;'
    'border:1px dashed #334155;border-radius:16px;padding:40px 22px;color:#64748b;'
    'text-align:center">Drop a ComfyUI PNG above (or try the example) to recover its workflow.</div>'
)


def _error_card(message: str, kind: str) -> str:
    icon = {"unsupported": "🖼️", "no_metadata": "🔍"}.get(kind, "⚠️")
    hint = ""
    if kind == "no_metadata":
        hint = (
            "<div style='margin-top:8px;font-size:13px;color:#94a3b8'>"
            "This is normal for screenshots, JPEGs, images re-exported by an "
            "editor, or output from a tool that doesn't embed ComfyUI metadata."
            "</div>"
        )
    return (
        '<div style="font-family:ui-sans-serif,system-ui,sans-serif;background:#1a1414;'
        'border:1px solid #7f1d1d;border-radius:16px;padding:20px 22px;color:#fecaca">'
        f'<div style="font-size:15px;font-weight:600">{icon} {html.escape(message)}</div>'
        f"{hint}</div>"
    )


def on_inspect(filepath: str | None):
    """Read the uploaded PNG, recover lineage, and return UI updates."""
    if not filepath:
        return (
            _EMPTY_CARD,
            gr.update(visible=False),          # cta
            gr.update(visible=False, value=None),  # graph image
            gr.update(visible=False),          # details accordion
            "",                                 # mermaid
            None,                               # raw json
        )

    try:
        with open(filepath, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return (
            _error_card(f"Could not read the file: {exc}", "error"),
            gr.update(visible=False),
            gr.update(visible=False, value=None),
            gr.update(visible=False),
            "",
            None,
        )

    try:
        result, backend = inspect_image(data, filename=os.path.basename(filepath))
    except InspectError as exc:
        return (
            _error_card(str(exc), exc.kind),
            gr.update(visible=False),
            gr.update(visible=False, value=None),
            gr.update(visible=False),
            "",
            None,
        )

    card = render_lineage_html(result, backend.detail)
    graph_path = render_graph_image(result)
    mermaid = render_mermaid(result)

    return (
        card,
        gr.update(visible=True),
        gr.update(visible=graph_path is not None, value=graph_path),
        gr.update(visible=True),
        mermaid,
        result.to_dict(),
    )


def build_demo() -> gr.Blocks:
    with gr.Blocks(title=f"{config.NODE_NAME} · {config.BRAND}") as demo:
        gr.Markdown(HEADER_MD)
        gr.HTML(PRIVACY_HTML)

        with gr.Row(equal_height=False):
            with gr.Column(scale=1):
                file_in = gr.File(
                    label="Drop a ComfyUI-generated PNG",
                    file_types=[".png"],
                    file_count="single",
                    type="filepath",
                )
                preview = gr.Image(
                    label="Preview",
                    interactive=False,
                    height=280,
                )
                gr.Examples(
                    examples=[[EXAMPLE_IMAGE]],
                    inputs=[file_in],
                    label="Example (a demo image with a real embedded workflow)",
                )

            with gr.Column(scale=1):
                result_html = gr.HTML(_EMPTY_CARD)
                cta = gr.HTML(cta_html(), visible=False)
                graph_img = gr.Image(
                    label="Workflow graph",
                    visible=False,
                    interactive=False,
                )
                with gr.Accordion("Details — Mermaid diagram & raw data", open=False, visible=False) as details:
                    gr.Markdown(
                        "Paste the Mermaid below into [mermaid.live](https://mermaid.live) "
                        "for a shareable diagram. The raw data is the exact contract the "
                        "node/endpoint returns."
                    )
                    mermaid_box = gr.Code(label="Mermaid (graph LR)", language="markdown")
                    raw_json = gr.JSON(label="Recovered lineage (contract v0)")

        outputs = [result_html, cta, graph_img, details, mermaid_box, raw_json]

        file_in.change(on_inspect, inputs=[file_in], outputs=outputs)
        file_in.change(lambda p: p, inputs=[file_in], outputs=[preview])

        gr.Markdown(
            f"_{config.NODE_NAME} reads the workflow ComfyUI embeds in the saved PNG. "
            "No execution hooks, no model weights, nothing stored._"
        )

    return demo


if __name__ == "__main__":
    build_demo().queue().launch(theme=THEME)
