"""Unit tests: coordinate normalization and key table (platform-independent logic)."""

import sys

import pytest


def test_vk_table():
    if sys.platform != "win32":
        pytest.skip("Win32-only")
    from cie.execution import win32

    assert win32.vk_for("a") == 0x41
    assert win32.vk_for("5") == 0x35
    assert win32.vk_for("enter") == 0x0D
    assert win32.vk_for("ctrl") == 0x11
    assert win32.vk_for("f5") == 0x74
    assert win32.vk_for("0x41") == 0x41
    with pytest.raises(ValueError):
        win32.vk_for("")
    with pytest.raises(ValueError):
        win32.vk_for("not_a_key_name")


def test_absolute_conversion():
    if sys.platform != "win32":
        pytest.skip("Win32-only")
    from cie.execution.mouse import MouseExecutor
    from cie.security.emergency import EmergencyController

    mouse = MouseExecutor(EmergencyController())
    vx, vy = mouse._vx, mouse._vy
    vw, vh = mouse._vw, mouse._vh
    # Top-left of virtual screen maps to 0
    nx, ny = mouse._to_absolute(vx, vy)
    assert nx == 0 and ny == 0
    # Bottom-right maps to 65535
    nx, ny = mouse._to_absolute(vx + vw - 1, vy + vh - 1)
    assert nx == 65535 and ny == 65535
    # Out-of-range clamps
    nx, ny = mouse._to_absolute(vx - 1000, vy + vh + 1000)
    assert 0 <= nx <= 65535 and 0 <= ny <= 65535