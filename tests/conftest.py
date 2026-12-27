"""Shared test setup: import helpers and isolate global registries."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def isolate_global_plugin_state():
    """Keep plugin and runtime globals from leaking between tests.

    The lang_sandbox plugin registers a PATH filter in
    ``Kerniq.sandbox.runtimes`` and loaded plugins register live system
    notes in ``Kerniq.plugins.live``. Both registries are process-wide
    and survive the test that loaded them, which made unrelated tests
    fail depending on collection order (and on what runtimes the host
    has, e.g. dotnet in /usr/bin).
    """
    from Kerniq.plugins import live
    from Kerniq.sandbox import runtimes

    env_backup = dict(runtimes._ENV)
    block_backup = dict(runtimes._BLOCK)
    plugins_backup = dict(live._plugins)
    yield
    runtimes._ENV.clear()
    runtimes._ENV.update(env_backup)
    runtimes._BLOCK.clear()
    runtimes._BLOCK.update(block_backup)
    live._plugins.clear()
    live._plugins.update(plugins_backup)