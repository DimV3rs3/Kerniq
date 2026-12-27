"""Make the plugin-local ``cie`` package importable from tests.

Computer Interaction Engine is Windows-native: several test modules import
code that pulls in ``ctypes.windll``. Off Windows those modules cannot even
be collected, so they are ignored there; the platform-independent tests
(IPC, model layer, policy, ...) run everywhere.
"""

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

WINDOWS_ONLY_MODULES = [
    "test_adapters.py",
    "test_agent.py",
    "test_native_backend.py",
    "test_native_runtime.py",
    "test_orchestrator.py",
    "test_resources.py",
    "test_rollback.py",
    "test_scenarios_e2e.py",
    "test_stability.py",
    "test_ui_events.py",
    "test_uia_unit.py",
    "test_verification.py",
    "test_video.py",
    "test_webui_panel.py",
    "test_windows_integration.py",
]

if sys.platform != "win32":
    collect_ignore_glob = list(WINDOWS_ONLY_MODULES)