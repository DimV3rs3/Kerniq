"""Mouse executor (spec part 4.4).

All coordinates are physical screen pixels. Conversion to SendInput's
normalized 0..65535 virtual-desktop space happens here and nowhere else.
"""

from __future__ import annotations

import time
from typing import Optional

from ..errors import EmergencyStopError
from ..security.emergency import EmergencyController
from . import win32


class MouseExecutor:
    def __init__(self, emergency: EmergencyController) -> None:
        self._emergency = emergency
        self._virtual = win32.virtual_screen_rect()
        self._vx = self._virtual.left
        self._vy = self._virtual.top
        self._vw = max(1, self._virtual.right - self._virtual.left)
        self._vh = max(1, self._virtual.bottom - self._virtual.top)
        self._held_buttons: set[str] = set()
        self._emergency.register_release_callback(self._release_all)

    def refresh_virtual_desktop(self) -> None:
        """Recompute virtual screen metrics (resolution change, hotplug)."""
        self._virtual = win32.virtual_screen_rect()
        self._vx = self._virtual.left
        self._vy = self._virtual.top
        self._vw = max(1, self._virtual.right - self._virtual.left)
        self._vh = max(1, self._virtual.bottom - self._virtual.top)

    # --- coordinate conversion ------------------------------------------------

    def _to_absolute(self, x: int, y: int) -> tuple[int, int]:
        nx = int(round((x - self._vx) * 65535.0 / max(1, self._vw - 1))) if self._vw > 1 else 0
        ny = int(round((y - self._vy) * 65535.0 / max(1, self._vh - 1))) if self._vh > 1 else 0
        return min(65535, max(0, nx)), min(65535, max(0, ny))

    # --- primitives -----------------------------------------------------------

    def _check(self) -> None:
        self._emergency.check()

    def move(self, x: int, y: int) -> None:
        self._check()
        nx, ny = self._to_absolute(x, y)
        flags = win32.MOUSEEVENTF_MOVE | win32.MOUSEEVENTF_ABSOLUTE | win32.MOUSEEVENTF_VIRTUALDESK
        win32.send_input(win32.mouse_input(flags, nx, ny))

    def _button_events(self, down_flag: int, up_flag: int) -> None:
        win32.send_input(
            win32.mouse_input(down_flag),
            win32.mouse_input(up_flag),
        )

    def click(self, button: str = "left", x: Optional[int] = None, y: Optional[int] = None,
              double: bool = False) -> None:
        self._check()
        if x is not None and y is not None:
            self.move(x, y)
        down, up = {
            "left": (win32.MOUSEEVENTF_LEFTDOWN, win32.MOUSEEVENTF_LEFTUP),
            "right": (win32.MOUSEEVENTF_RIGHTDOWN, win32.MOUSEEVENTF_RIGHTUP),
            "middle": (win32.MOUSEEVENTF_MIDDLEDOWN, win32.MOUSEEVENTF_MIDDLEUP),
        }[button]
        events = [win32.mouse_input(down), win32.mouse_input(up)]
        if double:
            time.sleep(0.05)
            events += [win32.mouse_input(down), win32.mouse_input(up)]
        win32.send_input(*events)

    def double_click(self, x: Optional[int] = None, y: Optional[int] = None) -> None:
        self.click("left", x, y, double=True)

    def button_down(self, button: str = "left") -> None:
        self._check()
        down, up = {
            "left": (win32.MOUSEEVENTF_LEFTDOWN, win32.MOUSEEVENTF_LEFTUP),
            "right": (win32.MOUSEEVENTF_RIGHTDOWN, win32.MOUSEEVENTF_RIGHTUP),
            "middle": (win32.MOUSEEVENTF_MIDDLEDOWN, win32.MOUSEEVENTF_MIDDLEUP),
        }[button]
        win32.send_input(win32.mouse_input(down))
        self._held_buttons.add(button)

    def button_up(self, button: str = "left") -> None:
        down, up = {
            "left": (win32.MOUSEEVENTF_LEFTDOWN, win32.MOUSEEVENTF_LEFTUP),
            "right": (win32.MOUSEEVENTF_RIGHTDOWN, win32.MOUSEEVENTF_RIGHTUP),
            "middle": (win32.MOUSEEVENTF_MIDDLEDOWN, win32.MOUSEEVENTF_MIDDLEUP),
        }[button]
        win32.send_input(win32.mouse_input(up))
        self._held_buttons.discard(button)

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left",
             steps: int = 20) -> None:
        self._check()
        self.move(x1, y1)
        self.button_down(button)
        try:
            for i in range(1, steps + 1):
                self._emergency.check()
                x = x1 + int((x2 - x1) * i / steps)
                y = y1 + int((y2 - y1) * i / steps)
                self.move(x, y)
                time.sleep(0.005)
        finally:
            self.button_up(button)

    def scroll(self, amount: int, horizontal: bool = False) -> None:
        """Scroll by wheel ticks. Positive = up (or right for horizontal)."""
        self._check()
        flag = win32.MOUSEEVENTF_HWHEEL if horizontal else win32.MOUSEEVENTF_WHEEL
        win32.send_input(win32.mouse_input(flag, data=amount * 120))

    def cursor_position(self) -> tuple[int, int]:
        p = win32.get_cursor_pos()
        return p.x, p.y

    def _release_all(self) -> None:
        """Emergency release: best-effort up events for held buttons."""
        for button in list(self._held_buttons):
            try:
                _, up = {
                    "left": (win32.MOUSEEVENTF_LEFTDOWN, win32.MOUSEEVENTF_LEFTUP),
                    "right": (win32.MOUSEEVENTF_RIGHTDOWN, win32.MOUSEEVENTF_RIGHTUP),
                    "middle": (win32.MOUSEEVENTF_MIDDLEDOWN, win32.MOUSEEVENTF_MIDDLEUP),
                }[button]
                win32.send_input(win32.mouse_input(up))
            except OSError:
                pass
        self._held_buttons.clear()

    @property
    def held_buttons(self) -> set[str]:
        return set(self._held_buttons)