# Kerniq 0.2.1

Language: **English** | [Русский](docs/ru/README.ru.md)

Kerniq is a local-first platform for AI agents. One process takes a task, asks a model, runs the tools that model requests, and keeps the session. The same loop is used by the command line, the Web UI, and the MCP server. A model provider or a plugin is an adapter. It is not a second copy of the loop.

File tools may touch only the workspace you set. The model is shown `./workspace` and `./attachments`, never the real directory, on Linux, Windows, and macOS, including when server mode is off. `run_command` is not an operating-system sandbox: by default it cannot use sudo, inspect the host, or leave those folders. A desktop agent setting, off by default, can allow real paths and privileged commands after a 5-second confirmation. Server mode does not offer that setting. It still refuses disk wipes, formatting, and shutdown. Approvals and limits are described in [docs/architecture/security.md](docs/architecture/security.md).

## What it does

- Runs a task against a local or hosted model. Built-in providers include LM Studio, Ollama, OpenAI, Grok, Anthropic, Gemini, Groq, Mistral, DeepSeek, OpenRouter, and the Claude Code CLI. Grok uses the xAI Responses API (`POST /v1/responses`), not chat completions. `mock` is the offline provider used by tests and by `kerniq run --provider mock`.
- Shares one settings store between the CLI and the Web UI: agent, API, prompt, chat, and interface in `state/settings.json`, tool values in `state/tools.json`, plugin values in `state/plugins.json`.
- Ships tool packs for files, the workspace shell, the web, and the plan. The live list is `kerniq tools list`. A picture is sent only when the provider catalog says that model can see images. The model looks at a file with `view_image`, not by reading the bytes as text.
- Keeps Plan mode and Act mode separate. Each mode has its own plan.
- Loads plugins from folders under `plugins/`. That folder starts empty. The CLI and the MCP server do not need a plugin. Web UI, Context Compact, Plugin Manager, and Skill Manager are the base set in `optional/base/`. The installer asks whether to copy them. Each one works on its own, and any of them can be removed. Everything else is a separate plugin, installed into `plugins/` from a zip or a repository. A plugin's own tools stay out of the agent's command list unless that plugin's manifest says so. A plugin can add a screen to another plugin only when the host declares a slot for it. Skill Manager imports `SKILL.md` skills from GitHub or a folder. The model sees the name and description first and loads the instructions with `skill_load`.
- Includes server mode. One Kerniq process serves every browser. Each browser is a separate user with its own chats and its own workspace. MySQL is optional.
- On a phone held upright, the Web UI stays in the agent chat. Landscape and desktop keep the editor layout.

## Install and launch

Kerniq needs Python 3.11 or newer, with no upper limit. 3.14 and later are fine. Windows 10 and 11, current Linux, and macOS are supported. Windows 7 and 8 are not.

The installers and the window launchers are in `scripts/`. They do not use sudo and they do not install into the system Python. They create a project `.venv`.

| File | Use |
|------|-----|
| `scripts/install.bat`, `scripts/install.ps1` | Install on Windows |
| `scripts/install.sh` | Install on Linux and macOS. On Linux a terminal also asks about server mode. Enter means no. |
| `scripts/web_install.sh`, `scripts/web_install.ps1` | Clone the repository into a folder you choose, then run the installer above |
| `scripts/kerniq-ui.bat`, `scripts/kerniq-ui.vbs` | Start the Web UI on Windows without a console (`kerniq-ui.vbs`) or with one (`kerniq-ui.bat`) |
| `scripts/kerniq-ui.sh` | Start the Web UI on Linux and macOS |
| `scripts/uninstall.bat`, `scripts/uninstall.ps1`, `scripts/uninstall.sh` | Remove the install. See Uninstall below. |

```bat
scripts\install.bat A
```

```bash
bash scripts/install.sh A
```

`A`, `B`, and `C` are the same on every system. `A` copies the four base plugins. `B` copies the ones you name (`KERNIQ_PLUGINS=web_ui,skill_manager`, or a prompt). `C` is CLI and MCP only. With no terminal and no `KERNIQ_INSTALL_OPTION`, the installer chooses `C` and prints how to add plugins later. `kerniq plugins install-defaults` copies all four from `optional/base/` without downloading them.

On a terminal the questions come first, in this order:

