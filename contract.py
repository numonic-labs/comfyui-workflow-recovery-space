"""
Shared "inspect" contract v0 — the response shape the demo Space consumes.

This mirrors the contract pinned by the hosted inspect endpoint:

    POST /v1/comfy-inspect   (multipart image | {image_url})  [+ include_raw]
    200 -> { source:"comfyui", recovered:bool, workflow_graph:{...},
             prompts:{positive,negative,raw?}, models:[...], loras:[...],
             custom_nodes:[...], seed?, sampler?, warnings:[...] }
    415 unsupported media · 422 no-recoverable-metadata

The Space renders this shape whether it came from the hosted endpoint (JSON
over HTTP) or from the local fallback parser (comfy_metadata.py). Keeping one
typed shape here means the UI code never has to care which backend produced it.

If the endpoint refines the wire contract at integration, adjust `InspectResult.from_api`
(the single normalisation seam) — the renderer stays untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelRef:
    type: str  # checkpoint | vae | controlnet | other
    name: str
    node_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "name": self.name, "node_id": self.node_id}


@dataclass
class LoraRef:
    name: str
    node_id: str | None = None
    strength_model: float | int | None = None
    strength_clip: float | int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "node_id": self.node_id,
            "strength_model": self.strength_model,
            "strength_clip": self.strength_clip,
        }


@dataclass
class NodeRef:
    id: str
    type: str
    title: str
    category: str
    is_custom: bool
    parameters: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "title": self.title,
            "category": self.category,
            "is_custom": self.is_custom,
            "parameters": self.parameters,
        }


@dataclass
class ConnectionRef:
    source_node_id: str
    target_node_id: str
    source_output_slot: str = ""
    target_input_slot: str = ""
    connection_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "source_output_slot": self.source_output_slot,
            "target_input_slot": self.target_input_slot,
            "connection_type": self.connection_type,
        }


@dataclass
class Prompts:
    positive: str | None = None
    negative: str | None = None
    raw: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"positive": self.positive, "negative": self.negative, "raw": self.raw}


@dataclass
class InspectResult:
    source: str = "comfyui"
    recovered: bool = False
    workflow_graph: dict[str, Any] = field(default_factory=dict)
    prompts: Prompts = field(default_factory=Prompts)
    models: list[ModelRef] = field(default_factory=list)
    loras: list[LoraRef] = field(default_factory=list)
    custom_nodes: list[str] = field(default_factory=list)
    seed: float | int | None = None
    sampler: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "recovered": self.recovered,
            "workflow_graph": self.workflow_graph,
            "prompts": self.prompts.to_dict(),
            "models": [m.to_dict() for m in self.models],
            "loras": [l.to_dict() for l in self.loras],
            "custom_nodes": self.custom_nodes,
            "seed": self.seed,
            "sampler": self.sampler,
            "warnings": self.warnings,
        }

    @classmethod
    def from_api(cls, payload: dict[str, Any]) -> "InspectResult":
        """Normalise a hosted-endpoint JSON response into this typed shape.

        Tolerant of missing/extra keys so a contract that grows at integration
        does not break the demo.
        """
        prompts_raw = payload.get("prompts") or {}
        models_raw = payload.get("models") or []
        loras_raw = payload.get("loras") or []

        def _model(m: Any) -> ModelRef:
            if isinstance(m, str):
                return ModelRef(type="checkpoint", name=m)
            return ModelRef(
                type=str(m.get("type", "other")),
                name=str(m.get("name", "")),
                node_id=m.get("node_id"),
            )

        def _lora(x: Any) -> LoraRef:
            if isinstance(x, str):
                return LoraRef(name=x)
            return LoraRef(
                name=str(x.get("name", "")),
                node_id=x.get("node_id"),
                strength_model=x.get("strength_model"),
                strength_clip=x.get("strength_clip"),
            )

        return cls(
            source=str(payload.get("source", "comfyui")),
            recovered=bool(payload.get("recovered", False)),
            workflow_graph=payload.get("workflow_graph") or {},
            prompts=Prompts(
                positive=prompts_raw.get("positive"),
                negative=prompts_raw.get("negative"),
                raw=prompts_raw.get("raw"),
            ),
            models=[_model(m) for m in models_raw],
            loras=[_lora(x) for x in loras_raw],
            custom_nodes=list(payload.get("custom_nodes") or []),
            seed=payload.get("seed"),
            sampler=payload.get("sampler"),
            warnings=list(payload.get("warnings") or []),
        )
