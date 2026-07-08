<!-- ⚠️ INTERNAL STAGING NOTE — NOT FOR THE PUBLIC SPACE REPO.
     Handoff reference for wiring the hosted endpoint. Remove or scrub before the
     public push (see DEPLOY.md). The shippable code carries no internal refs. -->

# Inspect contract v0 (consumed by this Space)

This Space renders a single JSON shape — **contract v0** — regardless of whether
it came from the hosted inspect endpoint or the built-in standalone parser. `contract.py` is the typed mirror; `InspectResult.from_api`
is the one normalisation seam if the endpoint refines the wire shape at integration.

## Request

```
POST {INSPECT_ENDPOINT_URL}
Content-Type: multipart/form-data
  image=<the uploaded file>            # this Space sends multipart
# (the endpoint may also accept { "image_url": "..." } and an optional include_raw flag)
```

## Response

```jsonc
// 200 OK
{
  "source": "comfyui",
  "recovered": true,
  "workflow_graph": {
    "nodes": [
      { "id": "3", "type": "KSampler", "title": "KSampler",
        "category": "sampling", "is_custom": false, "parameters": { "steps": 30, "cfg": 6.5 } }
    ],
    "connections": [
      { "source_node_id": "11", "target_node_id": "3",
        "source_output_slot": "0", "target_input_slot": "model", "connection_type": "" }
    ],
    "node_count": 8
  },
  "prompts": { "positive": "…", "negative": "…", "raw": null },
  "models":  [ { "type": "checkpoint", "name": "sd_xl_base_1.0.safetensors", "node_id": "4" } ],
  "loras":   [ { "name": "add_detail_xl.safetensors", "node_id": "11",
                 "strength_model": 0.7, "strength_clip": 0.7 } ],
  "custom_nodes": [ "SomeCustomNode" ],
  "seed": 852345923011,
  "sampler": "dpmpp_2m",
  "warnings": [ "…" ]
}
```

Status codes the Space handles:

| Code | Meaning | UI behaviour |
| --- | --- | --- |
| `200` | Lineage recovered | Render the lineage card |
| `415` | Unsupported media | "upload the original PNG" message |
| `422` | No recoverable metadata | "no ComfyUI metadata found" message |
| 5xx / network | Endpoint unavailable | Fall back to the local parser (unless `INSPECT_STRICT_REMOTE=1`) |

## Tolerance

`InspectResult.from_api` ignores unknown keys and accepts either objects or bare
strings for `models`/`loras`, so a contract that grows at integration won't break
the demo. If the endpoint's field **names** differ from the above, adjust `from_api` only —
the renderer never touches the wire shape.
