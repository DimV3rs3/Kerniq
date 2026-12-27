"""Read a page in a normal browser window.

Bot walls reject headless browsers. This opens a visible window, waits, and
only then reads the page. If a challenge is on screen, it keeps waiting so a
person can pass it in that window. There is no headless mode here.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import platform
import random
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_CHALLENGE = (
    "smartcaptcha",
    "cf-challenge",
    "cf-turnstile",
    "just a moment",
    "attention required",
    "checking your browser",
    "подтвердите, что вы не робот",
    "вы не робот",
    "я не робот",
)


@dataclass
class WindowPage:
    url: str
    html: str = ""
    text: str = ""
    links: list[dict[str, str]] = field(default_factory=list)
    challenged: bool = False
    error: str = ""
    final_url: str = ""


_WINDOW = threading.Lock()


def desktop_available() -> bool:
    if platform.system() in {"Windows", "Darwin"}:
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def find_browser() -> str:
    names = (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "msedge",
        "chrome",
    )
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    if platform.system() == "Windows":
        roots = [
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        tails = (
            r"Google\Chrome\Application\chrome.exe",
            r"Microsoft\Edge\Application\msedge.exe",
            r"Chromium\Application\chrome.exe",
        )
        for root in roots:
            if not root:
                continue
            for tail in tails:
                candidate = Path(root) / tail
                if candidate.is_file():
                    return str(candidate)
    if platform.system() == "Darwin":
        mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if mac.is_file():
            return str(mac)
    return ""


def pause_seconds(base: float) -> float:
    """A short human pause. Never zero, and a little longer than the setting."""
    span = max(0.4, float(base or 0))
    return span + random.uniform(0.2, max(0.4, span * 0.6))


def looks_blocked(html: str) -> bool:
    low = (html or "").lower()
    if not low:
        return False
    return any(marker in low for marker in _CHALLENGE)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _ws_frame(text: str) -> bytes:
    payload = text.encode("utf-8")
    mask = os.urandom(4)
    size = len(payload)
    head = bytearray([0x81])
    if size < 126:
        head.append(0x80 | size)
    elif size < 65536:
        head.append(0x80 | 126)
        head += size.to_bytes(2, "big")
    else:
        head.append(0x80 | 127)
        head += size.to_bytes(8, "big")
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return bytes(head) + mask + masked


def _ws_read_text(sock: socket.socket) -> str:
    parts: list[str] = []
    while True:
        header = _recv_exact(sock, 2)
        if len(header) < 2:
            break
        opcode = header[0] & 0x0F
        length = header[1] & 0x7F
        if length == 126:
            length = int.from_bytes(_recv_exact(sock, 2), "big")
        elif length == 127:
            length = int.from_bytes(_recv_exact(sock, 8), "big")
        mask = _recv_exact(sock, 4) if header[1] & 0x80 else b""
        data = _recv_exact(sock, length)
        if mask:
            data = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        if opcode == 0x8:
            break
        if opcode == 0x9:
            # ping
            pong = bytearray([0x8A, len(data)]) + data
            sock.sendall(pong)
            continue
        if opcode in {0x1, 0x0}:
            parts.append(data.decode("utf-8", errors="replace"))
        if header[0] & 0x80 and opcode != 0x0:
            break
        if header[0] & 0x80 and opcode == 0x0:
            break
    return "".join(parts)


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    buf = b""
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def _cdp(ws_url: str, method: str, params: dict | None, call_id: int, timeout: float) -> Any:
    parsed = urlparse(ws_url)
    port = parsed.port or 80
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    sock = socket.create_connection((parsed.hostname or "127.0.0.1", port), timeout)
    try:
        sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host = f"{parsed.hostname}:{port}"
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(request.encode("ascii"))
        prelude = b""
        while b"\r\n\r\n" not in prelude:
            chunk = sock.recv(4096)
            if not chunk:
                break
            prelude += chunk
        if b" 101 " not in prelude.split(b"\r\n", 1)[0]:
            raise RuntimeError("browser debugger did not accept the connection")
        message = json.dumps({"id": call_id, "method": method, "params": params or {}})
        sock.sendall(_ws_frame(message))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = _ws_read_text(sock)
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if payload.get("id") == call_id:
                return payload
        raise TimeoutError(method)
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _http_json(port: int, path: str, timeout: float) -> Any:
    import httpx

    response = httpx.get(f"http://127.0.0.1:{port}{path}", timeout=timeout)
    response.raise_for_status()
    return response.json()


def browser_command(program: str, port: int, profile: str) -> list[str]:
    """A normal window. Headless is refused because bot walls drop it."""
    command = [
        program,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        "about:blank",
    ]
    if any(part == "--headless" or part.startswith("--headless=") for part in command):
        raise RuntimeError("A visible window cannot use headless mode.")
    return command


def _page_socket(port: int) -> str:
    try:
        rows = _http_json(port, "/json/list", 2.0)
    except Exception:
        return ""
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        return ""
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("type") or "page") != "page":
            continue
        socket_url = str(row.get("webSocketDebuggerUrl") or "")
        if socket_url:
            return socket_url
    return ""


_READ_JS = (
    "JSON.stringify({href: String(location.href || ''), ready: document.readyState, "
    "html: document.documentElement ? document.documentElement.outerHTML : '', "
    "text: document.body ? document.body.innerText : '', "
    "links: Array.from(document.querySelectorAll('a[href]')).slice(0, 40)"
    ".map(function(a){return {href: a.href, text: (a.innerText || '').slice(0, 180)};})})"
)


def _evaluate_page(socket_url: str) -> dict:
    payload = _cdp(
        socket_url,
        "Runtime.evaluate",
        {"expression": _READ_JS, "returnByValue": True},
        4,
        15.0,
    )
    value = (((payload or {}).get("result") or {}).get("result") or {}).get("value") or ""
    try:
        parsed = json.loads(value) if value else {}
    except json.JSONDecodeError:
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def read_in_window(
    url: str,
    *,
    delay: float = 2.0,
    challenge_wait: float = 40.0,
    binary: str = "",
) -> WindowPage:
    """Open one visible window, wait, and read the page. Never headless."""
    if not desktop_available():
        return WindowPage(url=url, error="No desktop session, so a visible browser window cannot open.")
    program = binary or find_browser()
    if not program:
        return WindowPage(url=url, error="No Chrome, Chromium, or Edge is installed for a visible window.")
    wait_for = max(5.0, float(challenge_wait or 0)) + pause_seconds(delay) + 5.0
    if not _WINDOW.acquire(timeout=wait_for):
        return WindowPage(url=url, error="Another visible browser window is still open.")
    profile = tempfile.mkdtemp(prefix="kerniq-browser-")
    process = None
    try:
        time.sleep(pause_seconds(delay))
        port = _free_port()
        command = browser_command(program, port, profile)
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        socket_url = ""
        for _ in range(40):
            if process.poll() is not None:
                return WindowPage(url=url, error="The browser window closed before the page opened.")
            socket_url = _page_socket(port)
            if socket_url:
                break
            time.sleep(0.25)
        if not socket_url:
            return WindowPage(url=url, error="The browser window did not open a debugger port.")
        try:
            _cdp(socket_url, "Page.enable", {}, 1, 8.0)
        except Exception:
            pass
        try:
            _cdp(
                socket_url,
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"},
                2,
                8.0,
            )
        except Exception:
            logger.info("could not hide the automation flag before navigation")
        moved = _cdp(socket_url, "Page.navigate", {"url": url}, 3, 20.0)
        if isinstance(moved, dict) and moved.get("error"):
            message = moved["error"]
            if isinstance(message, dict):
                message = message.get("message") or message
            return WindowPage(url=url, error=f"The browser did not open the page: {message}")
        time.sleep(pause_seconds(delay))
        deadline = time.monotonic() + max(5.0, float(challenge_wait or 0))
        html = ""
        text = ""
        href = url
        links: list[dict[str, str]] = []
        challenged = False
        while True:
            parsed = _evaluate_page(socket_url)
            html = str(parsed.get("html") or "")
            text = str(parsed.get("text") or "")
            href = str(parsed.get("href") or url)
            links = [row for row in (parsed.get("links") or []) if isinstance(row, dict)]
            challenged = looks_blocked(html + "\n" + text)
            ready = str(parsed.get("ready") or "")
            if ready != "complete" and time.monotonic() + 1 < deadline:
                time.sleep(0.4)
                continue
            if not challenged or time.monotonic() >= deadline:
                break
            time.sleep(2.0)
        return WindowPage(
            url=url,
            final_url=href or url,
            html=html,
            text=text,
            links=links,
            challenged=challenged,
        )
    except Exception as exc:
        logger.warning("visible browser failed: %s", exc)
        return WindowPage(url=url, error=str(exc))
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except Exception:
                process.kill()
        shutil.rmtree(profile, ignore_errors=True)
        _WINDOW.release()


async def open_window(url: str, *, delay: float = 2.0, challenge_wait: float = 40.0) -> WindowPage:
    return await asyncio.to_thread(read_in_window, url, delay=delay, challenge_wait=challenge_wait)
