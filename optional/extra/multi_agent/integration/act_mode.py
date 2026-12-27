"""Act keeps the same session. This only reads a plan; it does not start workers."""

from __future__ import annotations

import importlib.util
import os
import sys
from typing import Any

def _import_submodule(name: str):
    plug_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(plug_dir)
    parts = name.split(".")
    path = os.path.join(parent_dir, *parts) + ".py"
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

_plan_mode = _import_submodule("integration.plan_mode")
briefs_from_plan = _plan_mode.briefs_from_plan


def delegated_briefs(context: Any, *, goal: str = "") -> list[dict[str, Any]]:
    meta = getattr(context, "metadata", None)
    if isinstance(context, dict):
        meta = context.get("metadata") if isinstance(context.get("metadata"), dict) else context
    plan = []
    if isinstance(meta, dict):
        plan = meta.get("plan") or []
    return briefs_from_plan(plan if isinstance(plan, list) else [], goal=goal)
