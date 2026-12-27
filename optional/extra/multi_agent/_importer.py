"""Helper for loading submodules without relative imports.

Kerniq loads main.py via importlib.util.spec_from_file_location,
which means relative imports (from .xxx import ...) fail.
All submodules should use this module instead.
"""

from __future__ import annotations

import importlib.util
import os
import sys

_PLUG_DIR = os.path.dirname(os.path.abspath(__file__))


def import_submodule(name: str):
    """Load a submodule by dotted name relative to this package.

    Examples:
        import_submodule("core.orchestrator")
        import_submodule("providers.local")
        import_submodule("resources.capacity_planner")
    """
    # Convert dotted name to file path
    parts = name.split(".")
    path = os.path.join(_PLUG_DIR, *parts) + ".py"
    if not os.path.exists(path):
        raise ImportError(f"Submodule {name} not found at {path}")
    module_name = f"kerniq_plugin_multi_agent.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module
