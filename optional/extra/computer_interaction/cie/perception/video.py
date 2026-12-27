"""Video subsystem (spec part 3.6).

Processing strategies, cheapest first (the spec's order):

1. Native video input — only when the model backend actually accepts video.
   The Capability Registry records this per connection; CIE never assumes it.
2. Frame sampling via CIE screenshots — the default path here: capture N
   frames at a target FPS with timestamps, no LLM involved.
3. Frame sequence to a vision model — frames are sent as images when a
   vision-capable model is registered.
4. Local motion analysis — Pillow/numpy diff between consecutive frames,
   no LLM.

FFmpeg encoding is optional: if the binary is present, frames can be muxed
into a video file; otherwise the frame sequence is the deliverable.
"""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class FrameMeta:
    index: int
    path: str
    timestamp: float
    delta_from_previous: float = 0.0  # changed fraction 0..1

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "path": self.path,
            "timestamp": self.timestamp,
            "delta_from_previous": round(self.delta_from_previous, 6),
        }


@dataclass
class VideoCaptureResult:
    frames: list[FrameMeta] = field(default_factory=list)
    fps_target: float = 0.0
    duration_seconds: float = 0.0
    video_path: Optional[str] = None
    ffmpeg_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "frame_count": len(self.frames),
            "fps_target": self.fps_target,
            "duration_seconds": round(self.duration_seconds, 3),
            "video_path": self.video_path,
            "ffmpeg_used": self.ffmpeg_used,
            "frames": [f.to_dict() for f in self.frames],
        }


def find_ffmpeg() -> Optional[str]:
    """Locate an ffmpeg binary, if any."""
    return shutil.which("ffmpeg")


class VideoCaptureService:
    """Frame sampling over the CIE screenshot pipeline."""

    def __init__(self, engine) -> None:
        self._engine = engine

    def is_available(self) -> bool:
        # Frame sampling always works (screenshots are core); ffmpeg is extra.
        return True

    async def sample_frames(self, *, duration: float = 5.0, fps: float = 2.0,
                            display: int = -1,
                            output_dir: Optional[Path] = None,
                            max_frames: int = 120) -> VideoCaptureResult:
        """Capture a timestamped frame sequence from the live desktop.

        Sampling is deadline-driven (no blind sleeps beyond the frame interval);
        Emergency Stop is checked between frames.
        """
        if duration <= 0 or fps <= 0:
            raise ValueError("duration and fps must be positive")
        interval = 1.0 / fps
        count = min(max_frames, max(1, int(round(duration * fps))))
        output_dir = Path(output_dir) if output_dir else None
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)

        frames: list[FrameMeta] = []
        start = time.monotonic()
        previous_bytes: Optional[bytes] = None
        previous_path: Optional[Path] = None
        for i in range(count):
            self._engine.emergency.check()
            target = start + i * interval
            # Deadline-driven pacing.
            wait = target - time.monotonic()
            if wait > 0:
                # Sleep in small slices so emergency stop stays responsive.
                deadline = time.monotonic() + wait
                while time.monotonic() < deadline:
                    self._engine.emergency.check()
                    time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
            meta = await _to_thread(
                self._engine.screenshots.capture_display, display, output_dir, "png"
            )
            frame = FrameMeta(index=i, path=meta.path, timestamp=time.time())
            if previous_bytes is not None:
                frame.delta_from_previous = self._diff_fraction(previous_path, meta.path)
            previous_bytes = Path(meta.path).read_bytes()
            previous_path = Path(meta.path)
            frames.append(frame)

        actual_duration = time.monotonic() - start
        result = VideoCaptureResult(
            frames=frames, fps_target=fps, duration_seconds=actual_duration,
        )
        # Optional ffmpeg muxing.
        ffmpeg = find_ffmpeg()
        if ffmpeg and frames and output_dir is not None:
            video_path = output_dir / "capture.mp4"
            if self._encode(ffmpeg, output_dir, video_path, fps):
                result.video_path = str(video_path)
                result.ffmpeg_used = True
        return result

    @staticmethod
    def _diff_fraction(a: Optional[Path], b: Path) -> float:
        try:
            import numpy as np
            from PIL import Image, ImageChops

            if a is None or not Path(a).exists():
                return 0.0
            img_a = Image.open(a).convert("RGB")
            img_b = Image.open(b).convert("RGB")
            if img_a.size != img_b.size:
                return 1.0
            diff = ImageChops.difference(img_a, img_b)
            arr = np.asarray(diff, dtype=np.uint16)
            changed = int((arr.sum(axis=2) > 0).sum())
            return changed / max(1, arr.shape[0] * arr.shape[1])
        except Exception:
            return 0.0

    @staticmethod
    def _encode(ffmpeg: str, frames_dir: Path, video_path: Path, fps: float) -> bool:
        import subprocess

        pattern = frames_dir / "shot-*.png"
        cmd = [
            ffmpeg, "-y",
            "-framerate", str(fps),
            "-pattern_type", "glob", "-i", str(pattern),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(video_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=120,
                                  stdin=subprocess.DEVNULL)
            return proc.returncode == 0 and video_path.exists()
        except (OSError, subprocess.TimeoutExpired):
            return False


async def _to_thread(fn, *args, **kwargs):
    import asyncio

    return await asyncio.to_thread(fn, *args, **kwargs)