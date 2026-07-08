"""
Property-based tests (hypothesis) for the invariant-shaped units.

Phase 0 gate decision (test-infrastructure skill): these three units enforce
laws that must hold for ALL inputs, and a silent violation is costly:

  * read_png_text_chunks  — round-trip/inverse: read(embed(text)) == text.
                            Breaks silently = the demo can't read real ComfyUI PNGs.
  * inspect_bytes         — conservation: node_count == |graph|; every checkpoint
                            /LoRA name is surfaced; custom_nodes are exactly the
                            non-core types (disjoint from core).
  * InspectResult round-trip — inverse: from_api(res.to_dict()) preserves the
                            contract fields. Drift breaks the hosted-endpoint path.

Example-only (PBT deliberately skipped): _num/_s glue (type-branch), positive/
negative disambiguation (topology heuristic, no universal law — covered by an
order-independence example in test_parser.py), and render/app HTML (non-invariant).

Runnable: python tests/test_properties.py  (or pytest tests/test_properties.py)
"""

from __future__ import annotations

import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hypothesis import example, given, settings
from hypothesis import strategies as st
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from comfy_metadata import inspect_bytes, read_png_text_chunks
from contract import InspectResult, LoraRef, ModelRef, Prompts

_CORE = {
    "CheckpointLoaderSimple", "LoraLoader", "CLIPTextEncode", "KSampler",
    "VAEDecode", "VAELoader", "EmptyLatentImage", "SaveImage",
}

# PNG tEXt keywords: 1–79 latin-1 chars, no null; keep to a safe alphabet.
_keyword = st.text(
    alphabet=st.characters(min_codepoint=48, max_codepoint=122,
                           whitelist_categories=("Ll", "Lu", "Nd")),
    min_size=1, max_size=40,
).filter(lambda s: s.strip() == s and s.lower() not in ("", ))
# Chunk text: printable ASCII (ComfyUI embeds ASCII JSON). No NULs (illegal in tEXt).
_chunk_text = st.text(
    alphabet=st.characters(min_codepoint=32, max_codepoint=126), max_size=4000
)


def _png_with(chunks: dict[str, str], compress: bool = False) -> bytes:
    img = Image.new("RGB", (2, 2), (0, 0, 0))
    meta = PngInfo()
    for k, v in chunks.items():
        meta.add_text(k, v, zip=compress)
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=meta)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1) PNG chunk round-trip (tEXt and zTXt)
# ---------------------------------------------------------------------------
@given(keyword=_keyword, text=_chunk_text, compress=st.booleans())
@example(keyword="prompt", text='{"1":{"class_type":"KSampler"}}', compress=True)
@example(keyword="workflow", text="a" * 3000, compress=False)
@settings(max_examples=200)
def test_png_text_chunk_roundtrip(keyword: str, text: str, compress: bool):
    png = _png_with({keyword: text}, compress=compress)
    chunks = read_png_text_chunks(png)
    assert chunks.get(keyword) == text, (
        f"round-trip failed (compress={compress}, kw={keyword!r})"
    )


# ---------------------------------------------------------------------------
# 2) Decomposition conservation laws
# ---------------------------------------------------------------------------
def _node_strategy(node_id: int):
    """One ComfyUI API-format node of a random known/custom kind."""
    name = st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122),
                   min_size=1, max_size=12)
    ckpt = st.builds(lambda n: ("CheckpointLoaderSimple",
                                {"ckpt_name": f"{n}.safetensors"}), name)
    lora = st.builds(lambda n: ("LoraLoader",
                                {"lora_name": f"{n}.safetensors",
                                 "strength_model": 0.8, "model": ["0", 0]}), name)
    clip = st.builds(lambda n: ("CLIPTextEncode", {"text": n}), name)
    ksampler = st.just(("KSampler", {"seed": 7, "sampler_name": "euler"}))
    custom = st.builds(lambda n: (f"Custom_{n}", {"foo": 1}), name)
    return st.one_of(ckpt, lora, clip, ksampler, custom)


