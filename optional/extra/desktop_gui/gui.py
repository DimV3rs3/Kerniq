"""Native desktop GUI for Kerniq, built on Tkinter.

No browser, no web_ui, no HTTP: the window talks to the core in-process
through :mod:`bridge`. Rendering is append-only and batched — streaming
tokens cost one widget insert per drain tick, never a full re-render.
"""

from __future__ import annotations

import queue
import time
from typing import Callable, Dict, Optional

try:
    import tkinter as tk
except Exception:  # pragma: no cover - headless environments
    tk = None  # type: ignore[assignment]

DRAIN_MS = 70  # how often the UI thread drains the event queue

THEMES: Dict[str, Dict[str, str]] = {
    "dark": {
        "bg": "#14161a",
        "panel": "#1b1e24",
        "fg": "#e8e8e8",
        "muted": "#8a919e",
        "user": "#9ecbff",
        "bot": "#e8e8e8",
        "reasoning": "#7d8590",
        "error": "#ff6b6b",
        "ok": "#5dd97c",
        "warn": "#e5c07b",
        "accent": "#4f8cff",
        "input_bg": "#101216",
    },
    "light": {
        "bg": "#f5f5f5",
        "panel": "#ffffff",
        "fg": "#1f2328",
        "muted": "#6a737d",
        "user": "#0550ae",
        "bot": "#1f2328",
        "reasoning": "#8b949e",
        "error": "#cf222e",
        "ok": "#1a7f37",
        "warn": "#9a6700",
        "accent": "#0969da",
        "input_bg": "#ffffff",
    },
}


