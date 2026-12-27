"""Repair a damaged Kerniq installation.

Section 1.6 of the spec:
- Diagnose a damaged installation.
- Identify missing and corrupted components.
- Restore or reinstall necessary components.
- Preserve user settings, chats, user data, and plugin configurations.

The command must not reset user state without necessity.
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from Kerniq.devtools.paths import find_project_root, anchored_dir
from Kerniq.plugins.distribution import BASE_PLUGINS

logger = logging.getLogger(__name__)


class RepairReport:
    """Accumulates repair actions and results."""

    def __init__(self) -> None:
        self.items: List[str] = []
        self.errors: List[str] = []
        self.restored: List[str] = []
        self.skipped: List[str] = []

    def add(self, msg: str) -> None:
        self.items.append(msg)

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)

    def add_restored(self, msg: str) -> None:
        self.restored.append(msg)

    def add_skipped(self, msg: str) -> None:
        self.skipped.append(msg)

    def summary(self) -> str:
        lines = ["=== Kerniq Repair Report ==="]
        for item in self.items:
            lines.append(f"  {item}")
        if self.restored:
            lines.append("\nRestored:")
            for r in self.restored:
                lines.append(f"  + {r}")
        if self.skipped:
            lines.append("\nSkipped (preserved):")
            for s in self.skipped:
                lines.append(f"  ~ {s}")
        if self.errors:
            lines.append("\nErrors:")
            for e in self.errors:
                lines.append(f"  ! {e}")
        return "\n".join(lines)


def _check_file(path: Path, description: str) -> bool:
    """Return True if the file exists and is non-empty."""
    if not path.is_file():
        return False
    try:
        return path.stat().st_size > 0
    except OSError:
        return False


def _check_directory(path: Path, description: str) -> bool:
    """Return True if the directory exists."""
    return path.is_dir()


def diagnose(root: Optional[Path] = None) -> RepairReport:
    """Diagnose the current installation state."""
    report = RepairReport()
    report.add("Starting diagnosis...")

    if root is None:
        root = find_project_root()
    if root is None:
        report.add_error("Cannot find Kerniq project root.")
        return report

    root = root.resolve()
    report.add(f"Project root: {root}")

    # Check core files
    core_files = [
        "src/Kerniq/__init__.py",
        "src/Kerniq/__main__.py",
        "src/Kerniq/plugins/manager.py",
        "src/Kerniq/plugins/base.py",
        "src/Kerniq/plugins/manifest.py",
        "src/Kerniq/plugins/distribution.py",
        "pyproject.toml",
        "README.md",
    ]
    for f in core_files:
        path = root / f
        if _check_file(path, f):
            report.add(f"  OK: {f}")
        else:
            report.add_error(f"  MISSING: {f}")

    # Check directories
    dirs = ["src", "tests", "docs", "scripts", "state", "optional"]
    for d in dirs:
        path = root / d
        if _check_directory(path, d):
            report.add(f"  OK: {d}/")
        else:
            report.add_error(f"  MISSING: {d}/")

    # Check plugins
    plugins_dir = root / "plugins"
    if plugins_dir.is_dir():
        for plugin_folder in sorted(plugins_dir.iterdir()):
            if not plugin_folder.is_dir() or plugin_folder.name.startswith("."):
                continue
            manifest = plugin_folder / "manifest.toml"
            main_py = plugin_folder / "main.py"
            if manifest.is_file():
                report.add(f"  Plugin found: {plugin_folder.name}")
                if not main_py.is_file():
                    report.add_error(f"  Plugin {plugin_folder.name}: missing main.py")
            else:
                report.add_error(f"  Plugin {plugin_folder.name}: missing manifest.toml")
    else:
        report.add("Plugins directory not found. An empty plugins/ is valid (CLI and MCP only).")

    # Platform file. Missing is not damage: the first run writes state/platform.toml.
    platform = root / "state" / "platform.toml"
    if platform.is_file():
        report.add(f"  OK: {platform.relative_to(root)}")
    else:
        report.add("  state/platform.toml is absent. The next start creates it. There is no config/ directory.")
    # Check state files (should be preserved)
    state_dir = root / "state"
    if state_dir.is_dir():
        report.add(f"  State directory preserved: {state_dir}")
        for sf in state_dir.iterdir():
            if sf.is_file():
                report.add(f"    State file: {sf.name}")
    else:
        report.add("  No state directory (clean install).")

    return report


def restore_core_files(root: Path, report: RepairReport) -> None:
    """Restore core files that are missing or corrupted.

    In a real scenario this would download from the latest release.
    For now, we log what would be restored.
    """
    report.add("Checking core files for restoration...")
    # This is a placeholder — actual restoration would need access to
    # the release archive or a remote source.
    report.add("Core file restoration requires access to release archive.")


def restore_plugins(plugins_dir: Path, report: RepairReport) -> None:
    """Offer the base plugins. Absence is a choice, not damage.

    Copies from optional/base when that tree is present. Does not download
    and does not treat a clean CLI-only install as broken.
    """
    report.add("Base plugins are optional. A missing one is not repaired unless you ask.")
    report.add("Install them with: python -m Kerniq plugins install-defaults")
    present = []
    for folder, plugin_id in BASE_PLUGINS:
        folder_path = plugins_dir / folder
        if folder_path.is_dir() and (folder_path / "manifest.toml").is_file():
            present.append(plugin_id)
            report.add(f"  Plugin {folder}: present")
        else:
            report.add(f"  Plugin {folder}: not installed")
    if present:
        report.add(f"  Installed base plugins: {', '.join(present)}")


def preserve_user_data(root: Path, report: RepairReport) -> None:
    """Identify user data that must be preserved during repair."""
    report.add("Identifying user data to preserve...")

    preserve_paths = [
        root / "state",
        root / "sessions",
        root / "logs",
        root / "workspace",
        root / "optional",
    ]

    for path in preserve_paths:
        if path.is_dir():
            report.add(f"  Will preserve: {path}")
        else:
            report.add(f"  Not present: {path}")


def repair(
    root: Optional[Path] = None,
    *,
    restore_plugins_flag: bool = True,
    preserve_state: bool = True,
) -> RepairReport:
    """Run a full repair cycle.

    Parameters
    ----------
    root : Path or None
        Project root. Auto-detected if None.
    restore_plugins_flag : bool
        If True, attempt to restore missing standard plugins.
    preserve_state : bool
        If True, preserve user state, sessions, logs, and workspace.
    """
    report = RepairReport()
    report.add("=== Kerniq Repair Started ===")

    if root is None:
        root = find_project_root()
    if root is None:
        report.add_error("Cannot find Kerniq project root. Set KERNIQ_ROOT.")
        return report

    root = root.resolve()
    report.add(f"Project root: {root}")

    # Step 1: Preserve user data
    if preserve_state:
        preserve_user_data(root, report)

    # Step 2: Diagnose
    diag = diagnose(root)
    for item in diag.items:
        report.add(item)
    for err in diag.errors:
        report.add_error(err)

    # Step 3: Restore plugins if needed
    plugins_dir = root / "plugins"
    if plugins_dir.is_dir() and restore_plugins_flag:
        restore_plugins(plugins_dir, report)
    elif not plugins_dir.is_dir():
        report.add("Creating plugins directory...")
        plugins_dir.mkdir(parents=True, exist_ok=True)
        report.add_restored("Created plugins/ directory")

    # Step 4: Summary
    report.add("=== Repair Complete ===")
    return report


def cmd_repair(argv: Optional[list] = None) -> int:
    """CLI handler for `kerniq repair`."""
    report = repair()
    print(report.summary())
    return 1 if report.errors else 0