@st.composite
def _api_graph(draw):
    n = draw(st.integers(min_value=1, max_value=12))
    graph = {}
    for i in range(n):
        class_type, inputs = draw(_node_strategy(i))
        graph[str(i)] = {"class_type": class_type, "inputs": inputs}
    return graph


@given(graph=_api_graph())
@settings(max_examples=200)
def test_decomposition_conservation(graph):
    png = _png_with({"prompt": json.dumps(graph)})
    res = inspect_bytes(png)

    # node_count conservation
    assert res.workflow_graph["node_count"] == len(graph)
    assert len(res.workflow_graph["nodes"]) == len(graph)

    # every declared checkpoint / lora name is surfaced
    want_ckpts = {
        v["inputs"]["ckpt_name"]
        for v in graph.values()
        if v["class_type"] == "CheckpointLoaderSimple"
    }
    got_ckpts = {m.name for m in res.models if m.type == "checkpoint"}
    assert want_ckpts <= got_ckpts

    want_loras = {
        v["inputs"]["lora_name"]
        for v in graph.values()
        if v["class_type"] == "LoraLoader"
    }
    got_loras = {lo.name for lo in res.loras}
    assert want_loras <= got_loras

    # custom_nodes are disjoint from core types, and every Custom_* node present
    # (non-core by construction) is reported.
    present_types = {v["class_type"] for v in graph.values()}
    assert set(res.custom_nodes).isdisjoint(_CORE)
    for t in present_types:
        if t.startswith("Custom_"):
            assert t in res.custom_nodes


# ---------------------------------------------------------------------------
# 3) Contract to_dict() -> from_api() inverse
# ---------------------------------------------------------------------------
_model = st.builds(
    ModelRef,
    type=st.sampled_from(["checkpoint", "vae", "controlnet", "other"]),
    name=st.text(min_size=1, max_size=30),
    node_id=st.one_of(st.none(), st.text(min_size=1, max_size=4)),
)
_lora = st.builds(
    LoraRef,
    name=st.text(min_size=1, max_size=30),
    node_id=st.one_of(st.none(), st.text(min_size=1, max_size=4)),
    strength_model=st.one_of(st.none(), st.floats(-2, 2, allow_nan=False)),
    strength_clip=st.one_of(st.none(), st.floats(-2, 2, allow_nan=False)),
)


@given(
    recovered=st.booleans(),
    models=st.lists(_model, max_size=5),
    loras=st.lists(_lora, max_size=5),
    positive=st.one_of(st.none(), st.text(max_size=50)),
    negative=st.one_of(st.none(), st.text(max_size=50)),
    seed=st.one_of(st.none(), st.integers(-(2**40), 2**40)),
    sampler=st.one_of(st.none(), st.text(max_size=20)),
    custom_nodes=st.lists(st.text(min_size=1, max_size=20), max_size=5),
)
@settings(max_examples=200)
def test_contract_roundtrip(recovered, models, loras, positive, negative, seed, sampler, custom_nodes):
    original = InspectResult(
        recovered=recovered,
        models=models,
        loras=loras,
        prompts=Prompts(positive=positive, negative=negative),
        seed=seed,
        sampler=sampler,
        custom_nodes=custom_nodes,
    )
    back = InspectResult.from_api(original.to_dict())

    assert back.recovered == recovered
    assert back.source == original.source
    assert [(m.type, m.name, m.node_id) for m in back.models] == [
        (m.type, m.name, m.node_id) for m in models
    ]
    assert [(lo.name, lo.node_id, lo.strength_model, lo.strength_clip) for lo in back.loras] == [
        (lo.name, lo.node_id, lo.strength_model, lo.strength_clip) for lo in loras
    ]
    assert back.prompts.positive == positive
    assert back.prompts.negative == negative
    assert back.seed == seed
    assert back.sampler == sampler
    assert back.custom_nodes == custom_nodes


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
    print(f"\n{len(tests) - failed}/{len(tests)} property tests passed")
    return failed


if __name__ == "__main__":
    sys.exit(1 if _run_all() else 0)
