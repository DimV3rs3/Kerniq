"""Multi-agent plugin package for Kerniq."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure the plugin directory is in sys.path for absolute imports
_plugin_dir = Path(__file__).resolve().parent
if str(_plugin_dir) not in sys.path:
    sys.path.insert(0, str(_plugin_dir))

__version__ = "1.0.12"