1. Base plugins (`A`, `B`, or `C`).
2. Settings database. This is optional. Pressing Enter skips it and settings stay in JSON files. It is a suggestion, not a requirement. Saying yes looks for SQLite, MySQL, or PostgreSQL and then asks how to connect. One ready driver is selected without a menu.
3. Linux only: server mode. The question does not recommend an answer. Pressing Enter means no. Windows and macOS are not asked. `--server` and `--no-server` skip the question on every system.

The core install runs after those answers: a project `.venv`, then `pip install -e .`, then the plugins you accepted. If you agreed to a database, Kerniq connects after the packages are installed. If you agreed to server mode, `kerniq server init` runs at the end. A non-interactive install asks nothing: option `C`, JSON files, and no server mode.

## Internet installers

GitHub Releases can carry small installers that do not contain the source. Each one clones `https://github.com/DimV3rs3/Kerniq.git` into a folder you choose (the suggestion on disk is your home directory, `Kerniq`), then runs `scripts/install.sh` or `scripts/install.bat`. That is the same sequence as above: base plugins, an optional database, the core install, and on Linux the server-mode question.

| File | System |
|------|--------|
| `Kerniq-Setup-Windows.msi` | Windows web installer. It does not include Python or the source. Git for Windows must already be installed. |
| `Kerniq-Setup-Linux.run` | Linux. `bash Kerniq-Setup-Linux.run` |
| `kerniq-setup_0.1.12_all.deb` | Linux package. It only installs the command `kerniq-setup`. It does not clone the repository as root. Run `kerniq-setup` yourself. |
| `Kerniq-Setup-macOS.command` | macOS Terminal script, not a notarized package. `bash Kerniq-Setup-macOS.command` |

The sources are `scripts/web_install.sh`, `scripts/web_install.ps1`, and `scripts/packaging/`. This tree does not contain a private key, so the files are unsigned until you sign them.

Publish them from a computer you trust:

```bash
bash scripts/packaging/sign_release.sh \
  Kerniq-Setup-Windows.msi \
  Kerniq-Setup-Linux.run \
  Kerniq-Setup-macOS.command \
  kerniq-setup_0.1.12_all.deb
```

That writes `SHA256SUMS` in the current directory. If `gpg` already has a secret key, it also writes `SHA256SUMS.asc`. Otherwise sign the checksum file yourself:

```bash
gpg --detach-sign --armor SHA256SUMS
```

Windows Authenticode needs your certificate, on Windows:

```bat
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a Kerniq-Setup-Windows.msi
```

Until that signature exists, SmartScreen says the publisher is unknown (More info, then Run anyway). macOS `codesign`, `notarytool`, and `stapler` run only on a Mac, and only if you build a real `.pkg` there. The file in the release is the `.command` script.

On GitHub: the repository → Releases → Draft a new release → tag `v0.2.1` → upload the four installers, `SHA256SUMS`, and `SHA256SUMS.asc` → Publish. The build number is not the tag.

Someone who downloads them can check:

```bash
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS
```

What the installer does:

1. It looks for Python 3.11+ (`KERNIQ_PYTHON`, then `.venv`, then `PATH`). On Linux and macOS, if none is found, it downloads a private CPython into `.kerniq/runtime` and does not ask for root.
2. It creates `.venv` in the project and installs there. Set `KERNIQ_SYSTEM_PYTHON=1` only if you really want the interpreter you already have. That path fails on Debian and Ubuntu (PEP 668). sudo does not fix it.
3. Install goes through `python -m pip install -e .`. MCP is a normal dependency, not an extra. A missing `pip` command does not matter.
4. Before installing, it records the packages already present. Uninstall removes only packages that were not there before. `.venv` is deleted only when this install created it.

From the repository root you can also install by hand:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m Kerniq plugins install-defaults
```

Optional extras: `dev` (pytest, ruff, mypy), `mysql` (PyMySQL, only for server mode with MySQL). `mcp` remains as an extra so older commands that asked for `.[mcp]` still resolve.

Start the Web UI after install:

```bash
kerniq plugins ui
```

The default address is `http://127.0.0.1:8765`. If Python was not on `PATH` and the installer created an environment, use the launcher instead:

```bat
.kerniq\kerniq.cmd plugins ui
scripts\kerniq-ui.vbs
```

```bash
.kerniq/kerniq plugins ui
bash scripts/kerniq-ui.sh
```

Stop the UI from the status bar, or with Ctrl+C in the terminal that started it. Console noise is **Plugins → Web UI → Console log level** (default: warnings only). A saved host of `0.0.0.0`, LAN access, or server mode listens on every interface. The console prints the address. A host change applies on the next start.

