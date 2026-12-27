"""Visible-window helpers. These tests never launch a browser."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import browser_window


def test_command_is_a_visible_window():
    command = browser_window.browser_command("/usr/bin/google-chrome", 9222, "/tmp/profile")
    assert "--new-window" in command
    assert "--headless" not in command
    assert not any(part.startswith("--headless") for part in command)
    assert "about:blank" in command


def test_pause_is_longer_than_the_setting():
    assert browser_window.pause_seconds(2) >= 2.2
    assert browser_window.pause_seconds(0) >= 0.6


def test_challenge_markers():
    assert browser_window.looks_blocked("<div id='smartcaptcha'></div>")
    assert browser_window.looks_blocked("Just a moment...")
    assert browser_window.looks_blocked("подтвердите, что вы не робот")
    assert not browser_window.looks_blocked("<p>A normal article about browsers.</p>")


def test_websocket_client_frame_is_masked():
    frame = browser_window._ws_frame('{"id":1}')
    assert frame[0] == 0x81
    assert frame[1] & 0x80


def test_no_window_without_a_desktop(monkeypatch):
    monkeypatch.setattr(browser_window.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    page = browser_window.read_in_window("https://example.com", delay=0.4, challenge_wait=5)
    assert page.error
    assert "desktop" in page.error.lower()
    assert page.html == ""
