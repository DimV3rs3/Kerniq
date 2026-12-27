"""Load this plugin's tools without relying on package-relative imports.

Kerniq loads this file by path, so `from .multi_search` is not a package import.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _load(stem: str):
    path = Path(__file__).resolve().parent / f"{stem}.py"
    name = f"kerniq_enhanced_search_{stem}"
    module = sys.modules.get(name)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(stem)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def create_tools(plugin):
    multi = _load("multi_search").MultiSearchTool(plugin)
    deep = _load("deep_fetch").DeepFetchTool(plugin)
    avito = _load("avito_specific").AvitoSpecificTool(plugin)
    ixbt = _load("ixbt_specific").IxbtSpecificTool(plugin)
    drom = _load("drom_specific").DromSearchTool(plugin)
    return [multi, deep, avito, ixbt, drom]
