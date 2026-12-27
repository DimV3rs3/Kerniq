"""Normalize every plugin manifest to the single canonical format.

Canonical layout (flat TOML, fixed field order, identical for all plugins):

    plugin_id / name / version / api_version / manifest_version /
    entry_point / description / author / license / kerniq_version /
    capabilities / permissions / dependencies + a [tools] table.

Values are preserved; missing fields get the shared defaults. Idempotent:
running it twice changes nothing.

Usage: ``python -m Kerniq.devtools.normalize_manifests``
"""

from __future__ import annotations

import tomllib
from pathlib import Path

HEADER = "# Kerniq plugin manifest - unified format (Kerniq 0.1.12+).\n# All Kerniq plugins are developed by DimVerse with Kerniq.\n"

DEFAULTS = {
    "plugin_id": None,
    "name": None,
    "version": "1.0.0",
    "api_version": "1.0",
    "manifest_version": "1.0",
    "entry_point": "main.PluginImpl",
    "description": "",
    "author": "DimVerse with Kerniq",
    "license": "MIT",
    "kerniq_version": ">=0.1.0",
    "capabilities": [],
    "permissions": [],
    "dependencies": [],
}

# Field order is the contract: every manifest lists them in this sequence.
ORDER = [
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


def _repo_root() -> Path:
    try:
        from Kerniq.devtools.paths import find_project_root

        root = find_project_root()
        if root and (Path(root) / "plugins").is_dir():
            return Path(root)
    except Exception:
        pass
    # Package-relative: <root>/src/Kerniq/devtools/normalize_manifests.py
    return Path(__file__).resolve().parents[3]


def flatten(raw: dict) -> dict:
    """Merge nested [plugin]/[capabilities]/[tools] tables into one dict."""
    data: dict = {}
    plugin = raw.get("plugin")
    if isinstance(plugin, dict):
        data.update(plugin)
    for key, value in raw.items():
        if key == "plugin":
            continue
        if key == "capabilities" and isinstance(value, dict):
            caps = [name for name, on in value.items() if on]
            existing = data.get("capabilities") or []
            merged = list(existing)
            for cap in caps:
                if cap not in merged:
                    merged.append(cap)
            data["capabilities"] = merged
            continue
        if key not in data:
            data[key] = value
    caps = data.get("capabilities")
    if isinstance(caps, str):
        data["capabilities"] = [caps]
    elif caps is None:
        data["capabilities"] = []
    tools = raw.get("tools")
    expose = None
    if isinstance(tools, dict) and "expose_to_agent" in tools:
        expose = bool(tools["expose_to_agent"])
    elif "expose_to_agent" in data:
        expose = bool(data.pop("expose_to_agent"))
    data["_expose_to_agent"] = expose
    return data


def toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def toml_list(values: list) -> str:
    if not values:
        return "[]"
    return "[" + ", ".join(toml_str(str(item)) for item in values) + "]"


def render(plugin_id: str, data: dict) -> str:
    lines = [HEADER, ""]
    for key in ORDER:
        value = data.get(key, DEFAULTS.get(key))
        if key in ("capabilities", "permissions", "dependencies"):
            value = value if isinstance(value, list) else ([] if value is None else [value])
            lines.append(f"{key} = {toml_list(value)}")
        elif value is None:
            continue
        else:
            lines.append(f"{key} = {toml_str(str(value))}")
    # Every manifest carries the same [tools] block so all files look identical.
    expose = bool(data.get("_expose_to_agent"))
    lines += ["", "[tools]", f"expose_to_agent = {'true' if expose else 'false'}"]
    return "\n".join(lines) + "\n"


def main() -> int:
    root = _repo_root()
    manifests: list[Path] = []
    for base in (root / "plugins", root / "optional" / "base", root / "optional" / "extra"):
        if base.is_dir():
            manifests.extend(sorted(base.glob("*/manifest.toml")))
    changed = 0
    for manifest in manifests:
        raw = tomllib.loads(manifest.read_text(encoding="utf-8"))
        data = flatten(raw)
        if not data.get("plugin_id"):
            print(f"SKIP {manifest.parent.name}: no plugin_id")
            continue
        text = render(data["plugin_id"], data)
        current = manifest.read_text(encoding="utf-8")
        if current != text:
            manifest.write_text(text, encoding="utf-8")
            changed += 1
            print(f"normalized: {manifest.parent.name}")
    print(f"{changed} manifest(s) rewritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())