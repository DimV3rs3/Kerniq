"""Tests: video frame sampling pipeline (stage 8)."""

import asyncio
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("ctypes.wintypes", reason="Windows-only")

from cie.engine import CIEEngine  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    eng = CIEEngine()
    yield eng
    eng.shutdown()


def test_sample_frames_captures_sequence(engine, tmp_path):
    result = asyncio.run(engine.video_sample(
        duration=1.0, fps=2, display=-1, output_dir=tmp_path,
    ))
    assert result["frame_count"] >= 1
    assert result["fps_target"] == 2
    frames = result["frames"]
    # Timestamps must be monotonically increasing.
    stamps = [f["timestamp"] for f in frames]
    assert stamps == sorted(stamps)
    for f in frames:
        assert Path(f["path"]).exists()
        assert f["index"] >= 0


def test_sample_frames_delta_detection(engine, tmp_path):
    # count = round(duration * fps); 1.5s @ 2fps -> 3 frames.
    result = asyncio.run(engine.video_sample(
        duration=1.5, fps=2, display=-1, output_dir=tmp_path,
    ))
    frames = result["frames"]
    assert len(frames) >= 2
    # The first frame has no predecessor delta; later ones are computed.
    assert frames[0]["delta_from_previous"] == 0.0
    deltas = [f["delta_from_previous"] for f in frames[1:]]
    assert all(d >= 0.0 for d in deltas)
    # On a static desktop the change fraction should stay small; allow a
    # generous tolerance for clock ticks/animation.
    assert max(deltas) < 0.5


def test_sample_frames_rejects_bad_params(engine):
    with pytest.raises(ValueError):
        asyncio.run(engine.video_sample(duration=0, fps=2))
    with pytest.raises(ValueError):
        asyncio.run(engine.video_sample(duration=1, fps=0))


def test_emergency_stop_interrupts_sampling(engine, tmp_path):
    import threading

    engine.emergency.reset()

    def trigger():
        time.sleep(0.3)
        engine.emergency.trigger("test video stop")

    t = threading.Thread(target=trigger, daemon=True)
    t.start()
    from cie.errors import EmergencyStopError

    with pytest.raises(EmergencyStopError):
        asyncio.run(engine.video_sample(duration=5.0, fps=2, output_dir=tmp_path))
    engine.emergency.reset()