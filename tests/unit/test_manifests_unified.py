"""Every plugin manifest shares one canonical format.

The unified layout is defined by ``scripts/normalize_manifests.py``: flat
TOML, fixed field order, ``author = "DimVerse with Kerniq"``, MIT license,
and a ``[tools]`` block with an explicit ``expose_to_agent``. This test is
the guard: a manifest that drifts from the format fails here.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

CANONICAL_ORDER = [
    "plugin_id",
    "name",
    "version",
    "api_version",
    "manifest_version",
    "entry_point",
    "description",
    "author",
    "license",
    "kerniq_version",
    "capabilities",
    "permissions",
    "dependencies",
]

ROOT = Path(__file__).resolve().parents[2]


def _manifest_files():
    found = []
    for base in (ROOT / "plugins", ROOT / "optional" / "base", ROOT / "optional" / "extra"):
        if base.is_dir():
            found.extend(sorted(base.glob("*/manifest.toml")))
    return found


def test_every_plugin_folder_has_a_manifest():
    assert _manifest_files()


def test_all_manifests_have_identical_structure():
    for path in _manifest_files():
        raw = path.read_text(encoding="utf-8")
        assert raw.startswith("# Kerniq plugin manifest"), path
        data = tomllib.loads(raw)
        # Flat format: no nested [plugin] table.
        assert "plugin" not in data, path
        keys = [key for key in data if key != "tools"]
        assert keys == CANONICAL_ORDER, f"{path.name}: {keys}"
        assert data["author"] == "DimVerse with Kerniq", path
        assert data["license"] == "MIT", path
        assert isinstance(data["capabilities"], list), path
        assert isinstance(data["permissions"], list), path
        assert isinstance(data["dependencies"], list), path
        tools = data.get("tools")
        assert isinstance(tools, dict) and "expose_to_agent" in tools, path


def test_normalize_script_is_idempotent():
    """Running the normalizer again must not rewrite any manifest."""
    import subprocess
    import sys

    repo = ROOT
    before = {path: path.read_bytes() for path in _manifest_files()}
    proc = subprocess.run(
        [sys.executable, "-m", "Kerniq.devtools.normalize_manifests"],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env={"PYTHONPATH": str(repo / "src"), "PATH": __import__("os").environ.get("PATH", "")},
    )
    assert proc.returncode == 0, proc.stderr
    assert "0 manifest(s) rewritten" in proc.stdout
    after = {path: path.read_bytes() for path in _manifest_files()}
    assert before == after