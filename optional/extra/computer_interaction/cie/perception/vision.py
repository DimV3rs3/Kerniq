"""Vision subsystem (spec part 3.5).

Two independent paths, per the spec:

1. VLM description — routed through the Model Router to a vision-capable
   model (capability-verified, not assumed). The result carries the model id
   and is tied to a screenshot id by the caller.
2. Local image comparison — pure Pillow/numpy pixel analysis, no LLM. Used
   for change detection between screenshots (cheaper and deterministic).

Visual description and spatial grounding are different capabilities: a model
that can describe a button is not necessarily able to locate it. The router
selects on ``image_input``; spatial grounding stays a separate, explicitly
probed capability.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..models.base import ChatMessage

logger = logging.getLogger(__name__)


@dataclass
class VisionResult:
    description: str = ""
    model_id: str = ""
    grounding: list[dict[str, Any]] = field(default_factory=list)
    confidence: Optional[float] = None
    screenshot_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "model_id": self.model_id,
            "grounding": self.grounding,
            "confidence": self.confidence,
            "screenshot_id": self.screenshot_id,
        }


class VisionUnavailableError(Exception):
    pass


class VisionService:
    def __init__(self, engine) -> None:
        self._engine = engine

    # ---- VLM description -----------------------------------------------------------------

    def is_available(self) -> bool:
        router = self._engine.model_router
        if router is None:
            return False
        return bool(router.candidates("vision"))

    async def describe(self, image: bytes | Path | str, *,
                       prompt: str = "Describe what you see. Be concise and factual.",
                       screenshot_id: str = "",
                       timeout: float = 120.0) -> VisionResult:
        """Send one image to a vision-capable model via the router."""
        if not self.is_available():
            raise VisionUnavailableError(
                "No vision-capable model registered; see computer.get_capabilities"
            )
        data = self._as_bytes(image)
        messages = [
            ChatMessage(role="user", content=prompt),
        ]
        result = await asyncio.to_thread(
            self._engine.model_router.complete,
            "vision", messages, timeout=timeout, images=[data],
        )
        return VisionResult(
            description=result.content,
            model_id=result.model_id,
            screenshot_id=screenshot_id,
        )

    @staticmethod
    def _as_bytes(image: bytes | Path | str) -> bytes:
        if isinstance(image, (bytes, bytearray)):
            return bytes(image)
        return Path(str(image)).read_bytes()

    # ---- local comparison (no LLM) ----------------------------------------------------------------

    @staticmethod
    def compare_images(a, b, *, threshold: float = 0.0) -> dict[str, Any]:
        """Pixel-level comparison of two images. No LLM involved.

        Accepts file paths or PIL Image objects. Returns changed_fraction
        (0..1), size info and a coarse diff bbox.
        """
        try:
            from PIL import Image, ImageChops
        except ImportError as exc:
            raise VisionUnavailableError("image comparison requires Pillow") from exc

        img_a = _open_image(a, Image).convert("RGB")
        img_b = _open_image(b, Image).convert("RGB")
        if img_a.size != img_b.size:
            return {
                "same_size": False,
                "size_a": list(img_a.size),
                "size_b": list(img_b.size),
                "changed_fraction": 1.0,
            }
        diff = ImageChops.difference(img_a, img_b)
        bbox = diff.getbbox()
        import numpy as np

        arr = np.asarray(diff, dtype=np.uint16)
        total = arr.size
        changed_pixels = int((arr.sum(axis=2) > threshold * 3 * 255).sum()) if arr.ndim == 3 else 0
        return {
            "same_size": True,
            "size": list(img_a.size),
            "changed_fraction": round(changed_pixels / max(1, total // 3), 6),
            "diff_bbox": list(bbox) if bbox else None,
        }


def _open_image(source, image_cls):
    """Open a PIL image from a path, bytes, or an existing Image."""
    from PIL import Image

    if hasattr(source, "size") and hasattr(source, "convert"):
        return source  # already a PIL Image
    if isinstance(source, (bytes, bytearray)):
        import io

        return Image.open(io.BytesIO(bytes(source)))
    path = Path(str(source))
    if not path.exists():
        raise VisionUnavailableError(f"image not found: {source}")
    return Image.open(path)