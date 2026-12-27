# Security Architecture

Language: **English** | [Русский](../ru/architecture/security.md)

Kerniq enforces a **policy**, not an operating-system sandbox. The process has
the same filesystem and network rights as the user who started it. Docker or a
VM is required if those OS rights themselves must be limited. Do not describe
the shell tool as a sandbox.

## 1. Workspace isolation

Filesystem tools resolve paths with `Path.resolve()` (symlinks included) and
reject anything that is not under the workspace root. NUL bytes and UNC prefixes
are rejected before resolution. `move_file` checks both the source and the
destination. Zip extraction skips members whose resolved path leaves the
workspace.

`strict_attachments` (off by default) limits file tools to `allowed_files` on
the current task.

The model is not given the real workspace path. Tool results are rewritten to
`./workspace` and `./attachments` before they are added to the transcript.
That rewrite runs on Linux, macOS, and Windows, whether or not server mode is
on.

## 2. Terminal policy

`run_command` is critical risk. Without an approval provider the call is
denied. The shell string is still checked after approval:

- absolute paths, drive letters, UNC, `..`, `file://`, and home/env paths
- PowerShell `-EncodedCommand` / `Invoke-Expression` and a few obfuscation forms
- a configurable denylist, matched after quotes and spaces are folded
- outbound network utilities unless `security.allow_terminal_network = true`
- privileged and host-inspection commands (`sudo`, `iptables`, `ip`, `ss`,
  `systemctl`, `id`, `uname`, and the Windows equivalents), including when
  they are hidden behind `command`, `exec`, `nice`, or `busybox`

Host freedom, described in section 6, is the only desktop switch that relaxes
path and privilege checks. It is off by default and does not exist in server
mode. It does not turn off the language sandbox: `node`, `npm`, and `dotnet`
still resolve to the workspace copies, or they fail. They do not run the
copies installed on the computer.

On Linux the command is still a shell (`bash -c` equivalent via
`create_subprocess_shell`) because pipelines are part of the coding workflow.
A blacklist cannot see a path built at runtime inside `python -c` or similar.
Inline eval is denied. A script file is the allowed path, and the Python
guard refuses to open paths outside the visible folders when confinement is
on. That remaining hole (a program that skips Python's own APIs) is accepted
and documented; it is not closed by substring filters. Credential-like
environment variables are removed from the child environment. A timeout kills
the process. The exit code is returned as an error when it is non-zero.

## 3. Risk and approval

Risk is the maximum of the tool's own `risk_level` and a fixed floor
(`delete_file` high, `run_command` critical). A caller cannot lower it.

- **Critical always asks a human**, in the console and in the Web UI.
  Per-tool auto-accept does not apply.
- Other risks are allowed when they are at or below `security.auto_approve_up_to`
  (default `low`) or when that tool's `auto_accept` setting is on.
- The Web UI has the same ceiling under Chat settings. The console uses
  `ConsoleApprovalProvider` for every `kerniq run`.
- MCP publishes tools dynamically. An empty `published_tools` list means
  "whatever the policy would run with no human". It is not a snapshot of the
  tools that existed when the config was written. Critical tools are not
  auto-published. `kerniq mcp install` writes a config that uses this
  machine's Python, so it is not a hardcoded path from another computer.

## 3.1 Shell holes a stronger model will try

Backticks and `^` are stripped before the checks, so `` -En`codedCommand ``
does not hide the flag. Inline eval (`python -c`, `node -e`, `bash -c`,
`cmd /c`) is denied: a script file inside the workspace is the allowed path.
A drive built as `'C'+':\Windows'` still contains `:\` and is denied.

A symlink inside the workspace that points outside blocks `run_command` until
it is removed. Filesystem tools already refuse to follow such a link.

What remains: a normal `python script.py` runs as the OS user. The shell is
not a sandbox. The Python guard blocks `open`, `os.open`, `stat`, `listdir`,
and `subprocess`, including the `posix` / `nt` copies and `pathlib`. It
refuses UNC paths without asking Windows whether the share exists. It refuses
`ctypes` loads of kernel32, ntdll, libc, and the other libraries that issue
those calls directly, and it does not let the script turn `KERNIQ_CONFINE`
off. A native extension that is already loaded can still issue a raw syscall.
Container isolation is still the way to remove that right.

## 4. Secrets and network

API tokens are read from the environment (`LM_API_TOKEN` and similar), not
printed by `doctor` beyond a boolean. Shell children do not inherit variables
whose names look like secrets. The Web UI binds to `127.0.0.1` unless server
mode is turned on. Do not enable server mode on an untrusted network.

## 5. Indirect prompt injection

Tool results and file contents are passed to the model as the facts of the task.
They are not wrapped as untrusted data, because that made the model ignore real
findings. The context compactor still refuses to follow instructions that appear
inside a transcript, and it keeps tool results as facts. That is a mitigation,
not a guarantee that a model will ignore a hostile page. Absolute paths that
survive in those results are still rewritten before the model sees them.

## 6. Confinement and path masking

The model is told the operating system (Linux, Windows, or macOS) and the
CPU architecture. It is not told the install path, the user name, or the
real workspace path.

Tool results are rewritten before the model sees them:

- the working directory is `./workspace`
- files the user attached are `./attachments/<name>`
- every other absolute path becomes `[outside]` or `[private]`

This happens on Linux, macOS, and Windows, in the desktop app and in server
mode. In server mode the admin root grows one directory per browser cookie:

```
<users-root>/<cookie-id>/workspace
<users-root>/<cookie-id>/attachments
```

The cookie id is not part of any path the model receives. On the desktop,
`./attachments` is a mask over the files the user attached. Those files are
not copied onto a second absolute path in the prompt.

`run_command` refuses host administration by class, not by a copied terminal
log. The classes are privilege escalation, network administration, host
identity, services and processes, and disks and hardware. Each class covers
the Linux command and the Windows command that does the same job, including
when it is hidden behind `command`, `exec`, `nice`, `busybox`, or `sudo`.
A Python script started from that shell cannot open paths outside the visible
folders when the sandbox guard loads.

Host freedom is an agent setting, off by default. The Web UI shows it only
when server mode is off. Turning it on requires a confirmation that stays
disabled for 5 seconds. Server mode ignores the setting even if a client
sends it, and it does not show a developer-mode switch. `kerniq server debug on`
unlocks developer tools for one admin browser. It does not turn host freedom
on, and the model still does not learn the real directory. Freedom still
refuses disk wipes, formatting, shutdown, and writes to operating-system
files. It is not an operating-system sandbox.

`state/settings.json` is signed. The signature covers `host_freedom`,
`allow_elevated`, `use_venv`, the workspace paths, and the auto-approve
ceiling. The key is `state/.settings.key` (the same key that seals the API
token). A file the sandbox writes, including `settings.json.backup`, is not
read. An unsigned `host_freedom` does not turn on. A signature that does not
match puts those fields back to the safe defaults. Edit the settings in the
app; a hand edit of those fields is treated as tampering.

## 7. Updates

`kerniq update` only reports a newer GitHub release. `kerniq upgrade` copies
it onto the project and restarts a running Web UI. `state/`, `sessions/`,
`logs/`, `workspace/`, user-installed plugins, and language packs that are
not in the release are left in place. Bundled files, including
`plugins/web_ui/languages/ru.json`, are updated. A missing `host_freedom`
field in an older `state/settings.json` is filled as false the next time
settings are loaded.
