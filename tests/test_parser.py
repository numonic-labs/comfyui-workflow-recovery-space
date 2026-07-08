"""
Tests for the standalone parser, backend selector, and contract normalisation.

Runnable two ways:
    python tests/test_parser.py     # plain asserts, no pytest needed
    pytest tests/test_parser.py
"""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import zlib

# Make the app modules importable when run from the repo root or tests/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from comfy_metadata import NoComfyMetadata, inspect_bytes, read_png_text_chunks
from contract import InspectResult
from inspect_client import InspectError, inspect_image

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "..", "examples", "demo-portrait.png")


def _png_with(chunks: dict[str, str], compress: str | None = None) -> bytes:
    """Build a tiny PNG carrying the given text chunks (tEXt or zTXt)."""
    img = Image.new("RGB", (4, 4), (10, 20, 30))
    meta = PngInfo()
    for k, v in chunks.items():
        # zTXt=True forces compression; Pillow picks tEXt/zTXt by size otherwise.
        meta.add_text(k, v, zip=(compress == "zTXt"))
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=meta)
    return buf.getvalue()


def test_demo_happy_path():
    res = inspect_bytes(open(DEMO, "rb").read())
    assert res.recovered is True
    assert res.source == "comfyui"
    assert res.seed == 852345923011
    assert res.sampler == "dpmpp_2m"
    assert [m.name for m in res.models] == ["sd_xl_base_1.0.safetensors"]
    assert res.models[0].type == "checkpoint"
    assert res.loras[0].name == "add_detail_xl.safetensors"
    assert res.loras[0].strength_model == 0.7
    # positive/negative disambiguated by tracing the KSampler links
    assert "lighthouse keeper" in res.prompts.positive
    assert "blurry" in res.prompts.negative
    assert res.workflow_graph["node_count"] == 8
    assert len(res.workflow_graph["connections"]) == 11


def test_positive_negative_via_sampler_links_not_order():
    # negative CLIPTextEncode declared BEFORE positive; link tracing must still
    # assign them correctly (order/title must not decide it).
    graph = {
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "ugly, deformed"}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "a serene mountain lake"}},
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": 42, "sampler_name": "euler",
                "positive": ["6", 0], "negative": ["7", 0],
            },
        },
    }
    png = _png_with({"prompt": json.dumps(graph)})
    res = inspect_bytes(png)
    assert res.prompts.positive == "a serene mountain lake"
    assert res.prompts.negative == "ugly, deformed"
    assert res.seed == 42 and res.sampler == "euler"


def test_ztxt_compressed_chunk_roundtrip():
    # A large-ish workflow forces/permits zlib compression; the stdlib reader
    # must inflate it (some libraries silently drop compressed chunks).
    graph = {"1": {"class_type": "CheckpointLoaderSimple",
                   "inputs": {"ckpt_name": "big.safetensors", "pad": "x" * 5000}}}
    png = _png_with({"prompt": json.dumps(graph)}, compress="zTXt")
    chunks = read_png_text_chunks(png)
    assert "prompt" in chunks
    res = inspect_bytes(png)
    assert res.models[0].name == "big.safetensors"


def test_ui_workflow_fallback():
    ui = {
        "nodes": [
            {"id": 4, "type": "CheckpointLoaderSimple", "widgets_values": ["dreamshaper.safetensors"]},
            {"id": 6, "type": "CLIPTextEncode", "title": "Positive", "widgets_values": ["a red fox"]},
            {"id": 7, "type": "CLIPTextEncode", "title": "Negative", "widgets_values": ["blurry"]},
            {"id": 3, "type": "KSampler", "widgets_values": [123, "randomize", 20, 7.0, "euler", "normal", 1.0]},
        ],
        "links": [[1, 4, 0, 3, 0, "MODEL"], [2, 6, 0, 3, 1, "CONDITIONING"]],
    }
    png = _png_with({"workflow": json.dumps(ui)})  # no "prompt" chunk
    res = inspect_bytes(png)
    assert res.recovered is True
    assert res.models[0].name == "dreamshaper.safetensors"
    assert res.prompts.positive == "a red fox"
    assert res.prompts.negative == "blurry"
    assert res.sampler == "euler"
    assert any("best-effort" in w for w in res.warnings)