class DesktopApp:
    """One native window: chat transcript, input, status bar."""

    def __init__(
        self,
        bridge,
        theme: str = "dark",
        font_size: int = 10,
        on_close: Optional[Callable[[], None]] = None,
    ) -> None:
        if tk is None:
            raise RuntimeError("Tkinter is not available on this system")
        self.bridge = bridge
        self.on_close = on_close
        self.theme_name = theme if theme in THEMES else "dark"
        self.c = THEMES[self.theme_name]
        self._events: "queue.Queue[object]" = queue.Queue()
        self._drain_after: Optional[str] = None
        self._fs = max(6, int(font_size))
        self._root = tk.Tk()
        self._build(font_size)
        self._root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._pump()

    # ----- construction -------------------------------------------------
    def _build(self, font_size: int) -> None:
        root = self._root
        c = self.c
        root.title("Kerniq")
        root.configure(bg=c["bg"])
        try:
            root.geometry("980x680")
            root.minsize(560, 380)
        except tk.TclError:
            pass

        import tkinter.font as tkfont

        try:
            self._mono_family = tkfont.nametofont("TkFixedFont").actual("family")
            self._ui_family = tkfont.nametofont("TkDefaultFont").actual("family")
        except Exception:
            self._mono_family = "TkFixedFont"
            self._ui_family = "TkDefaultFont"
        mono = (self._mono_family, self._fs)
        ui_font = (self._ui_family, self._fs)

        # Top bar
        top = tk.Frame(root, bg=c["panel"])
        top.pack(side="top", fill="x")
        self._title = tk.Label(
            top, text="Kerniq — desktop", bg=c["panel"], fg=c["fg"], font=(self._ui_family, self._fs, "bold")
        )
        self._title.pack(side="left", padx=10, pady=6)
        self._ws = tk.Label(top, text=str(self.bridge.workspace), bg=c["panel"], fg=c["muted"], font=ui_font)
        self._ws.pack(side="left", padx=6)
        for text, command in (
            ("New chat", self.new_chat),
            ("Stop", self.stop),
            ("Theme", self.toggle_theme),
        ):
            b = tk.Button(
                top, text=text, command=command, bg=c["bg"], fg=c["fg"],
                activebackground=c["accent"], activeforeground="#ffffff",
                relief="flat", font=ui_font, padx=10, pady=2,
            )
            b.pack(side="right", padx=4, pady=4)

        # Chat transcript (append-only)
        mid = tk.Frame(root, bg=c["bg"])
        mid.pack(side="top", fill="both", expand=True)
        self._chat = tk.Text(
            mid, bg=c["bg"], fg=c["fg"], insertbackground=c["fg"],
            font=mono, wrap="word", state="disabled", relief="flat",
            padx=12, pady=8, spacing1=2, spacing3=6,
            selectbackground=c["accent"],
        )
        scroll = tk.Scrollbar(mid, command=self._chat.yview)
        self._chat.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self._chat.pack(side="left", fill="both", expand=True)

        self._init_tags()

        # Input row
        bottom = tk.Frame(root, bg=c["panel"])
        bottom.pack(side="bottom", fill="x")
        self._input = tk.Text(
            bottom, height=3, bg=c["input_bg"], fg=c["fg"], insertbackground=c["fg"],
            font=ui_font, wrap="word", relief="flat", padx=10, pady=6,
        )
        self._input.pack(side="left", fill="x", expand=True, padx=(8, 4), pady=6)
        send = tk.Button(
            bottom, text="Send", command=self.send, bg=c["accent"], fg="#ffffff",
            activebackground=c["accent"], activeforeground="#ffffff", relief="flat",
            font=(self._ui_family, self._fs, "bold"), padx=16,
        )
        send.pack(side="right", padx=8, pady=6)

        # Status bar
        self._status = tk.Label(root, text="Ready", bg=c["panel"], fg=c["muted"], anchor="w", font=ui_font)
        self._status.pack(side="bottom", fill="x", padx=10, pady=(0, 6))

        self._input.bind("<Return>", self._on_enter)
        self._input.bind("<Control-Return>", lambda e: (self.send(), "break")[1])

    def _init_tags(self) -> None:
        c = self.c
        t = self._chat
        t.tag_configure("user", foreground=c["user"], font=(self._mono_family, self._fs, "bold"))
        t.tag_configure("assistant", foreground=c["bot"])
        t.tag_configure("reasoning", foreground=c["reasoning"], font=(self._mono_family, self._fs, "italic"))
        t.tag_configure("status", foreground=c["muted"])
        t.tag_configure("error", foreground=c["error"])
        t.tag_configure("ok", foreground=c["ok"])
        t.tag_configure("warn", foreground=c["warn"])
        t.tag_configure("role", foreground=c["muted"])

    # ----- event pump ------------------------------------------------------
    def _pump(self) -> None:
        try:
            self._drain()
        finally:
            self._drain_after = self._root.after(DRAIN_MS, self._pump)

    def _drain(self) -> None:
        buffer_content: list[str] = []
        buffer_reasoning: list[str] = []
        lines: list[tuple[str, str, str]] = []  # (tag, text, prefix)
        done_text: Optional[str] = None
        error_text: Optional[str] = None
        cancelled = False
        try:
            while True:
                ev = self._events.get_nowait()
                kind = ev.kind
                if kind == "content":
                    buffer_content.append(ev.text)
                elif kind == "reasoning":
                    buffer_reasoning.append(ev.text)
                elif kind in ("status", "progress"):
                    lines.append(("status", ev.text, ""))
                elif kind == "done":
                    done_text = ev.text
                elif kind == "error":
                    error_text = ev.text
                elif kind == "cancelled":
                    cancelled = True
        except queue.Empty:
            pass

        if buffer_reasoning:
            self._append("reasoning", "".join(buffer_reasoning), scroll=False)
        if buffer_content:
            self._append("assistant", "".join(buffer_content), scroll=True)
        for tag, text, _prefix in lines:
            self._append(tag, text, scroll=True)
        if done_text is not None:
            self._append("ok", "— done —", scroll=True)
            self._set_status("Done")
            self._set_input_enabled(True)
        if error_text is not None:
            self._append("error", f"Error: {error_text}", scroll=True)
            self._set_status("Error")
            self._set_input_enabled(True)
        if cancelled:
            self._append("warn", "— stopped —", scroll=True)
            self._set_status("Stopped")
            self._set_input_enabled(True)

    # ----- widget helpers --------------------------------------------------
    def _append(self, tag: str, text: str, scroll: bool = True) -> None:
        if not text:
            return
        chat = self._chat
        near_bottom = self._near_bottom()
        chat.configure(state="normal")
        chat.insert("end", text, (tag,))
        if scroll and near_bottom:
            chat.see("end")
        chat.configure(state="disabled")

    def _near_bottom(self) -> bool:
        try:
            first, last = self._chat.yview()
            return last > 0.97
        except Exception:
            return True

    def _set_status(self, text: str) -> None:
        try:
            self._status.configure(text=text)
        except Exception:
            pass

    def _set_input_enabled(self, enabled: bool) -> None:
        try:
            state = "normal" if enabled else "disabled"
            self._input.configure(state=state)
            if enabled:
                self._input.focus_set()
        except Exception:
            pass

    # ----- actions ------------------------------------------------------------
    def send(self) -> None:
        try:
            text = self._input.get("1.0", "end").strip()
        except Exception:
            text = ""
        if not text:
            return
        if self.bridge.busy:
            self._set_status("An agent run is already active.")
            return
        try:
            self._input.delete("1.0", "end")
        except Exception:
            pass
        self._append("user", "▸ " + text + "\n", scroll=True)
        self._set_status("Processing…")
        self._set_input_enabled(False)

        def _on_event(ev) -> None:
            self._events.put(ev)

        if not self.bridge.run_task(text, _on_event):
            self._set_status("An agent run is already active.")
            self._set_input_enabled(True)

    def stop(self) -> None:
        self.bridge.cancel()
        self._set_status("Cancelling…")

    def new_chat(self) -> None:
        if self.bridge.busy:
            self.stop()
        self.bridge.reset_history()
        self._chat.configure(state="normal")
        self._chat.delete("1.0", "end")
        self._chat.configure(state="disabled")
        self._set_status("New chat")
        self._set_input_enabled(True)

    def toggle_theme(self) -> None:
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.c = THEMES[self.theme_name]
        try:
            self._apply_theme()
        except Exception:
            pass

    def _apply_theme(self) -> None:
        c = self.c
        root = self._root
        root.configure(bg=c["bg"])
        for widget in (self._input,):
            widget.configure(bg=c["input_bg"], fg=c["fg"])
        self._chat.configure(bg=c["bg"], fg=c["fg"])
        self._status.configure(bg=c["panel"], fg=c["muted"])
        self._init_tags()

    def _on_enter(self, event):
        # Enter sends; Shift+Enter inserts a newline.
        if event.state and (event.state & 0x1):  # Shift mask on most platforms
            return None
        self.send()
        return "break"

    def _on_close(self) -> None:
        try:
            self.bridge.cancel()
        except Exception:
            pass
        if self._drain_after is not None:
            try:
                self._root.after_cancel(self._drain_after)
            except Exception:
                pass
            self._drain_after = None
        try:
            self._root.destroy()
        except Exception:
            pass
        if self.on_close:
            try:
                self.on_close()
            except Exception:
                pass

    def run(self) -> None:
        """Blocking main loop (runs on the window's own thread)."""
        self._set_input_enabled(True)
        self._root.mainloop()


def open_window(bridge, theme: str = "dark", font_size: int = 10) -> None:
    """Create and run one desktop window on the current thread."""
    app = DesktopApp(bridge, theme=theme, font_size=font_size)
    app.run()