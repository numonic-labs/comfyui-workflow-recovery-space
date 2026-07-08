"""
Regenerate the demo image `demo-portrait.png` with real embedded ComfyUI
metadata, so the Space has a screenshot-worthy example that works with no
backend at all.

The image itself is a lightweight generated placeholder (no model weights
needed); what matters is that it carries a genuine ComfyUI `prompt` chunk
(the resolved/API graph in demo-workflow.json) plus a minimal `workflow`
(UI) chunk — exactly what a ComfyUI SaveImage node writes.

Run:  python examples/build_example.py
"""

from __future__ import annotations

import json
import math
import os

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW_JSON = os.path.join(HERE, "demo-workflow.json")
OUT_PNG = os.path.join(HERE, "demo-portrait.png")

WIDTH, HEIGHT = 832, 1216


def _placeholder_image() -> Image.Image:
    """A calm vertical gradient with a soft radial glow — evokes a portrait
    frame without shipping any real generated content."""
    img = Image.new("RGB", (WIDTH, HEIGHT))
    px = img.load()
    cx, cy = WIDTH * 0.5, HEIGHT * 0.42
    max_d = math.hypot(WIDTH, HEIGHT)
    for y in range(HEIGHT):
        for x in range(0, WIDTH, 1):
            t = y / HEIGHT
            # base vertical gradient: deep indigo → slate
            r = int(18 + 24 * t)
            g = int(20 + 30 * t)
            b = int(45 + 40 * t)
            # radial warm glow near upper-centre (the "subject")
            d = math.hypot(x - cx, y - cy) / max_d
            glow = max(0.0, 1.0 - d * 2.2)
            r = min(255, int(r + glow * 150))
            g = min(255, int(g + glow * 110))
            b = min(255, int(b + glow * 60))
            px[x, y] = (r, g, b)
    return img


def _annotate(img: Image.Image) -> None:
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 40)
        small = ImageFont.truetype("DejaVuSans.ttf", 24)
    except OSError:
        font = ImageFont.load_default()
        small = ImageFont.load_default()
    draw.text((40, HEIGHT - 130), "DEMO IMAGE", font=font, fill=(226, 232, 240))
    draw.text(
        (40, HEIGHT - 78),
        "carries a real embedded ComfyUI workflow",
        font=small,
        fill=(148, 163, 184),
    )


def _minimal_ui_workflow(api_graph: dict) -> dict:
    """A tiny UI-format graph so the file mimics a real ComfyUI export, which
    embeds BOTH `prompt` (API) and `workflow` (UI)."""
    nodes = []
    for node_id, node in api_graph.items():
        nodes.append(
            {
                "id": int(node_id) if str(node_id).isdigit() else node_id,
                "type": node.get("class_type"),
                "title": (node.get("_meta") or {}).get("title"),
            }
        )
    return {"last_node_id": len(nodes), "nodes": nodes, "links": [], "version": 0.4}


def main() -> None:
    with open(WORKFLOW_JSON, "r", encoding="utf-8") as fh:
        api_graph = json.load(fh)

    img = _placeholder_image()
    _annotate(img)

    meta = PngInfo()
    meta.add_text("prompt", json.dumps(api_graph, separators=(",", ":")))
    meta.add_text("workflow", json.dumps(_minimal_ui_workflow(api_graph), separators=(",", ":")))

    img.save(OUT_PNG, pnginfo=meta)
    print(f"wrote {OUT_PNG} ({os.path.getsize(OUT_PNG) / 1024:.0f} KB) with embedded ComfyUI metadata")


if __name__ == "__main__":
    main()
