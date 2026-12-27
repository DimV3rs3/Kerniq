"""Configuration loader using stdlib tomllib.

Platform defaults live in ``state/platform.toml``. There is no ``config/``
directory. A missing file is created from the built-in defaults. An older
``config/default.toml`` is copied once, then left unused.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Optional

from .schema import PlatformConfig

PLATFORM_FILE = "platform.toml"


def platform_config_path(root: Optional[Path] = None) -> Path:
    if root is None:
        from Kerniq.devtools.paths import find_project_root

        root = find_project_root()
    if root is None:
        return Path("state") / PLATFORM_FILE
    return Path(root) / "state" / PLATFORM_FILE


def ensure_platform_file(path: Path) -> Path:
    """Create ``state/platform.toml`` when it is missing. Never overwrites it."""
    path = Path(path)
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    root = path.parent.parent
    legacy = root / "config" / "default.toml"
    if legacy.is_file():
        path.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
        return path
    path.write_text(DEFAULT_PLATFORM_TOML, encoding="utf-8")
    return path


class SettingsProvider:
    def __init__(self, config_path: Optional[Path] = None):
        if config_path is None:
            config_path = platform_config_path()
        self.config_path = ensure_platform_file(Path(config_path))
        self._config: Optional[PlatformConfig] = None

    def load(self) -> PlatformConfig:
        if self._config is not None:
            return self._config
        data: dict = {}
        if self.config_path.exists():
            try:
                with open(self.config_path, "rb") as f:
                    data = tomllib.load(f)
            except Exception as e:
                raise RuntimeError(f"Error loading config {self.config_path}: {e}") from e
        env_provider = os.environ.get("AGENT_PLATFORM_DEFAULT_PROVIDER")
        if env_provider:
            data.setdefault("models", {})
            data["models"]["default_provider"] = env_provider
        self._config = PlatformConfig(**data)
        _anchor_install_paths(self._config)
        return self._config

    @property
    def config(self) -> PlatformConfig:
        return self.load()

    def reload(self) -> PlatformConfig:
        self._config = None
        return self.load()


def _anchor_install_paths(config: PlatformConfig) -> None:
    """Make install-relative paths absolute before anyone joins them to cwd."""
    from Kerniq.devtools.paths import anchored_dir

    config.storage.state_dir = anchored_dir(config.storage.state_dir)
    config.storage.sessions_dir = anchored_dir(config.storage.sessions_dir)
    config.application.workspace_root = anchored_dir(config.application.workspace_root)
    config.logging.log_file = anchored_dir(config.logging.log_file)


DEFAULT_PLATFORM_TOML = """\
[application]
name = "AI Agent Platform"
version = "0.2.1"
workspace_root = "./workspace"
auto_install_deps = true

[logging]
level = "INFO"
log_file = "./logs/platform.jsonl"
enable_tracing = true

[runtime]
max_iterations = 15
max_tool_calls = 20
timeout_seconds = 600
retry_limit = 3

[models]
default_provider = "lm_studio"
default_model = ""
temperature = 0.7
max_tokens = 4096

[models.providers.lm_studio]
base_url = "http://localhost:1234"

[models.providers.mock]
enabled = true

[security]
require_approval_for_high_risk = true
allowed_terminal_commands = []
disallowed_terminal_commands = ["rm -rf /", "format C:", "mkfs", ":(){:|:&};:"]
allow_terminal_network = false
strict_attachments = false
auto_approve_up_to = "low"

[tools]
web_search_enabled = true
fetch_url_enabled = true
terminal_enabled = true
fs_enabled = true

[mcp]
enabled = true
published_tools = []

[storage]
type = "json"
sessions_dir = "./sessions"
state_dir = "./state"

[ui]
enabled = true
host = "127.0.0.1"
port = 8765

[server]
enabled = false
host = "127.0.0.1"
port = 8765
database_url = ""
"""
