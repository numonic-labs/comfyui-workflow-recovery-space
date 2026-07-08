"""
Minimal, self-contained ComfyUI metadata parser.

This is the *fallback* backend for the demo Space: when no hosted inspect
endpoint is configured, this module reads the ComfyUI metadata a generator
embeds in the saved PNG and decomposes it into the shared contract shape
(see contract.py). When the hosted endpoint IS configured, it is the single
source of truth and this module is unused.

It intentionally depends on nothing but the Python standard library:

  * a pure-stdlib PNG text-chunk reader (tEXt / zTXt / iTXt), so it recovers
    compressed chunks that some image libraries silently drop, and
  * a decomposition pass that mirrors the reference extraction engine's shape.

ComfyUI embeds two JSON blobs in the PNG:
  * "prompt"   — the resolved/API graph: {nodeId: {class_type, inputs, _meta}}
  * "workflow" — the UI graph: {nodes: [...], links: [...]}
The "prompt" (API) form is preferred; the UI form is a best-effort fallback.
"""

from __future__ import annotations

import json
import struct
import zlib
from typing import Any

from contract import (
    InspectResult,
    LoraRef,
    ModelRef,
    NodeRef,
    ConnectionRef,
    Prompts,
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Core ComfyUI node class_types. Anything outside this set is reported as a
# custom node. This is a heuristic (the authoritative custom-node list lives in
# the hosted engine); kept deliberately broad to avoid false positives.
_CORE_NODE_TYPES = {
    "KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced",
    "CheckpointLoaderSimple", "CheckpointLoader", "unCLIPCheckpointLoader",
    "CLIPTextEncode", "CLIPTextEncodeSDXL", "CLIPLoader", "DualCLIPLoader",
    "TripleCLIPLoader", "CLIPSetLastLayer",
    "VAEDecode", "VAEDecodeTiled", "VAEEncode", "VAEEncodeForInpaint",
    "VAELoader", "UNETLoader",
    "SaveImage", "PreviewImage", "LoadImage", "LoadImageMask",
    "LoraLoader", "LoraLoaderModelOnly",
    "ControlNetLoader", "ControlNetApply", "ControlNetApplyAdvanced",
    "EmptyLatentImage", "EmptySD3LatentImage", "LatentUpscale",
    "LatentUpscaleBy", "LatentFromBatch", "RepeatLatentBatch",
    "ImageScale", "ImageScaleBy", "ImageInvert", "ImageBatch",
    "ConditioningCombine", "ConditioningSetArea", "ConditioningSetMask",
    "ConditioningZeroOut", "ConditioningConcat", "ConditioningAverage",
    "BasicScheduler", "KSamplerSelect", "CFGGuider", "BasicGuider",
    "RandomNoise", "ModelSamplingSD3", "ModelSamplingFlux",
    "FluxGuidance", "EmptySD3LatentImage",
    "Note", "MarkdownNote", "PrimitiveNode", "Reroute",
}

_SAMPLER_TYPES = {
    "KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced",
}
_CHECKPOINT_TYPES = {"CheckpointLoaderSimple", "CheckpointLoader", "unCLIPCheckpointLoader"}
_LORA_TYPES = {"LoraLoader", "LoraLoaderModelOnly"}
_VAE_TYPES = {"VAELoader"}
_CONTROLNET_TYPES = {"ControlNetLoader"}

_NODE_CATEGORY = {
    **{t: "sampling" for t in _SAMPLER_TYPES},
    **{t: "loaders" for t in _CHECKPOINT_TYPES | _LORA_TYPES | _VAE_TYPES | _CONTROLNET_TYPES},
    "CLIPTextEncode": "conditioning",
    "CLIPTextEncodeSDXL": "conditioning",
    "ConditioningCombine": "conditioning",
    "ConditioningSetArea": "conditioning",
    "ConditioningSetMask": "conditioning",
    "VAEDecode": "image",
    "VAEEncode": "image",
    "ImageScale": "image",
    "ImageInvert": "image",
    "LatentUpscale": "image",
    "SaveImage": "io",
    "PreviewImage": "io",
    "LoadImage": "io",
    "EmptyLatentImage": "io",
    "EmptySD3LatentImage": "io",
    "ControlNetApply": "control",
}

# Input parameter names that indicate a model reference on a custom node.
_MODEL_PARAM_HINTS = (
    "ckpt_name", "checkpoint", "lora_name", "vae_name", "control_net_name",
    "unet_name", "clip_name", "model_name", "embedding",
)


class NoComfyMetadata(Exception):
    """Raised when a file carries no recoverable ComfyUI metadata (→ 422)."""


# ---------------------------------------------------------------------------
# PNG text-chunk reader (stdlib only)
# ---------------------------------------------------------------------------
def read_png_text_chunks(data: bytes) -> dict[str, str]:
    """Return {keyword: text} for every tEXt/zTXt/iTXt chunk in a PNG.

    Raises ValueError if the bytes are not a PNG.
    """
    if data[:8] != _PNG_SIGNATURE:
        raise ValueError("not a PNG file")

    chunks: dict[str, str] = {}
    offset = 8
    n = len(data)
    while offset + 8 <= n:
        (length,) = struct.unpack(">I", data[offset : offset + 4])
        ctype = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        offset += 12 + length  # length(4) + type(4) + data + crc(4)

        try:
            if ctype == b"tEXt":
                keyword, _, text = body.partition(b"\x00")
                chunks[keyword.decode("latin-1")] = text.decode("latin-1")
            elif ctype == b"zTXt":
                keyword, _, rest = body.partition(b"\x00")
                # rest[0] = compression method (0 = zlib/deflate)
                compressed = rest[1:]
                text = zlib.decompress(compressed).decode("latin-1")
                chunks[keyword.decode("latin-1")] = text
            elif ctype == b"iTXt":
                keyword, _, rest = body.partition(b"\x00")
                comp_flag = rest[0] if rest else 0
                # rest[1] = compression method, then language_tag\0 translated\0 text
                after = rest[2:]
                _lang, _, after = after.partition(b"\x00")
                _trans, _, text_bytes = after.partition(b"\x00")
                if comp_flag == 1:
                    text = zlib.decompress(text_bytes).decode("utf-8", "replace")
                else:
                    text = text_bytes.decode("utf-8", "replace")
                chunks[keyword.decode("latin-1")] = text
        except (zlib.error, UnicodeDecodeError, IndexError):
            # Skip a malformed chunk rather than fail the whole read.
            continue

        if ctype == b"IEND":
            break
    return chunks


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def inspect_bytes(data: bytes) -> InspectResult:
    """Parse image bytes → InspectResult. Raises NoComfyMetadata (→422) or
    ValueError (unsupported media →415)."""
    text_chunks = read_png_text_chunks(data)  # ValueError if not a PNG

    prompt_raw = text_chunks.get("prompt")
    workflow_raw = text_chunks.get("workflow")

    if not prompt_raw and not workflow_raw:
        raise NoComfyMetadata("no ComfyUI 'prompt' or 'workflow' metadata in image")

    # Prefer the resolved API graph; fall back to the UI graph.
    if prompt_raw:
        try:
            api_graph = json.loads(prompt_raw)
            if _looks_like_api_graph(api_graph):
                return _decompose_api_graph(api_graph, had_ui=bool(workflow_raw))
        except (json.JSONDecodeError, TypeError):
            pass

    if workflow_raw:
        try:
            ui_graph = json.loads(workflow_raw)
            return _decompose_ui_graph(ui_graph)
        except (json.JSONDecodeError, TypeError):
            pass

    raise NoComfyMetadata("ComfyUI metadata present but could not be parsed")


def _looks_like_api_graph(obj: Any) -> bool:
    return isinstance(obj, dict) and any(
        isinstance(v, dict) and "class_type" in v for v in obj.values()
    )


# ---------------------------------------------------------------------------
# API ("prompt") graph decomposition — the primary, faithful path
# ---------------------------------------------------------------------------
def _is_connection(value: Any) -> bool:
    """A ComfyUI input link is [sourceNodeId, outputSlot]."""
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], (str, int))
        and isinstance(value[1], (int, float))
    )