def test_flux_custom_sampling_seed_and_sampler():
    # Modern custom-sampling workflows (Flux/SDXL) keep seed/sampler on linked
    # RandomNoise / KSamplerSelect nodes, not on the sampler node itself.
    graph = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux1-dev.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "a glass greenhouse at dawn"}},
        "4": {"class_type": "RandomNoise", "inputs": {"noise_seed": 424242}},
        "5": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "dpmpp_2m"}},
        "7": {"class_type": "SamplerCustomAdvanced",
              "inputs": {"noise": ["4", 0], "sampler": ["5", 0]}},
    }
    res = inspect_bytes(_png_with({"prompt": json.dumps(graph)}))
    assert res.seed == 424242
    assert res.sampler == "dpmpp_2m"
    assert res.prompts.positive == "a glass greenhouse at dawn"


def test_no_metadata_raises_422():
    png = _png_with({})  # a valid PNG with no comfy chunks
    try:
        inspect_bytes(png)
        assert False, "expected NoComfyMetadata"
    except NoComfyMetadata:
        pass


def test_non_png_raises_valueerror():
    try:
        read_png_text_chunks(b"not a png")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_inspect_image_maps_errors():
    # non-PNG -> unsupported
    try:
        inspect_image(b"nope")
        assert False
    except InspectError as e:
        assert e.kind == "unsupported"
    # plain PNG -> no_metadata
    try:
        inspect_image(_png_with({}))
        assert False
    except InspectError as e:
        assert e.kind == "no_metadata"


def test_hostile_metadata_rendering_is_sanitized():
    # Node types and prompt text come from the uploaded file: the HTML card
    # must escape markup, and the Mermaid diagram must stay syntactically valid
    # (no raw quotes/angle brackets in quoted labels).
    from render import render_lineage_html, render_mermaid

    hostile = {
        "1": {"class_type": 'Evil"Node<script>alert(1)</script>',
              "inputs": {"text": '<img src=x onerror=alert(1)>'}},
        "2": {"class_type": "KSampler",
              "inputs": {"seed": 1, "sampler_name": "euler", "positive": ["1", 0]}},
    }
    res = inspect_bytes(_png_with({"prompt": json.dumps(hostile)}))

    card = render_lineage_html(res, "test")
    assert "<script>" not in card
    assert "<img" not in card  # escaped to &lt;img

    mm = render_mermaid(res)
    for line in mm.splitlines()[1:]:
        if '["' in line:
            label = line.split('["', 1)[1].rsplit('"]', 1)[0]
            assert '"' not in label and "<" not in label and ">" not in label


def test_contract_from_api_tolerant():
    payload = {
        "source": "comfyui",
        "recovered": True,
        "models": ["just_a_name.safetensors", {"type": "vae", "name": "v.pt"}],
        "loras": ["lora_a.safetensors"],
        "prompts": {"positive": "hi"},
        # workflow_graph / seed / sampler / custom_nodes omitted on purpose
        "unknown_future_key": {"a": 1},
    }
    res = InspectResult.from_api(payload)
    assert res.recovered is True
    assert res.models[0].name == "just_a_name.safetensors"
    assert res.models[0].type == "checkpoint"  # bare string default
    assert res.models[1].type == "vae"
    assert res.loras[0].name == "lora_a.safetensors"
    assert res.prompts.positive == "hi"
    assert res.workflow_graph == {} and res.custom_nodes == []


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  PASS {t.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  FAIL {t.__name__}: {exc.__class__.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if _run_all() else 0)
