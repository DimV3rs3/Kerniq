"""Keyboard executor (spec part 4.5).

Tracks pressed keys so Emergency Stop can release everything. Text input uses
KEYEVENTF_UNICODE (layout-independent); key combos use virtual-key codes.
"""

from __future__ import annotations

import time
from typing import Iterable

from ..errors import CIEError
from ..security.emergency import EmergencyController
from . import win32


class KeyboardExecutor:
    def __init__(self, emergency: EmergencyController) -> None:
        self._emergency = emergency
        self._held_keys: set[int] = set()
        self._emergency.register_release_callback(self._release_all)

    def _check(self) -> None:
        self._emergency.check()

    # --- primitives -----------------------------------------------------------

    def key_down(self, name: str) -> None:
        self._check()
        vk = win32.vk_for(name)
        win32.send_input(win32.key_input(vk, 0))
        self._held_keys.add(vk)

    def key_up(self, name: str) -> None:
        vk = win32.vk_for(name)
        win32.send_input(win32.key_input(vk, win32.KEYEVENTF_KEYUP))
        self._held_keys.discard(vk)

    def tap(self, name: str, hold_seconds: float = 0.02) -> None:
        self._check()
        vk = win32.vk_for(name)
        win32.send_input(
            win32.key_input(vk, 0),
            win32.key_input(vk, win32.KEYEVENTF_KEYUP),
        )
        if hold_seconds > 0:
            time.sleep(hold_seconds)

    def combo(self, *keys: str, hold_seconds: float = 0.03) -> None:
        """Press modifiers+key in order, release in reverse order.

        Example: combo("ctrl", "s"), combo("alt", "f4").
        """
        if not keys:
            raise CIEError("combo requires at least one key")
        self._check()
        vks = [win32.vk_for(k) for k in keys]
        events = [win32.key_input(vk, 0) for vk in vks]
        events += [win32.key_input(vk, win32.KEYEVENTF_KEYUP) for vk in reversed(vks)]
        win32.send_input(*events)
        if hold_seconds > 0:
            time.sleep(hold_seconds)

    def type_text(self, text: str, chunk_delay: float = 0.002) -> None:
        """Type text via KEYEVENTF_UNICODE events (layout-independent).

        Control characters: \\n and \\r send Enter, \\t sends Tab.
        """
        self._check()
        events: list = []
        for ch in text:
            self._emergency.check()
            if ch == "\n" or ch == "\r":
                vk = win32.vk_for("enter")
                events.append(win32.key_input(vk, 0))
                events.append(win32.key_input(vk, win32.KEYEVENTF_KEYUP))
            elif ch == "\t":
                vk = win32.vk_for("tab")
                events.append(win32.key_input(vk, 0))
                events.append(win32.key_input(vk, win32.KEYEVENTF_KEYUP))
            elif ord(ch) < 32:
                continue  # skip other control chars
            else:
                code = ord(ch)
                events.append(win32.key_input(0, 0, unicode_char=code))
                events.append(win32.key_input(0, win32.KEYEVENTF_KEYUP, unicode_char=code))
        if events:
            win32.send_input(*events)
        if chunk_delay > 0:
            time.sleep(chunk_delay)

    def sequence(self, steps: Iterable[tuple[str, float]]) -> None:
        """[(key_name, hold_seconds_after), ...] with emergency checks between steps."""
        for name, hold in steps:
            self._check()
            self.tap(name)
            if hold > 0:
                time.sleep(hold)

    @property
    def held_keys(self) -> set[int]:
        return set(self._held_keys)

    def _release_all(self) -> None:
        """Emergency release of all tracked held keys (best effort)."""
        for vk in list(self._held_keys):
            try:
                win32.send_input(win32.key_input(vk, win32.KEYEVENTF_KEYUP))
            except OSError:
                pass
        self._held_keys.clear()