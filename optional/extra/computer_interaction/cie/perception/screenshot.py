"""Screenshot capture via GDI BitBlt (spec part 3.3).

Zero-dependency capture of the virtual desktop (all monitors) or a single
monitor. Saves BMP always; saves PNG when Pillow is importable. Each capture
gets a ScreenshotMeta with revision tracking.

DPI: the process is DPI-aware (see win32.py), so pixels are physical.
"""

from __future__ import annotations

import ctypes
import struct
import threading
from pathlib import Path
from typing import Optional

from ..errors import CaptureError
from ..contracts import ScreenshotMeta, new_id
from ..execution import win32

try:  # optional dependency
    from PIL import Image  # type: ignore

    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False


def _write_bmp(path: Path, pixels: bytes, width: int, height: int) -> None:
    """Write a 24-bit BMP from top-down BGR pixel data (stdlib only)."""
    row_size = (width * 3 + 3) & ~3
    pixel_data_size = row_size * height
    file_size = 14 + 40 + pixel_data_size
    header = b"BM" + struct.pack("<IHHI", file_size, 0, 0, 14 + 40)
    info = struct.pack(
        "<IiiHHIIiiII",
        40, width, -height, 1, 24, 0, pixel_data_size, 0, 0, 0, 0,
    )
    with open(path, "wb") as fh:
        fh.write(header)
        fh.write(info)
        fh.write(pixels)


class ScreenshotService:
    def __init__(self, output_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._revision = 0
        self._output_dir = output_dir
        #: Optional LatencyTracker (stage 14); set by the engine.
        self.latency = None
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def capture_display(self, display_index: int = -1,
                        output_path: Optional[Path] = None,
                        fmt: str = "auto") -> ScreenshotMeta:
        """Capture the virtual desktop (-1), a specific display, or a window.

        display_index: -1 = whole virtual desktop; >=0 = that monitor.
        fmt: "bmp" | "png" | "auto" (png when Pillow available).
        """
        import time as _time

        _start = _time.monotonic()
        try:
            return self._capture_display_impl(display_index, output_path, fmt)
        finally:
            if self.latency is not None:
                self.latency.record("screenshot", _time.monotonic() - _start)

    def _capture_display_impl(self, display_index: int = -1,
                              output_path: Optional[Path] = None,
                              fmt: str = "auto") -> ScreenshotMeta:
        if display_index == -1:
            rect = win32.virtual_screen_rect()
            offset_x, offset_y = rect.left, rect.top
        else:
            rect = self._monitor_rect(display_index)
            offset_x, offset_y = 0, 0

        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            raise CaptureError(f"Invalid capture geometry: {width}x{height}")

        hwnd_dc = win32.GetDC(None)
        if not hwnd_dc:
            raise CaptureError(f"GetDC failed (error {win32.last_error()})")
        mem_dc = win32.gdi32.CreateCompatibleDC(hwnd_dc)
        bitmap = win32.gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
        try:
            if not mem_dc or not bitmap:
                raise CaptureError("GDI object creation failed")
            win32.gdi32.SelectObject(mem_dc, bitmap)
            if not win32.gdi32.BitBlt(
                mem_dc, 0, 0, width, height, hwnd_dc,
                offset_x, offset_y, win32.SRCCOPY
            ):
                raise CaptureError(f"BitBlt failed (error {win32.last_error()})")

            bmi = win32.BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(win32.BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = width
            bmi.bmiHeader.biHeight = -height  # top-down
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 24
            bmi.bmiHeader.biCompression = win32.BI_RGB

            buffer = (ctypes.c_ubyte * (width * height * 3))()
            scanned = win32.gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer,
                                            ctypes.byref(bmi), win32.DIB_RGB_COLORS)
            if scanned != height:
                raise CaptureError(f"GetDIBits captured {scanned}/{height} lines")
        finally:
            win32.gdi32.DeleteObject(bitmap)
            win32.gdi32.DeleteDC(mem_dc)
            win32.ReleaseDC(None, hwnd_dc)

        with self._lock:
            self._revision += 1
            revision = self._revision
            shot_id = new_id("shot")

        use_png = fmt == "png" or (fmt == "auto" and _HAS_PIL)
        if output_path is None:
            output_path = self._default_output_path(shot_id, ext="png" if use_png else "bmp")
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        raw = bytes(buffer)
        if use_png:
            self._write_png(output_path.with_suffix(".png"), raw, width, height)
            output_path = output_path.with_suffix(".png")
        else:
            _write_bmp(output_path, raw, width, height)

        return ScreenshotMeta(
            screenshot_id=shot_id,
            path=str(output_path),
            width=width,
            height=height,
            display_index=display_index,
            revision=revision,
        )

    def _write_png(self, path: Path, bgr: bytes, width: int, height: int) -> None:
        if not _HAS_PIL:
            _write_bmp(path.with_suffix(".bmp"), bgr, width, height)
            return
        img = Image.frombytes("RGB", (width, height), bgr, "raw", "BGR")
        img.save(path, "PNG")

    @staticmethod
    def _monitor_rect(index: int):
        """Get a monitor rect by index via EnumDisplayMonitors.

        Falls back to the virtual screen rect when the API is unavailable or
        the index is out of range.
        """
        monitors: list = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
                            ctypes.POINTER(win32.RECT), ctypes.c_double)
        def _enum_cb(hmon, hdc, rc, data):
            c = rc.contents if hasattr(rc, "contents") else rc
            monitors.append(win32.RECT(c.left, c.top, c.right, c.bottom))
            return True

        enum_fn = getattr(win32.user32, "EnumDisplayMonitors", None)
        if enum_fn is not None:
            enum_fn.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.c_void_p,
            ]
            enum_fn.restype = ctypes.c_bool
            try:
                enum_fn(None, None, _enum_cb, 0)
            except OSError:
                monitors.clear()
        if 0 <= index < len(monitors):
            m = monitors[index]
            return win32.RECT(m.left, m.top, m.right, m.bottom)
        rect = win32.virtual_screen_rect()
        return win32.RECT(rect.left, rect.top, rect.right, rect.bottom)

    def _default_output_path(self, shot_id: str, ext: str) -> Path:
        import tempfile

        base = self._output_dir or Path(tempfile.gettempdir()) / "kerniq_cie"
        return base / f"{shot_id}.{ext}"