"""Link helpers for tests.

On Windows a plain user has no SeCreateSymbolicLink privilege, so
``Path.symlink_to`` fails with WinError 1314. Directory junctions
(``mklink /J``) need no privilege and are used as the fallback; file
symlinks cannot be emulated, so tests that need them are skipped.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import pytest


def can_symlink() -> bool:
    try:
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "src"
            src.mkdir()
            (Path(folder) / "lnk").symlink_to(src, target_is_directory=True)
        return True
    except OSError:
        return False


def make_junction(link: Path, target: Path) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        creationflags=flags,
    )
    if proc.returncode != 0:
        raise OSError(f"mklink /J failed with code {proc.returncode}")


def make_link(link: Path, target: Path, *, directory: bool = True) -> None:
    """Create a symlink, falling back to a Windows junction for directories."""
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError:
        if os.name == "nt" and directory:
            make_junction(link, target)
        else:
            raise


def is_link(path: Path) -> bool:
    """True for symlinks and Windows junctions (reparse points)."""
    if path.is_symlink():
        return True
    try:
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400)
    except OSError:
        return False


requires_symlinks = pytest.mark.skipif(
    not can_symlink(),
    reason="symbolic links need a privilege this account does not have (WinError 1314)",
)