def _s(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value:
        return _s(value[0])
    return None


def _num(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            f = float(value)
            return int(f) if f.is_integer() else f
        except ValueError:
            return None
    if isinstance(value, list) and value:
        return _num(value[0])
    return None


def _decompose_api_graph(graph: dict[str, Any], had_ui: bool) -> InspectResult:
    warnings: list[str] = []

    # --- nodes + connections ---
    nodes: list[NodeRef] = []
    connections: list[ConnectionRef] = []
    for node_id, node in graph.items():
        if not isinstance(node, dict):
            continue
        class_type = str(node.get("class_type", "Unknown"))
        title = (node.get("_meta") or {}).get("title") or class_type
        inputs = node.get("inputs") or {}
        params = {k: v for k, v in inputs.items() if not _is_connection(v)}
        is_custom = class_type not in _CORE_NODE_TYPES
        nodes.append(
            NodeRef(
                id=str(node_id),
                type=class_type,
                title=str(title),
                category=_NODE_CATEGORY.get(class_type, "custom"),
                is_custom=is_custom,
                parameters=params,
            )
        )
        for slot_name, value in inputs.items():
            if _is_connection(value):
                connections.append(
                    ConnectionRef(
                        source_node_id=str(value[0]),
                        target_node_id=str(node_id),
                        source_output_slot=str(value[1]),
                        target_input_slot=str(slot_name),
                    )
                )

    # --- prompts (trace sampler links first, then title heuristic) ---
    prompts = _extract_prompts_api(graph)

    # --- generation parameters (seed / sampler) ---
    # Classic workflows keep both on the KSampler node. Custom-sampling
    # workflows (Flux/SDXL SamplerCustomAdvanced) split them into linked
    # RandomNoise.noise_seed and KSamplerSelect.sampler_name nodes, so fall
    # back to scanning any node carrying those parameters.
    seed = None
    sampler = None
    for node in graph.values():
        if isinstance(node, dict) and node.get("class_type") in _SAMPLER_TYPES:
            ins = node.get("inputs") or {}
            seed = _num(ins.get("seed", ins.get("noise_seed")))
            sampler = _s(ins.get("sampler_name"))
            if seed is not None or sampler is not None:
                break
    if seed is None or sampler is None:
        for node in graph.values():
            if not isinstance(node, dict):
                continue
            ins = node.get("inputs") or {}
            if seed is None and "noise_seed" in ins:
                candidate = ins["noise_seed"]
                if not _is_connection(candidate):
                    seed = _num(candidate)
            if sampler is None and "sampler_name" in ins:
                candidate = ins["sampler_name"]
                if not _is_connection(candidate):
                    sampler = _s(candidate)
            if seed is not None and sampler is not None:
                break

    # --- models / loras ---
    models, loras = _extract_models_api(graph)

    # --- custom nodes ---
    custom_nodes = sorted({n.type for n in nodes if n.is_custom})
    if custom_nodes:
        warnings.append(
            "Custom-node detection is heuristic in standalone mode; the hosted "
            "engine resolves the authoritative custom-node list."
        )
    if had_ui:
        warnings.append("Read from the resolved 'prompt' graph (UI 'workflow' graph also present).")

    return InspectResult(
        source="comfyui",
        recovered=True,
        workflow_graph={
            "nodes": [n.to_dict() for n in nodes],
            "connections": [c.to_dict() for c in connections],
            "node_count": len(nodes),
        },
        prompts=prompts,
        models=models,
        loras=loras,
        custom_nodes=custom_nodes,
        seed=seed,
        sampler=sampler,
        warnings=warnings,
    )


def _extract_prompts_api(graph: dict[str, Any]) -> Prompts:
    def text_of(node_id: str) -> str | None:
        node = graph.get(str(node_id))
        if not isinstance(node, dict):
            return None
        ins = node.get("inputs") or {}
        for key in ("text", "text_g", "text_l", "prompt", "positive"):
            val = ins.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        return None

    positive = None
    negative = None

    # 1) Trace from a sampler node's positive/negative conditioning links.
    for node in graph.values():
        if not isinstance(node, dict) or node.get("class_type") not in _SAMPLER_TYPES:
            continue
        ins = node.get("inputs") or {}
        pos_link = ins.get("positive")
        neg_link = ins.get("negative")
        if _is_connection(pos_link):
            positive = positive or text_of(str(pos_link[0]))
        if _is_connection(neg_link):
            negative = negative or text_of(str(neg_link[0]))
        if positive or negative:
            break

    # 2) Title heuristic fallback over CLIPTextEncode nodes.
    if positive is None and negative is None:
        for node in graph.values():
            if not isinstance(node, dict) or node.get("class_type") != "CLIPTextEncode":
                continue
            text = (node.get("inputs") or {}).get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            title = ((node.get("_meta") or {}).get("title") or "").lower()
            if "negative" in title or title.endswith("neg"):
                negative = negative or text.strip()
            elif positive is None:
                positive = text.strip()

    return Prompts(positive=positive, negative=negative)


def _extract_models_api(graph: dict[str, Any]) -> tuple[list[ModelRef], list[LoraRef]]:
    models: list[ModelRef] = []
    loras: list[LoraRef] = []
    seen_models: set[tuple[str, str]] = set()

    for node_id, node in graph.items():
        if not isinstance(node, dict):
            continue
        ct = node.get("class_type", "")
        ins = node.get("inputs") or {}

        if ct in _CHECKPOINT_TYPES:
            name = _s(ins.get("ckpt_name"))
            if name and ("checkpoint", name) not in seen_models:
                models.append(ModelRef(type="checkpoint", name=name, node_id=str(node_id)))
                seen_models.add(("checkpoint", name))
        elif ct in _LORA_TYPES:
            name = _s(ins.get("lora_name"))
            if name:
                loras.append(
                    LoraRef(
                        name=name,
                        node_id=str(node_id),
                        strength_model=_num(ins.get("strength_model")),
                        strength_clip=_num(ins.get("strength_clip")),
                    )
                )
        elif ct in _VAE_TYPES:
            name = _s(ins.get("vae_name"))
            if name and ("vae", name) not in seen_models:
                models.append(ModelRef(type="vae", name=name, node_id=str(node_id)))
                seen_models.add(("vae", name))
        elif ct in _CONTROLNET_TYPES:
            name = _s(ins.get("control_net_name"))
            if name and ("controlnet", name) not in seen_models:
                models.append(ModelRef(type="controlnet", name=name, node_id=str(node_id)))
                seen_models.add(("controlnet", name))
        else:
            # Heuristic: model-like params on custom / API nodes.
            for pname, pval in ins.items():
                lname = pname.lower()
                if any(hint in lname for hint in _MODEL_PARAM_HINTS):
                    name = _s(pval)
                    if not name:
                        continue
                    mtype = (
                        "lora" if "lora" in lname
                        else "vae" if "vae" in lname
                        else "controlnet" if "control" in lname
                        else "checkpoint" if ("ckpt" in lname or "checkpoint" in lname)
                        else "other"
                    )
                    if mtype == "lora":
                        loras.append(LoraRef(name=name, node_id=str(node_id)))
                    elif (mtype, name) not in seen_models:
                        models.append(ModelRef(type=mtype, name=name, node_id=str(node_id)))
                        seen_models.add((mtype, name))

    return models, loras


# ---------------------------------------------------------------------------
# UI ("workflow") graph decomposition — best-effort fallback
# ---------------------------------------------------------------------------
def _decompose_ui_graph(graph: dict[str, Any]) -> InspectResult:
    raw_nodes = graph.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise NoComfyMetadata("UI workflow graph has no nodes")

    warnings = [
        "Read from the UI 'workflow' graph (no resolved 'prompt' graph present); "
        "values are positional and best-effort."
    ]

    nodes: list[NodeRef] = []
    for n in raw_nodes:
        if not isinstance(n, dict):
            continue
        ntype = str(n.get("type", "Unknown"))
        title = n.get("title") or ntype
        widgets = n.get("widgets_values")
        params = {"widgets_values": widgets} if widgets is not None else {}
        nodes.append(
            NodeRef(
                id=str(n.get("id", "?")),
                type=ntype,
                title=str(title),
                category=_NODE_CATEGORY.get(ntype, "custom"),
                is_custom=ntype not in _CORE_NODE_TYPES,
                parameters=params,
            )
        )

    # connections from links: [link_id, src_node, src_slot, dst_node, dst_slot, type]
    connections: list[ConnectionRef] = []
    for link in graph.get("links", []) or []:
        if isinstance(link, list) and len(link) >= 5:
            connections.append(
                ConnectionRef(
                    source_node_id=str(link[1]),
                    target_node_id=str(link[3]),
                    source_output_slot=str(link[2]),
                    target_input_slot=str(link[4]),
                    connection_type=str(link[5]) if len(link) >= 6 else "",
                )
            )

    # best-effort prompts/models from widgets_values (positional)
    positive = negative = None
    models: list[ModelRef] = []
    loras: list[LoraRef] = []
    seed = sampler = None
    for n in raw_nodes:
        if not isinstance(n, dict):
            continue
        ntype = n.get("type")
        w = n.get("widgets_values")
        title = (n.get("title") or "").lower()
        if ntype == "CLIPTextEncode" and isinstance(w, list) and w and isinstance(w[0], str):
            if "negative" in title:
                negative = negative or w[0].strip()
            elif positive is None:
                positive = w[0].strip()
        elif ntype in _CHECKPOINT_TYPES and isinstance(w, list) and w:
            name = _s(w[0])
            if name:
                models.append(ModelRef(type="checkpoint", name=name, node_id=str(n.get("id"))))
        elif ntype in _LORA_TYPES and isinstance(w, list) and w:
            name = _s(w[0])
            if name:
                loras.append(LoraRef(name=name, node_id=str(n.get("id"))))
        elif ntype in _SAMPLER_TYPES and isinstance(w, list) and w:
            seed = seed if seed is not None else _num(w[0])
            for item in w:
                if isinstance(item, str) and item in (
                    "euler", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde",
                    "dpmpp_3m_sde", "ddim", "uni_pc", "lms", "heun",
                ):
                    sampler = item
                    break

    custom_nodes = sorted({nd.type for nd in nodes if nd.is_custom})

    return InspectResult(
        source="comfyui",
        recovered=True,
        workflow_graph={
            "nodes": [nd.to_dict() for nd in nodes],
            "connections": [c.to_dict() for c in connections],
            "node_count": len(nodes),
        },
        prompts=Prompts(positive=positive, negative=negative),
        models=models,
        loras=loras,
        custom_nodes=custom_nodes,
        seed=seed,
        sampler=sampler,
        warnings=warnings,
    )
