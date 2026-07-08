---
title: Workflow Recovery
emoji: 🔍
colorFrom: indigo
colorTo: purple
sdk: gradio
sdk_version: 6.19.0
app_file: app.py
pinned: false
license: mit
short_description: Drop a ComfyUI image → recover its full workflow lineage
---

# Workflow Recovery — try before you install

**Drop in a ComfyUI-generated image → recover its full workflow lineage:** the
prompts, the checkpoint and VAE, every LoRA and its strength, the seed and
sampler, the custom nodes, and the workflow graph itself.

Reproducibility is the #1 ComfyUI pain. This Space is a *try-before-install*
demo of a free, open ComfyUI node that recovers that lineage from the metadata
ComfyUI already embeds in every saved PNG — **no execution hooks, no re-running
the graph, no model weights.**

## Try it

1. Drag a **ComfyUI-generated `.png`** onto the upload box (or click the bundled
   example, which carries a real embedded workflow).
2. Read back the recovered lineage — prompts, models, LoRAs, seed/sampler, and
   the graph.
3. Want it in your own ComfyUI, or archived automatically? See the CTA under the
   result.

> Upload the **original PNG**. Screenshots, JPEGs, and files re-exported by an
> image editor have had the workflow metadata stripped — there's nothing left to
> recover.

## 🔒 Privacy

Your image is processed **transiently** to read its embedded metadata and is
**never stored**. Nothing you upload is saved or logged, and your prompts —
which are yours — are never retained. This Space holds no secret and calls no
tracking service.

## How it works

The Space normalises everything to one small JSON contract (`contract.py`) and
renders it, regardless of which backend produced it:

- **Hosted mode (recommended):** when `INSPECT_ENDPOINT_URL` is set, the Space
  POSTs the image to a hosted *inspect* endpoint that runs the authoritative
  extraction engine and returns the contract. The engine stays private; the
  Space stays light. This is the single source of truth.
- **Standalone mode (default here):** with no endpoint configured, the Space
  reads the ComfyUI `prompt`/`workflow` PNG chunks itself using a dependency-free
  parser (`comfy_metadata.py`) and decomposes them into the same contract. This
  is what makes the demo runnable with zero backend — but it is a best-effort
  parser; the hosted engine is more complete (e.g. authoritative custom-node
  detection).

See **DEPLOY.md** for how to switch modes and which host to deploy under.

## Run locally

```bash
pip install -r requirements.txt
python app.py
```

Then open the printed local URL. To regenerate the bundled example image:

```bash
python examples/build_example.py
```

### Tests

```bash
pip install -r requirements-dev.txt   # adds hypothesis (test-only)
python tests/test_parser.py           # example-based (8 cases)
python tests/test_properties.py       # property-based (3 laws)
```

The property tests cover the invariant-shaped units: the PNG chunk reader is an
inverse/round-trip law (`read(embed(text)) == text` for tEXt and zTXt), the graph
decomposition obeys a conservation law (node count preserved; every checkpoint/
LoRA name surfaced), and the contract survives a `to_dict()`→`from_api()`
round-trip. Both suites run without pytest.

## Configuration

Everything brand- or backend-specific lives in `config.py` and can be overridden
with environment variables (set these as Space **Variables**/**Secrets**):

| Variable | Purpose |
| --- | --- |
| `INSPECT_ENDPOINT_URL` | Hosted inspect endpoint. Unset → standalone parser. |
| `INSPECT_STRICT_REMOTE` | `1` = surface endpoint errors instead of falling back to the local parser. |
| `INSPECT_TIMEOUT_S` | Endpoint request timeout (seconds). |
| `MAX_UPLOAD_MB` | Reject uploads larger than this. |
| `BRAND_NAME`, `NODE_NAME`, `TAGLINE` | Public copy. |
| `INSTALL_NODE_URL`, `SAVE_TO_BRAND_URL`, `LEARN_MORE_URL` | CTA links. |

## Files

| File | Role |
| --- | --- |
| `app.py` | Gradio UI + orchestration. |
| `config.py` | Branding, copy, and backend configuration (the only place product strings live). |
| `contract.py` | The shared inspect contract v0 (typed) + hosted-response normalisation. |
| `inspect_client.py` | Picks hosted endpoint vs local parser; one entry point. |
| `comfy_metadata.py` | Standalone stdlib ComfyUI PNG-metadata parser (the fallback backend). |
| `render.py` | The lineage card, workflow-graph image, and Mermaid diagram. |
| `examples/` | The bundled demo image + the workflow it embeds + its builder. |

## License

MIT — see [LICENSE](LICENSE).
