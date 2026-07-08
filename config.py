"""
Branding, copy, and backend configuration for the Workflow Recovery demo Space.

Everything a deployer might want to change lives here so the rest of the code
stays project-agnostic. All values can be overridden by environment variables
(set them as Space "Variables" / "Secrets" on Hugging Face) without editing code.

NOTE (ip-disclosure): this file is the ONLY place product/brand strings live.
The parsing/rendering modules carry no brand names or internal paths, so an
`ip-disclosure-review` only has to clear this file, the README, and DEPLOY.md.
"""

from __future__ import annotations

import os


def _env(name: str, default: str) -> str:
    val = os.environ.get(name)
    return val if val not in (None, "") else default


# ---------------------------------------------------------------------------
# Backend: the hosted "inspect" endpoint (contract v0).
# ---------------------------------------------------------------------------
# When INSPECT_ENDPOINT_URL is set, the Space POSTs the uploaded image to it and
# renders whatever the endpoint returns (single source of truth = the private
# extraction engine). When it is NOT set, the Space falls back to a minimal,
# self-contained PNG-metadata parser so the demo still runs today. See DEPLOY.md.
INSPECT_ENDPOINT_URL = _env("INSPECT_ENDPOINT_URL", "").strip()

# If the hosted endpoint is configured but unreachable, fall back to the local
# parser instead of showing an error (keeps a live demo resilient). Set
# INSPECT_STRICT_REMOTE=1 to surface endpoint errors instead of falling back.
STRICT_REMOTE = _env("INSPECT_STRICT_REMOTE", "0") == "1"

# Network timeout (seconds) for the hosted endpoint call.
REMOTE_TIMEOUT_S = float(_env("INSPECT_TIMEOUT_S", "20"))

# Upper bound on accepted upload size (MB) — transient-only, but bound it anyway.
MAX_UPLOAD_MB = float(_env("MAX_UPLOAD_MB", "40"))


# ---------------------------------------------------------------------------
# Branding & copy (public-facing).
# ---------------------------------------------------------------------------
BRAND = _env("BRAND_NAME", "Numonic")
NODE_NAME = _env("NODE_NAME", "Workflow Recovery")
TAGLINE = _env(
    "TAGLINE",
    "Drop in a generated image — recover its full ComfyUI workflow, prompts, models, LoRAs and custom nodes.",
)

# CTA link placeholders. Humans wire the real URLs before go-public and post at
# every public touchpoint. Override via env on the Space.
INSTALL_NODE_URL = _env(
    "INSTALL_NODE_URL", "https://github.com/numonic-labs/comfyui-workflow-recovery"
)
SAVE_TO_BRAND_URL = _env("SAVE_TO_BRAND_URL", "https://numonic.ai/comfyui-node")
LEARN_MORE_URL = _env("LEARN_MORE_URL", "https://numonic.ai")

# One-line CTA shown under every result. {brand} is substituted.
CTA_LINE = _env(
    "CTA_LINE",
    "Install the node in ComfyUI to recover lineage locally · save & sync your lineage to {brand}",
).format(brand=BRAND)

# Privacy copy — surfaced prominently. The demo processes the image transiently.
PRIVACY_LINE = _env(
    "PRIVACY_LINE",
    "Your image is processed transiently to read its embedded metadata and is "
    "never stored. Nothing you upload is saved or logged, and your prompts are "
    "never retained.",
)
