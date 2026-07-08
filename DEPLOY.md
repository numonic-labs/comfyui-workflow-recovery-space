# Deploy note — Workflow Recovery HF Space

This Space is **built and staged, not deployed.** Deployment (creating the HF
Space, going public) is a human-gated action. This note is what a deployer needs.

## Decisions needed before deploy

1. **Which Hugging Face org/account hosts the Space?**
   - **Personal account** — fastest, fine for a private soft-launch / preview.
   - **A `numonic-labs` HF org (recommended for public)** — the artifact is
     company-owned and matches the OSS-home policy for the node repo (public
     OSS under the company org). If no `numonic-labs` HF org exists yet, create
     one; the Space and the ComfyUI node repo should share the same public home.
   - _Recommendation:_ create/use a **`numonic-labs` HF org** for the public
     Space so branding, ownership, and the node repo line up.

2. **Backend: hosted inspect endpoint vs bundled standalone parser.**
   - **Hosted endpoint (recommended)** — set `INSPECT_ENDPOINT_URL` to the
     deployed `POST …/comfy-inspect` service. The private extraction engine
     becomes the single source of truth; the demo and the shipped node agree
     by construction.
   - **Standalone parser (default when the var is unset)** — the Space reads PNG
     metadata itself. Great for a zero-dependency demo *today*, but it is a
     best-effort parser (e.g. custom-node detection is heuristic). Ship this only
     as an interim until the hosted endpoint is live, then set the env var.
   - _Recommendation:_ launch pointing at the hosted inspect endpoint once
     available; keep the standalone parser as the resilient fallback (it
     already is — see `INSPECT_STRICT_REMOTE`).

## Wiring the hosted endpoint

Set a Space **Variable** (not a secret — it's a public URL):

```
INSPECT_ENDPOINT_URL = https://<inspect-endpoint-host>/v1/comfy-inspect
```

That's the only wiring required. The request/response shape the Space expects is
pinned in **CONTRACT.md**; if the endpoint's field names drift, adjust
`InspectResult.from_api` in `contract.py` — nothing else.

Optional tuning (Space Variables):

- `INSPECT_STRICT_REMOTE=1` — surface endpoint errors instead of silently
  falling back to the local parser (use once the endpoint is the intended path).
- `INSPECT_TIMEOUT_S`, `MAX_UPLOAD_MB` — request timeout and upload cap.

## Secrets

**None required.** This Space holds no secret: the inspect endpoint is
unauthenticated/read-only, and the authenticated "save" funnel is a *separate*
surface owned by the node, not this demo. If a future variant needs an
anonymous rate-limit key, add it as a Space **Secret** and read it in
`inspect_client.py` — do not commit it.

## CTA links (set before public launch)

The install/save buttons use placeholders in `config.py`. Override per-Space:

```
INSTALL_NODE_URL   = https://github.com/numonic-labs/comfyui-workflow-recovery
SAVE_TO_BRAND_URL  = https://numonic.ai/<node-landing>
```

Humans post these; the node repo + landing page must exist first.

## Deploy steps (when go-public is approved)

1. Create the Space under the chosen HF org: **SDK = Gradio**, hardware **CPU
   basic** is enough (no GPU — nothing is generated).
2. Push these files. `README.md`'s YAML frontmatter (`sdk_version: 6.19.0`,
   `app_file: app.py`) configures the Space; `packages.txt` installs the
   `graphviz` binary for the DAG image (the app degrades to Mermaid without it).
3. Set `INSPECT_ENDPOINT_URL` (+ CTA link vars) as Space Variables.
4. Confirm the example renders and a real ComfyUI PNG round-trips.
5. Only then flip visibility to **public**.

## Pre-public checklist

- [x] IP disclosure review passed (2026-07-08) — no internal paths or capability
      codes ship. (Product/brand strings are confined to `config.py`, `README.md`,
      this file.)
- [x] This demo Space repo is public at `github.com/numonic-labs/comfyui-workflow-recovery-space`.
      A *separate* repo hosts the actual ComfyUI custom-node package
      (Registry-distributable) — not this repo, per the Space-only scope
      decision. CTA links (`INSTALL_NODE_URL`) point at that repo once it's live.
- [ ] Backend decision made (`INSPECT_ENDPOINT_URL` set, or standalone accepted).
- [ ] HF org chosen and Space created there.
- [x] License chosen: **MIT** — see [LICENSE](LICENSE).