## Commands

`kerniq` and `python -m Kerniq` are the same program after install. `kerniq --help` prints the command list. `kerniq --version` prints `0.2.1`. Every flag is in [docs/cli.md](docs/cli.md).

| Command | What it does |
|---------|----------------|
| `kerniq doctor` | Checks the configuration, extras, and whether LM Studio answers. |
| `kerniq run --task "Say hello" --provider mock` | Runs one task. `--workspace` overrides the saved workspace. `--provider` overrides the saved provider. A named provider that is down exits with an error. It does not switch to another provider. The only fallback is the default path: saved provider is LM Studio, you did not pass `--provider`, and LM Studio is unreachable. The CLI then uses mock and says so. |
| `kerniq models list` | Prints provider ids, then LM Studio models if that server answers. Also `loaded`, `load`, `unload-all`. |
| `kerniq tools list` | Tools the agent can see, and the short phrase the UI shows. `tools settings` and `tools set KEY VALUE` read and write `state/tools.json`. |
| `kerniq plugins list` | Plugins found under `plugins/`. `plugins validate` writes missing defaults and refuses values the schema rejects. `plugins set ID -s name value` saves one plugin setting. |
| `kerniq plugins ui` | Starts the Web UI and blocks until Ctrl+C. `--host` and `--port` apply to this process only. `-s name value` saves a Web UI setting before the server starts. `kerniq autostart on` starts that same UI in the background at the next sign-in. |
| `kerniq settings show` | Prints the shared settings. `settings set api.max_tokens null` leaves one reply uncapped. |
| `kerniq sessions list` | Sessions written by `kerniq run` under `sessions/`. `sessions show ID` prints one. |
| `kerniq server show` | Server-mode bind address, storage, and whether an API key exists. `server key` prints the key a remote console must send. `server init` creates the optional database. Kerniq creates the database. You do not create it first. |
| `kerniq mcp serve` | Exposes an allow-list of tools over stdio. See [docs/mcp/server.md](docs/mcp/server.md). |
| `pytest tests/ -v` | The standard suite. It does not need an API key, a network, or LM Studio. |

A remote console talks to a Kerniq that is already running. It needs both the address and the key. The key does not find the server.

```bash
kerniq run --server http://HOST:8765 --api-key KEY --task "Read the project"
```

`KERNIQ_SERVER` and `KERNIQ_API_KEY` are the same two values. `KERNIQ_ROOT` is the project folder when plugin discovery cannot find `plugins/`.

## Using Kerniq

1. Install, then start `kerniq plugins ui` or run `kerniq run --task "..."`.
2. Choose a provider in **API & model**, or pass `--provider`. LM Studio chat is `POST /v1/chat/completions`. Load and unload use `/api/v1/models`. Hosted providers need their own key.
3. Set the workspace. That directory is the only place file tools may read and write. In the Web UI, type a path or use Browse. Browse is hidden in server mode, because the browser is not on the server's disk.
4. Send a task. Kerniq checks the tool arguments, the workspace boundary, and the approval policy, then runs the tool and sends the result back. The loop stops when the task is done, when you cancel it, or when a limit is hit (iterations, tool calls, or time).
5. `kerniq run` stores that session under `sessions/` as JSON. The Web UI stores chats for the current user.

Platform defaults that are not per-user (LM Studio URL, limits, the MCP allow-list, `auto_install_deps`) live in `state/platform.toml`. There is no `config/` directory. The file is created on first use when it is missing, and it is never overwritten after that. User settings (agent, API, prompt, chat) stay in `state/settings.json`. `kerniq plugins validate` writes missing component defaults and drops a component that is no longer installed.

Context trimming in the core keeps the system prompt, the original user goal, and the newest complete tool-call groups. Token counts are an estimate (`len/4`) unless the provider returns usage or a context length. Context Compact is optional. When it is installed it can replace older turns with a memory note. When it is not, the core still trims the window.

### System readings

Kerniq reads this computer's operating system, CPU, memory, and, when `nvidia-smi` is present, GPU memory. Those readings stay on this computer. They are not sent to a model provider, to GitHub, or to any other host. A separate plugin may use the same local readings. It is not part of this tree.

### Plugins

A plugin is one folder. Kerniq discovers `plugins/<name>/manifest.toml` and `main.py`. It does not import plugins by name. Tools that belong to the plugin go in `plugins/<name>/tools/` and load with the plugin. They stay inside the plugin. They are not added to the agent's command list unless that plugin's `manifest.toml` contains:

```toml
[tools]
expose_to_agent = true
```

The default is hidden. Hidden tools are also left out of `kerniq tools list`, the system prompt, and MCP.

The plugins that can be copied in at install time are the Web UI, Context Compact, the Plugin Manager, and Skill Manager. They are not part of the core. Anything else is a separate plugin. Install it into `plugins/` and restart, or use the Plugins tab once the Web UI is installed.

Kerniq looks for a newer release of itself, and of plugins that are already installed, once when the UI or the CLI starts. That is one request, kept for six hours. Interface settings has Auto-update Kerniq and Auto-update plugins. Both start on. After an update is installed, Kerniq restarts. Settings stay.

A plugin may attach to another plugin only where the host allows it. The host returns slot names from `extension_slots()`. The other plugin offers `{host, slot, id, label, icon}` from `contributions()`. An offer is kept only when the host lists that slot. The Web UI offers `settings` and `panel`. Details: [docs/plugins/development.md](docs/plugins/development.md).

`create_file`, `write_file`, `edit_file`, and `read_file` refuse `.doc`, `.docx`, `.xls`, `.xlsx`, `.ppt`, `.pptx`, `.odt`, `.ods`, and `.odp`. Those files are not plain text. A separate plugin can handle them. It is not part of this tree.

### Server mode

Server mode is part of Kerniq, not a plugin. Turn it on in the Web UI, or before start:

```bash
kerniq plugins ui -s host 0.0.0.0 -s server_mode true
kerniq server key
```

- The site sets a cookie that is only a user id. A browser without a cookie becomes a new user.
- Chat, model, and interface settings stay in that browser. The API key is encrypted in the browser. The server does not store it and does not send a saved key back.
- Each user gets a private folder under the admin root: `workspace/` and `attachments/`. The model is shown `./workspace` and `./attachments`, never the cookie id and never a disk path. The browser still addresses that folder as `/workspace`.
- Right-click download (a file, a folder as a zip, or the open directory when the click is on empty space) exists only in server mode. "Show in explorer" and Browse are not shown there.
- MySQL is optional. Without it, chats stay in JSON and Kerniq says so on every start. `kerniq server init` creates the database when you want one.
- When the site listens on `0.0.0.0`, Kerniq prints every LAN address. `127.0.0.1` is the server itself. Private addresses work only on the same network. If the page does not load, allow that TCP port in the host firewall and in the cloud security group.
- Models are not unloaded while a task is running. The next task waits.
- An administrator can move the directory that holds user homes onto another disk, and can set a per-user disk quota. Kerniq tells the model when that user's disk is nearly full.

```bash
kerniq server show
kerniq server set users-root /mnt/disk/kerniq-users
kerniq server set quota-gb 8
```

### Web UI on a phone

Portrait (the screen is taller than it is wide, and no wider than 820px) is the agent chat only. The round Kerniq mark opens the chat list. The list slides over the chat: the chat keeps its size, moves 30% to the right, and dims. The list covers about 30% of that chat. A pencil button starts a new chat. The bottom bar is attach, the message field, and send. The bar is about 88% of the width until the field is focused, then it uses the full width. Settings open from the chat list and slide down from the top. The section list is icons. Two-column settings become one column. Save floats at the lower left, with Cancel beside it. Turn the phone sideways, or use a wider window, and the desktop editor layout returns, including the layout you last saved.

## Uninstall

```bat
scripts\uninstall.bat
```

```bash
bash scripts/uninstall.sh
```

Uninstall resets settings, `sessions/`, `logs/`, and `state/`, then removes only the packages this install added. Deleting the project files as well is a separate wipe: `uninstall.bat --wipe-project` (the shell script accepts the same flag). A `.venv` or a private Python runtime is removed only if this install created it.

## Documentation

- [docs/cli.md](docs/cli.md) – every command and flag
- [CHANGELOG.md](CHANGELOG.md) – what changed since 0.1.8
- [docs/architecture/overview.md](docs/architecture/overview.md) – how the pieces fit
- [docs/architecture/security.md](docs/architecture/security.md) – workspace and approvals
- [docs/plugins/development.md](docs/plugins/development.md) – writing a plugin
- [docs/plugins/settings.md](docs/plugins/settings.md) – tool and plugin settings
- [docs/mcp/server.md](docs/mcp/server.md) – exposing tools to other clients

## License

MIT. See [LICENSE](LICENSE).
