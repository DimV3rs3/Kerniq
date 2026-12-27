"""Tests: OCR (Windows.Media.Ocr) and local image comparison."""

import asyncio
import sys

import pytest

pytest.importorskip("PIL", reason="Pillow required for image generation")


def _make_text_image(text: str, path, *, size=(640, 160), lang_font=None):
    """Render text into a PNG with Pillow (default font is small but readable)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    # Try a larger system font for reliable OCR.
    try:
        from PIL import ImageFont

        font = ImageFont.truetype("arial.ttf", 48)
    except Exception:
        font = None
    draw.text((20, 50), text, fill="black", font=font)
    img.save(path, "PNG")
    return path


def test_ocr_available():
    from cie.perception.ocr import is_available

    # Windows OCR may or may not be installed; the flag must be consistent.
    assert is_available() in (True, False)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR")
def test_ocr_recognizes_rendered_text(tmp_path):
    from cie.perception.ocr import OcrService, is_available

    if not is_available():
        pytest.skip("Windows OCR unavailable")
    img = _make_text_image("KERNIQ CIE OCR TEST", tmp_path / "ocr.png")
    service = OcrService(language="en-US")
    result = asyncio.run(service.recognize_file(img, language="en-US"))
    # OCR is fuzzy; require the distinctive token, not an exact match.
    assert "KERNIQ" in result.text.upper()
    assert result.engine == "windows.media.ocr"
    assert result.image_width > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR")
def test_ocr_lines_and_words(tmp_path):
    from cie.perception.ocr import OcrService, is_available

    if not is_available():
        pytest.skip("Windows OCR unavailable")
    img = _make_text_image("HELLO WORLD", tmp_path / "ocr2.png")
    result = asyncio.run(OcrService().recognize_file(img))
    data = result.to_dict()
    assert data["lines"], "no lines recognized"
    total_words = sum(len(line["words"]) for line in data["lines"])
    assert total_words >= 1


def test_compare_images_local():
    from cie.perception.vision import VisionService

    import numpy as np
    from PIL import Image

    a = Image.new("RGB", (100, 100), "white")
    b = Image.new("RGB", (100, 100), "white")
    arr = np.asarray(b).copy()
    arr[10:20, 10:20] = 0  # black square
    b = Image.fromarray(arr)

    result = VisionService.compare_images(a, b)
    assert result["same_size"] is True
    assert result["changed_fraction"] > 0
    assert result["diff_bbox"] is not None

    # Identical images -> zero change.
    same = VisionService.compare_images(a, a)
    assert same["changed_fraction"] == 0
    assert same["diff_bbox"] is None


def test_compare_images_different_size():
    from cie.perception.vision import VisionService
    from PIL import Image

    a = Image.new("RGB", (100, 100), "white")
    b = Image.new("RGB", (80, 80), "white")
    result = VisionService.compare_images(a, b)
    assert result["same_size"] is False


def test_vision_availability_without_models():
    from cie.engine import CIEEngine

    eng = CIEEngine()
    # No models registered -> vision describe must refuse cleanly.
    from cie.perception.vision import VisionUnavailableError

    assert eng.vision.is_available() is False
    with pytest.raises(VisionUnavailableError):
        asyncio.run(eng.vision.describe(b"fake"))
    eng.shutdown()