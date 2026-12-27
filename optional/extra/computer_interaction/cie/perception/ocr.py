"""OCR subsystem (spec part 3.4).

Backend: Windows.Media.Ocr via the official Python/WinRT projection
(``winrt-Windows.Media.Ocr``). Optional dependency: when the packages are
missing, ``is_available()`` returns False and tools report a clear error.

Windows OCR does not expose per-word confidence; the result contract keeps
``confidence=None`` honestly instead of inventing values. Multiple engines
can be registered later (tesseract, Paddle) behind the same interface.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class OcrWord:
    text: str
    rect: dict[str, float]  # x, y, width, height (physical pixels)
    confidence: Optional[float] = None  # Windows OCR does not provide it


@dataclass
class OcrLine:
    text: str
    words: list[OcrWord] = field(default_factory=list)
    rect: dict[str, float] = field(default_factory=dict)


@dataclass
class OcrResult:
    text: str
    lines: list[OcrLine] = field(default_factory=list)
    language: str = ""
    engine: str = "windows.media.ocr"
    image_width: int = 0
    image_height: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "engine": self.engine,
            "image": {"width": self.image_width, "height": self.image_height},
            "lines": [
                {
                    "text": line.text,
                    "rect": line.rect,
                    "words": [
                        {"text": w.text, "rect": w.rect, "confidence": w.confidence}
                        for w in line.words
                    ],
                }
                for line in self.lines
            ],
        }


class OcrUnavailableError(Exception):
    pass


def is_available() -> bool:
    try:
        import winrt.windows.media.ocr  # noqa: F401
        import winrt.windows.graphics.imaging  # noqa: F401
        import winrt.windows.storage.streams  # noqa: F401

        return True
    except ImportError:
        return False


def available_languages() -> list[str]:
    if not is_available():
        return []
    from winrt.windows.media.ocr import OcrEngine

    try:
        return [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception:
        return []


class OcrService:
    """Thin async facade over Windows.Media.Ocr."""

    def __init__(self, *, language: Optional[str] = None) -> None:
        self._language = language
        self._engine_cache: dict[str, Any] = {}

    def backend_name(self) -> str:
        return "windows.media.ocr" if is_available() else "none"

    def _get_engine(self, language: str):
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language

        if language in self._engine_cache:
            return self._engine_cache[language]
        engine = OcrEngine.try_create_from_language(Language(language))
        if engine is None:
            # Fall back to the user profile languages, then any available.
            engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            langs = OcrEngine.available_recognizer_languages
            if len(langs) > 0:
                engine = OcrEngine.try_create_from_language(langs[0])
        if engine is None:
            raise OcrUnavailableError(f"No OCR recognizer for language {language!r}")
        self._engine_cache[language] = engine
        return engine

    async def recognize_bytes(self, image_bytes: bytes, *,
                              language: Optional[str] = None) -> OcrResult:
        if not is_available():
            raise OcrUnavailableError(
                "OCR requires winrt-Windows.Media.Ocr: pip install winrt-Windows.Media.Ocr"
            )
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        lang = language or self._language or self._detect_language()
        engine = self._get_engine(lang)

        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(image_bytes)
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)

        decoder = await BitmapDecoder.create_async(stream)
        width = decoder.pixel_width
        height = decoder.pixel_height
        bitmap = await decoder.get_software_bitmap_async()
        result = await engine.recognize_async(bitmap)

        lines: list[OcrLine] = []
        for line in result.lines:
            words: list[OcrWord] = []
            for word in line.words:
                # winrt projection exposes the word rect as `bounding_rect`.
                rect = getattr(word, "bounding_rect", None)
                words.append(OcrWord(
                    text=word.text,
                    rect=({"x": rect.x, "y": rect.y,
                           "width": rect.width, "height": rect.height}
                          if rect is not None else {}),
                ))
            # OcrLine in the winrt projection has text+words but no rect.
            lines.append(OcrLine(text=getattr(line, "text", ""), words=words))
        text = getattr(result, "text", "") or "\n".join(l.text for l in lines)
        return OcrResult(text=text, lines=lines, language=lang,
                         image_width=width, image_height=height)

    async def recognize_file(self, path: str | Path, *,
                             language: Optional[str] = None) -> OcrResult:
        data = Path(path).read_bytes()
        return await self.recognize_bytes(data, language=language)

    def _detect_language(self) -> str:
        langs = available_languages()
        if not langs:
            return "en-US"
        # Prefer Russian when available (deployment locale), else the first.
        for candidate in ("ru-RU", "ru"):
            if candidate in langs:
                return candidate
        return langs[0]