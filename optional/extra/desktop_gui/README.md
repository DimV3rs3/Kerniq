# Desktop GUI

Язык: [English](README.md) | [Русский](README.ru.md)

A **native** desktop window for Kerniq, built on Tkinter. No browser, no
webview, no web_ui, no HTTP: the window talks to the core in-process. The
plugin never owns the agent — closing the window does not stop Kerniq.

## Why native

- Tkinter ships with Python on Windows and needs `python3-tk` on Linux.
- No browser process means far less memory than any web-based shell.
- Rendering is append-only and batched (~70 ms drain): streaming tokens cost
  one widget insert per batch, never a full re-render.
- The agent runs in-process through the same stack the CLI builds for
  `kerniq run` (provider, tool registry, security policy, runtime options),
  so there is no polling hop between the model and the window.

## What it does

- Chat with the agent; the workspace comes from your Kerniq settings
  (`agent.workspace`, default `./workspace`).
- Token streaming: LM Studio / OpenAI-compatible / Grok providers stream
  through the `on_stream_delta` hook, which the bridge forces on for the
  window regardless of the `chat.streaming` setting.
- Buttons: **New chat** (clears history), **Stop** (cancels the run through
  the orchestrator `cancel_check`), **Theme** (dark/light).
- Enter sends, Shift+Enter adds a newline.
- Session history lives in memory per window; a new chat starts fresh.

## Settings

| Key | Default | Meaning |
|-----|---------|---------|
| `theme` | `dark` | `dark` or `light` |
| `font_size` | `10` | Font size, 8–24 |

```bash
kerniq plugins set desktop_gui -s theme light
```

## Actions

| Action | What it does |
|--------|--------------|
| `open_desktop` | Opens the native window (one at a time) |

The action button appears in the Web UI plugin list, and the same code path
runs server-side. On a headless server Tkinter cannot open a window; the
action then returns a friendly error instead of crashing.

## Install

```bash
kerniq plugins install --path plugins/desktop_gui
```

Restart Kerniq after an install. `kerniq plugins list` should show
`desktop_gui` as `on`.