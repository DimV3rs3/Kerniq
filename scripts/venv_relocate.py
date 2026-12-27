"""Re-point a copied virtualenv at a new interpreter and project root.

A virtualenv is not portable. ``pyvenv.cfg`` remembers the base interpreter
(``home``/``executable``), and editable installs remember the project directory
(``*.pth`` and ``__editable__*`` files under ``site-packages``). After copying a
``.venv`` to another machine — or to another path on the same machine — those
absolute paths dangle and the venv stops working.

    python scripts/venv_relocate.py <venv-dir> <base-python-dir> <old-root> <new-root>

Example — Kerniq installed on a Windows host and copied into a VM image:

    python scripts/venv_relocate.py .venv C:\\Kerniq\\.kerniq\\runtime\\python E:\\Kerniq C:\\Kerniq

``<base-python-dir>`` is the directory that contains ``python.exe`` (Windows) or
``python`` (Unix) of the base interpreter the venv should use. ``<old-root>`` and
``<new-root>`` are the project directory before and after the move; every path
under the venv that started with ``<old-root>`` is rewritten to ``<new-root>``.

Both separators (``\\`` and ``/``) are handled, so a venv built on Windows can be
relocated on Windows and vice versa. Exit code 0 means the venv was rewritten.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Iterable


def _iter_text_files(root: Path) -> Iterable[Path]:
    """Text files that may carry absolute paths inside a virtualenv."""
    yield from root.glob("pyvenv.cfg")
    yield from root.glob("activate")
    yield from root.glob("activate.fish")
    yield from root.glob("activate.bat") if (root / "activate.bat").exists() else []
    for sub in ("Scripts", "bin", "sbin"):
        folder = root / sub
        if folder.is_dir():
            yield from folder.glob("activate*")
            yield from folder.glob("python.cfg")
    site_root = root / "Lib" / "site-packages"
    if not site_root.is_dir():
        site_root = root / "lib"
        matches = list(site_root.glob("python*/site-packages")) if site_root.is_dir() else []
        site_root = matches[0] if matches else None
    if site_root is None or not site_root.is_dir():
        return
    yield from site_root.glob("*.pth")
    yield from site_root.glob("__editable__*")
    yield from site_root.glob("*.dist-info") if False else []


def _rewrite(text: str, old: str, new: str) -> str:
    """Replace ``old`` with ``new`` keeping the separator style of each match."""
    out = text
    for sep in ("\\", "/"):
        old_sep = old.rstrip("\\/") + sep
        if old_sep in out:
            out = out.replace(old_sep, new.rstrip("\\/") + sep)
    return out


def relocate(venv: Path, base: Path, old_root: str, new_root: str) -> list[str]:
    """Rewrite the venv; returns the list of files that changed."""
    changed: list[str] = []
    venv = venv.resolve()
    base = base.resolve()

    cfg = venv / "pyvenv.cfg"
    if cfg.is_file():
        text = cfg.read_text(encoding="utf-8")
        exe = base / ("python.exe" if (base / "python.exe").exists() else "python")
        text = re.sub(r"(?m)^home\s*=.*$", f"home = {base.as_posix()}", text)
        text = re.sub(r"(?m)^executable\s*=.*$", f"executable = {exe.as_posix()}", text)
        cfg.write_text(text, encoding="utf-8")
        changed.append(str(cfg))

    for path in _iter_text_files(venv):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new_text = _rewrite(text, old_root, new_root)
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed.append(str(path))
    return changed


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print(__doc__)
        return 1
    venv, base, old_root, new_root = (Path(argv[0]), Path(argv[1]), argv[2], argv[3])
    if not venv.exists():
        print(f"venv not found: {venv}")
        return 1
    if not base.exists():
        print(f"base python dir not found: {base}")
        return 1
    changed = relocate(venv, base, old_root, new_root)
    print(f"relocated {venv} -> {new_root}")
    for item in changed:
        print(f"  {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
