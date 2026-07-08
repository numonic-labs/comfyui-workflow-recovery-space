"""
Backend selector for the demo Space.

One function — `inspect_image(...)` — hides *where* the lineage came from:

  * If a hosted inspect endpoint is configured (config.INSPECT_ENDPOINT_URL),
    POST the image there and normalise its contract-v0 JSON response. This is
    the single source of truth (the private extraction engine).
  * Otherwise (or, unless STRICT_REMOTE, when the endpoint is unreachable),
    fall back to the local stdlib parser in comfy_metadata.py so the demo runs
    with no backend at all.

The UI never learns which path ran, except through the returned `Backend` note,
which drives an honest "how this was recovered" line under the result.
"""

from __future__ import annotations

from dataclasses import dataclass

import config
from contract import InspectResult
from comfy_metadata import NoComfyMetadata, inspect_bytes


@dataclass
class Backend:
    kind: str  # "hosted" | "local" | "hosted-fallback-local"
    detail: str = ""


class InspectError(Exception):
    """User-facing failure: unsupported media (415) or no metadata (422)."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind  # "unsupported" | "no_metadata" | "error"


def inspect_image(image_bytes: bytes, filename: str = "upload.png") -> tuple[InspectResult, Backend]:
    """Recover ComfyUI lineage from image bytes. Raises InspectError on a
    user-facing failure (bad media / no metadata / hard remote error)."""
    if not image_bytes:
        raise InspectError("No image received.", kind="error")

    size_mb = len(image_bytes) / (1024 * 1024)
    if size_mb > config.MAX_UPLOAD_MB:
        raise InspectError(
            f"Image is {size_mb:.0f} MB — over the {config.MAX_UPLOAD_MB:.0f} MB demo limit.",
            kind="error",
        )

    if config.INSPECT_ENDPOINT_URL:
        try:
            return _inspect_remote(image_bytes, filename)
        except InspectError:
            raise  # 415/422 from the endpoint are real answers — surface them.
        except Exception as exc:  # network / 5xx / malformed JSON
            if config.STRICT_REMOTE:
                raise InspectError(
                    f"Inspect endpoint unavailable: {exc}", kind="error"
                ) from exc
            result = _inspect_local(image_bytes)
            return result, Backend(
                kind="hosted-fallback-local",
                detail="hosted endpoint unreachable — used the built-in parser",
            )

    result = _inspect_local(image_bytes)
    return result, Backend(kind="local", detail="built-in metadata parser")


def _inspect_local(image_bytes: bytes) -> InspectResult:
    try:
        return inspect_bytes(image_bytes)
    except NoComfyMetadata as exc:
        raise InspectError(str(exc), kind="no_metadata") from exc
    except ValueError as exc:  # not a PNG
        raise InspectError(
            "That file has no readable ComfyUI metadata. ComfyUI embeds the "
            "workflow in the saved PNG — re-export the original .png (not a "
            "screenshot, JPEG, or a file stripped by an editor).",
            kind="unsupported",
        ) from exc


def _inspect_remote(image_bytes: bytes, filename: str) -> tuple[InspectResult, Backend]:
    import requests  # local import: only needed when a hosted endpoint is set

    resp = requests.post(
        config.INSPECT_ENDPOINT_URL,
        files={"image": (filename, image_bytes, "application/octet-stream")},
        timeout=config.REMOTE_TIMEOUT_S,
    )

    if resp.status_code == 415:
        raise InspectError(
            "The inspect service rejected that media type. Upload the original "
            "ComfyUI PNG.",
            kind="unsupported",
        )
    if resp.status_code == 422:
        raise InspectError(
            "No recoverable ComfyUI metadata was found in that image.",
            kind="no_metadata",
        )
    resp.raise_for_status()

    payload = resp.json()
    return InspectResult.from_api(payload), Backend(
        kind="hosted", detail="hosted inspect endpoint"
    )
