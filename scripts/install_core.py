#!/usr/bin/env python3
"""Shared Kerniq installer. Called by install.sh, install.ps1, and install.bat.

Never uses sudo. Never installs into the system interpreter unless
KERNIQ_SYSTEM_PYTHON=1. A failed plugin does not undo the core install.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / ".kerniq"
BASE_HELP = (
    "  1. web_ui            browser UI\n"
    "  2. plugin_manager    install and update other plugins\n"
    "  3. skill_manager     Agent Skills (SKILL.md)\n"
    "  4. context_compact   replace old turns with a memory note\n"
)


def say(text: str = "") -> None:
    print(text, flush=True)


def die(text: str, code: int = 1) -> None:
    print(f"kerniq install: {text}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
    say("+ " + " ".join(cmd))
    try:
        return subprocess.run(
            cmd,
            cwd=str(cwd or ROOT),
            text=True,
            capture_output=True,
            check=check,
        )
    except FileNotFoundError as exc:
        die(f"Command not found: {cmd[0]} ({exc})")
    except OSError as exc:
        die(f"Could not run {cmd[0]}: {exc}")
    raise AssertionError("unreachable")


def _venv_python(root: Path) -> Path:
    if os.name == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def _inside_project_venv(root: Path) -> bool:
    try:
        return Path(sys.prefix).resolve() == (root / ".venv").resolve()
    except OSError:
        return False


def _host_triple() -> str | None:
    import platform

    system = platform.system()
    machine = platform.machine().lower()
    if system == "Linux" and machine in {"x86_64", "amd64"}:
        return "x86_64-unknown-linux-gnu"
    if system == "Linux" and machine in {"aarch64", "arm64"}:
        return "aarch64-unknown-linux-gnu"
    if system == "Darwin" and machine in {"arm64", "aarch64"}:
        return "aarch64-apple-darwin"
    if system == "Darwin" and machine == "x86_64":
        return "x86_64-apple-darwin"
    if system == "Windows" and machine in {"amd64", "x86_64"}:
        return "x86_64-pc-windows-msvc"
    return None


def _can_make_venv(python: str) -> bool:
    """True when this interpreter can create a venv that contains pip."""
    try:
        probe = subprocess.run(
            [python, "-c", "import ensurepip, venv"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _release_ok(python: Path) -> bool:
    """Final CPython 3.11 or newer. No upper bound. Pre-releases are refused."""
    try:
        probe = subprocess.run(
            [
                str(python),
                "-c",
                "import sys; v=sys.version_info; "
                "raise SystemExit(0 if v.releaselevel=='final' and v[:2] >= (3, 11) else 1)",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _private_python_exe(root: Path) -> Path | None:
    if os.name == "nt":
        candidates = [
            root / ".kerniq" / "runtime" / "python" / "python.exe",
            root / ".kerniq" / "runtime" / "python.exe",
        ]
    else:
        candidates = [
            root / ".kerniq" / "runtime" / "python" / "bin" / "python3",
            root / ".kerniq" / "runtime" / "python" / "bin" / "python",
        ]
    for candidate in candidates:
        if candidate.is_file() and _can_make_venv(str(candidate)) and _release_ok(candidate):
            return candidate
    return None


def download_private_python(root: Path) -> Path:
    """Download a standalone CPython that includes ensurepip. No root required."""
    if os.environ.get("KERNIQ_NO_DOWNLOAD") == "1":
        die(
            "This Python cannot create a virtual environment (ensurepip is missing). "
            "KERNIQ_NO_DOWNLOAD=1 is set, so a private interpreter was not downloaded. "
            "Install python3-venv for this interpreter, or unset KERNIQ_NO_DOWNLOAD."
        )
    trip = _host_triple()
    if not trip:
        die(
            "This Python cannot create a virtual environment, and there is no private "
            f"CPython build for {os.name} {__import__('platform').machine()}."
        )
    say("This Python has no working venv (common on Debian/Ubuntu without python3-venv).")
    say("Downloading a private CPython into .kerniq/runtime. No sudo.")
    import json
    import re
    import tarfile
    import urllib.request

    api = "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest"
    request = urllib.request.Request(api, headers={"User-Agent": "Kerniq-installer", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        die(f"Could not ask GitHub for a Python build ({exc}). Install Python 3.11+ with the venv module and run the installer again.")
    stable = re.compile(r"cpython-(\d+)\.(\d+)\.(\d+)\+")
    url = ""
    chosen = ""
    best: tuple[int, int, int] = (-1, -1, -1)
    for asset in payload.get("assets") or []:
        name = str(asset.get("name") or "")
        if "freethreaded" in name or "debug" in name or "stripped" in name:
            continue
        if trip not in name or "install_only" not in name or not name.endswith(".tar.gz"):
            continue
        match = stable.search(name)
        if not match:
            continue
        rank = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if rank < (3, 11, 0):
            continue
        if rank > best:
            best = rank
            chosen = name
            url = str(asset.get("browser_download_url") or "")
    if not url:
        die(f"No install_only CPython 3.11 or newer for {trip} was listed in the latest release.")
    say(f"Downloading {chosen}")
    archive = root / ".kerniq" / "python.tar.gz"
    dest = root / ".kerniq" / "runtime"
    try:
        archive.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, archive)
    except Exception as exc:
        if archive.exists():
            archive.unlink(missing_ok=True)
        die(f"Download failed ({exc}).")
    if dest.exists():
        import shutil

        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(dest)
    except Exception as exc:
        die(f"Could not unpack the downloaded Python ({exc}).")
    finally:
        if archive.exists():
            archive.unlink(missing_ok=True)
    found = _private_python_exe(root)
    if found is None:
        die("The archive unpacked, but it has no Python that can create a venv.")
    os.environ["KERNIQ_CREATED_RUNTIME"] = "1"
    say(f"Private Python: {found}")
    return found


def _make_venv(base_python: Path, root: Path) -> Path:
    target = _venv_python(root)
    broken = root / ".venv"
    if broken.exists() and not target.is_file():
        import shutil

        shutil.rmtree(broken, ignore_errors=True)
    if not target.is_file():
        say(f"Creating {root / '.venv'} with {base_python}")
        created = subprocess.run([str(base_python), "-m", "venv", str(root / ".venv")], cwd=str(root))
        if created.returncode != 0 or not target.is_file():
            if broken.exists():
                import shutil

                shutil.rmtree(broken, ignore_errors=True)
            return Path()
        os.environ["KERNIQ_CREATED_VENV"] = "1"
    return target


def ensure_project_venv(root: Path) -> None:
    """Re-exec inside <root>/.venv. The system site-packages are not used."""
    if os.environ.get("KERNIQ_SYSTEM_PYTHON") == "1":
        say("KERNIQ_SYSTEM_PYTHON=1: installing into this interpreter.")
        say("Debian and Ubuntu often refuse that (externally-managed-environment).")
        say("Leave the variable unset to use a project .venv. sudo is not required and will not help.")
        return
    if _inside_project_venv(root):
        if not _release_ok(Path(sys.executable)):
            die("This .venv is not a final Python 3.11 or newer. Delete .venv and run the installer again.")
        return
    target = _venv_python(root)
    if target.is_file() and not _release_ok(target):
        import shutil

        say(f"Removing {root / '.venv'}: it is not a final Python 3.11 or newer.")
        shutil.rmtree(root / ".venv", ignore_errors=True)
        target = _venv_python(root)
    base = Path(sys.executable)
    if not target.is_file():
        if not _can_make_venv(str(base)):
            private = _private_python_exe(root)
            base = private or download_private_python(root)
        made = _make_venv(base, root)
        if not made.is_file():
            say("The first interpreter could not create .venv. Trying a private CPython.")
            private = _private_python_exe(root) or download_private_python(root)
            made = _make_venv(private, root)
        if not made.is_file():
            die(
                "Could not create .venv. Kerniq did not change the system Python and did not use sudo. "
                "Install python3-venv for your interpreter, or check that this machine can download files."
            )
        target = made
    env = os.environ.copy()
    env.setdefault("KERNIQ_CREATED_VENV", os.environ.get("KERNIQ_CREATED_VENV", "0"))
    script = str(Path(__file__).resolve())
    os.execve(str(target), [str(target), script, *sys.argv[1:]], env)


def _pip_text(result: subprocess.CompletedProcess[str]) -> str:
    return ((result.stdout or "") + "\n" + (result.stderr or "")).strip()


def pip_install(python: str, args: list[str]) -> None:
    cmd = [python, "-m", "pip", "install", "--disable-pip-version-check", *args]
    result = run(cmd)
    text = _pip_text(result)
    if text:
        print(text, flush=True)
    if result.returncode == 0:
        return
    managed = "externally-managed-environment" in text or "externally managed" in text.lower()
    if managed and os.environ.get("KERNIQ_BREAK_SYSTEM_PACKAGES") == "1":
        say("Retrying with --break-system-packages because KERNIQ_BREAK_SYSTEM_PACKAGES=1.")
        retry = run([python, "-m", "pip", "install", "--disable-pip-version-check", "--break-system-packages", "--ignore-installed", *args])
        retry_text = _pip_text(retry)
        if retry_text:
            print(retry_text)
        if retry.returncode == 0:
            return
        die("pip install failed even with --break-system-packages.")
    if managed:
        die(
            "This Python is externally managed (PEP 668). Kerniq will not use sudo and will not "
            "break the system packages. Unset KERNIQ_SYSTEM_PYTHON and run the installer again "
            "so it can create .venv."
        )
    die("pip install failed. The messages above are from pip. The system was not changed with sudo.")


def ensure_pip(python: str) -> None:
    probe = run([python, "-m", "pip", "--version"])
    if probe.returncode == 0:
        return
    say("pip is missing in this interpreter. Trying ensurepip.")
    boot = run([python, "-m", "ensurepip", "--upgrade"])
    if _pip_text(boot):
        print(_pip_text(boot))
    probe = run([python, "-m", "pip", "--version"])
    if probe.returncode != 0:
        die("This interpreter has no pip, and ensurepip did not add one. Install pip for Python 3.11+ and run the installer again.")


def _interactive() -> bool:
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:
        return False


def choose_option(argv: list[str]) -> tuple[str, bool | None]:
    """Return (A|B|C, server flag). None means neither --server nor --no-server was passed."""
    server_explicit: bool | None = None
    positional: list[str] = []
    for arg in argv:
        if arg == "--server":
            server_explicit = True
            continue
        if arg == "--no-server":
            server_explicit = False
            continue
        if arg in {"-h", "--help"}:
            say(
                "Usage: install.sh [A|B|C] [--server] [--no-server]\n"
                "  A  CLI, MCP, and the four base plugins\n"
                "  B  CLI, MCP, and the plugins named in KERNIQ_PLUGINS\n"
                "  C  CLI and MCP only (default when there is no terminal)\n"
                "Questions, when a terminal is attached: base plugins, then an optional\n"
                "settings database (Enter keeps JSON files), then on Linux only whether\n"
                "to install server mode. Pressing Enter on that question means no.\n"
                "Environment: KERNIQ_INSTALL_OPTION, KERNIQ_PLUGINS, KERNIQ_SYSTEM_PYTHON, KERNIQ_PYTHON.\n"
                "Base plugins:\n" + BASE_HELP
            )
            raise SystemExit(0)
        if arg.startswith("-"):
            die(f"Unknown argument {arg}. Use A, B, C, --server, or --no-server.")
        positional.append(arg)
    if len(positional) > 1:
        die(f"Unexpected arguments: {' '.join(positional[1:])}")
    raw = ""
    if positional:
        raw = positional[0].strip().upper()
    elif os.environ.get("KERNIQ_INSTALL_OPTION"):
        raw = os.environ["KERNIQ_INSTALL_OPTION"].strip().upper()
    elif _interactive():
        say("")
        say("=== Kerniq ===")
        say("Core is the CLI and MCP. Plugins are optional and independent.")
        say("")
        say("  A  recommended: Web UI, Plugin Manager, Skill Manager, Context Compact")
        say("  B  choose which of those four to install")
        say("  C  CLI and MCP only")
        say("")
        try:
            entered = input("Enter option (A/B/C) [A]: ").strip().upper()
        except EOFError:
            entered = ""
        raw = entered or "A"
    else:
        raw = "C"
        say("No terminal and no KERNIQ_INSTALL_OPTION. Installing CLI and MCP only (option C).")
        say("Add the base plugins later with: python -m Kerniq plugins install-defaults")
    if raw not in {"A", "B", "C"}:
        die(f"Unknown option {raw!r}. Use A, B, or C.")
    return raw, server_explicit


def resolve_server(explicit: bool | None) -> bool:
    """Linux terminals are asked, with no suggested answer. Enter means no."""
    if explicit is not None:
        return explicit
    if sys.platform.startswith("linux") and _interactive():
        try:
            entered = input("Install in server mode? [y/N]: ").strip().lower()
        except EOFError:
            return False
        return entered in {"y", "yes", "1"}
    return False


def choose_names(option: str) -> str:
    if option != "B":
        return os.environ.get("KERNIQ_PLUGINS", "")
    preset = os.environ.get("KERNIQ_PLUGINS", "").strip()
    if preset or not _interactive():
        if not preset:
            say("Option B with no KERNIQ_PLUGINS and no terminal. No base plugins will be copied.")
        return preset
    say("")
    say("Choose base plugins. Numbers separated by spaces. Empty means all four.")
    say(BASE_HELP)
    try:
        entered = input("Selection [1 2 3 4]: ").strip()
    except EOFError:
        entered = ""
    return entered or "1 2 3 4"


def write_launcher(python: str) -> Path:
    META.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = META / "kerniq.cmd"
        path.write_text(f'@echo off\r\n"{python}" -m Kerniq %*\r\n', encoding="utf-8")
        return path
    path = META / "kerniq"
    path.write_text(f'#!/bin/sh\nexec "{python}" -m Kerniq "$@"\n', encoding="utf-8")
    path.chmod(0o755)
    return path


def link_user_command(launcher: Path) -> None:
    if os.name == "nt":
        folder = Path.home() / "AppData" / "Local" / "Kerniq" / "bin"
        name = "kerniq.cmd"
    else:
        folder = Path.home() / ".local" / "bin"
        name = "kerniq"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / name
        if dest.is_symlink() or dest.exists():
            dest.unlink()
        if os.name == "nt":
            dest.write_text(launcher.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            dest.symlink_to(launcher)
    except OSError as exc:
        say(f"Could not put kerniq on a user PATH ({exc}).")
        say(f"Use this instead: {launcher}")
        return
    say(f"Command: {dest}")
    path = os.environ.get("PATH", "")
    parts = path.split(os.pathsep) if path else []
    if str(folder) not in parts:
        say(f"That directory is not on PATH in this shell. Add: {folder}")


def record_manifest(python: str, before: list[str], created_venv: bool) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import env_manifest
    except Exception as exc:
        say(f"Could not record installed packages ({exc}). Uninstall will not know what pip added.")
        return
    try:
        after = env_manifest.freeze(python)
        env_manifest.save(META / "install.json", {
            "version": 1,
            "created_venv": created_venv,
            "created_runtime": os.environ.get("KERNIQ_CREATED_RUNTIME") == "1",
            "python": python,
            "preexisting": list(before),
            "installed_by_kerniq": env_manifest.added_packages(list(before), after),
        })
    except Exception as exc:
        say(f"Could not write {META / 'install.json'} ({exc}).")


def install_selected(option: str, names: str) -> int:
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from Kerniq.plugins.distribution import install_local_bases, parse_base_selection
    except Exception as exc:
        die(f"Kerniq is installed, but the plugin installer could not be imported: {exc}")
    try:
        folders = parse_base_selection(option, names)
    except ValueError as exc:
        die(str(exc))
    if not folders:
        say("")
        say("No base plugins selected. CLI and MCP work without them.")
        say("Later: python -m Kerniq plugins install-defaults")
        say("Or one plugin:  KERNIQ_INSTALL_OPTION=B KERNIQ_PLUGINS=web_ui bash scripts/install.sh")
        return 0
    say("")
    say("Installing base plugins from optional/base (no extra privileges):")
    try:
        rows = install_local_bases(folders, project=ROOT, plugins_dir=ROOT / "plugins")
    except Exception as exc:
        say(f"Plugin copy failed: {exc}")
        return 2
    failed = 0
    installed_folders: list[str] = []
    for row in rows:
        folder = str(row.get("folder") or row.get("plugin_id") or "?")
        if row.get("ok"):
            if row.get("skipped"):
                say(f"  {folder}: already installed")
            else:
                say(f"  {folder}: {row.get('message') or 'installed'}")
            installed_folders.append(folder)
        else:
            failed += 1
            say(f"  {folder}: {row.get('error') or 'failed'}")
    try:
        from Kerniq.sandbox.deps import ensure_project_deps
    except Exception as exc:
        say(f"Dependency scanner could not be imported ({exc}). Plugins were still copied.")
        return 2 if failed else 0
    for folder in installed_folders:
        target = ROOT / "plugins" / folder
        if not target.is_dir():
            continue
        try:
            added = ensure_project_deps(target, sys.executable, enabled=True)
        except Exception as exc:
            say(f"  {folder}: dependency install failed ({exc}). The plugin folder is in place.")
            failed += 1
            continue
        if added:
            say(f"  {folder}: installed libraries {', '.join(added)}")
    if failed:
        say("Core is installed. One or more base plugins need attention. The others are independent.")
        return 2
    return 0


def scan_tool_packs() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    packs = ROOT / "src" / "Kerniq" / "tools" / "packs"
    if not packs.is_dir():
        return
    try:
        from Kerniq.sandbox.deps import ensure_project_deps
    except Exception as exc:
        say(f"Tool-pack library scan skipped ({exc}).")
        return
    say("Checking Python libraries used by the built-in tool packs...")
    for child in sorted(packs.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            added = ensure_project_deps(child, sys.executable, enabled=True)
        except Exception as exc:
            say(f"  {child.name}: {exc}")
            continue
        if added:
            say(f"  {child.name}: installed {', '.join(added)}")


def prepare_workspace() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    say("Creating the workspace sandbox...")
    try:
        from Kerniq.sandbox.venv import prepare_workspace_at_install

        prepare_workspace_at_install(ROOT)
    except SystemExit as exc:
        say(f"Workspace sandbox was not created ({exc}). Kerniq itself is installed.")
    except Exception as exc:
        say(f"Workspace sandbox was not created ({type(exc).__name__}: {exc}). Kerniq itself is installed.")


def finish_server(server: bool) -> None:
    if not server:
        return
    say("Server setup writes a database and an optional account. It is not required for the CLI.")
    if not _interactive():
        say(f"No terminal. Run later: {sys.executable} -m Kerniq server init")
        return
    result = subprocess.run([sys.executable, "-m", "Kerniq", "server", "init"], cwd=str(ROOT))
    if result.returncode != 0:
        say(f"Server setup did not finish. Run: {sys.executable} -m Kerniq server init")


def main(argv: list[str]) -> int:
    if sys.version_info < (3, 11):
        die(f"Python 3.11+ is required. This interpreter is {sys.version.split()[0]}.")
    if not (ROOT / "pyproject.toml").is_file() or not (ROOT / "src" / "Kerniq" / "__init__.py").is_file():
        die(f"{ROOT} is not a Kerniq tree (pyproject.toml and src/Kerniq are required).")
    os.chdir(ROOT)
    ensure_project_venv(ROOT)
    option, server_explicit = choose_option(argv)
    names = choose_names(option)
    db_spec = None
    if _interactive():
        try:
            sys.path.insert(0, str(ROOT / "src"))
            from Kerniq.storage.binding import ask_database

            db_spec = ask_database()
        except Exception as exc:
            say(f"Database setup was skipped ({exc}). Settings stay in JSON files.")
    server = resolve_server(server_explicit)
    python = sys.executable
    say(f"Using {python}")
    ensure_pip(python)
    before: list[str] = []
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import env_manifest

        before = env_manifest.freeze(python)
    except Exception as exc:
        say(f"Could not list packages already installed ({exc}). Continuing.")
    say("Installing Kerniq (CLI and MCP) into the project environment.")
    pip_install(python, ["-e", "."])
    prepare_workspace()
    scan_tool_packs()
    created = os.environ.get("KERNIQ_CREATED_VENV") == "1"
    record_manifest(python, before, created)
    launcher = write_launcher(python)
    plugin_code = install_selected(option, names)
    try:
        shown = subprocess.run([python, "-m", "Kerniq", "--version"], cwd=str(ROOT), text=True, capture_output=True)
        version = (shown.stdout or shown.stderr or "").strip()
        if version:
            say(version)
        elif shown.returncode != 0:
            say("Kerniq is installed, but `python -m Kerniq --version` failed.")
            if shown.stderr:
                print(shown.stderr.strip())
    except OSError as exc:
        say(f"Could not run Kerniq after install ({exc}).")
    link_user_command(launcher)
    if db_spec:
        try:
            sys.path.insert(0, str(ROOT / "src"))
            from Kerniq.storage.binding import bind

            result = bind(ROOT / "state", db_spec)
            say(str(result.get("error") or "Settings database is ready."))
        except Exception as exc:
            say(f"Database setup was skipped ({exc}). Settings stay in JSON files.")
    finish_server(server)
    say("Done.")
    say(f"CLI: {launcher} --help")
    say(f"MCP: {launcher} mcp serve")
    if option != "C":
        say(f"UI (only if web_ui was installed): {launcher} plugins ui")
    else:
        say(f"Web UI was not installed. Add it with: {launcher} plugins install-defaults")
    return plugin_code


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print("\nInstall cancelled.", file=sys.stderr)
        raise SystemExit(130)
    except BrokenPipeError:
        raise SystemExit(0)
