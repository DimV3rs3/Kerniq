"""External-MCP bridge management: config editing, publish trust, registry removal.

Covers the core-level features added for Kerniq's own MCP server:

* ``TomlServerStore`` add/remove/upsert of ``[[mcp.servers]]`` blocks.
* Plugin and bridged tools being publishable/callable over MCP without a
  human approval (operator-trust rule in ``Kerniq.mcp.publish``).
* ``ToolRegistry.remove_tool``.
"""

from __future__ import annotations

import tomllib

import pytest

from Kerniq.tools.registry import ToolRegistry


# --------------------------------------------------------------------------- #
# TomlServerStore                                                              #
# --------------------------------------------------------------------------- #

BASE_CONFIG = """\
[application]
workspace_root = "./workspace"

[mcp]
enabled = true
published_tools = []

[storage]
type = "json"
state_dir = "./state"
"""


def _store(tmp_path):
    from Kerniq.mcp.servers import TomlServerStore

    path = tmp_path / "default.toml"
    return TomlServerStore(path), path


def test_store_add_list_remove_roundtrip(tmp_path):
    store, path = _store(tmp_path)
    path.write_text(BASE_CONFIG, encoding="utf-8")

    assert store.list_entries() == []
    store.add_entry({"name": "tiny", "command": "python", "args": [r"E:\srv\tiny.py"]})
    store.add_entry({"name": "remote", "url": "http://127.0.0.1:9/mcp"})

    with open(path, "rb") as f:
        data = tomllib.load(f)  # the file must stay valid TOML
    entries = {e["name"]: e for e in data["mcp"]["servers"]}
    assert set(entries) == {"tiny", "remote"}
    assert entries["tiny"]["args"] == [r"E:\srv\tiny.py"]

    names = [e["name"] for e in store.list_entries()]
    assert names == ["tiny", "remote"]

    assert store.remove_entry("tiny") is True
    with open(path, "rb") as f:
        data = tomllib.load(f)
    assert [e["name"] for e in data["mcp"]["servers"]] == ["remote"]

    assert store.remove_entry("nope") is False


def test_store_upsert_replaces_by_name(tmp_path):
    store, path = _store(tmp_path)
    path.write_text(BASE_CONFIG, encoding="utf-8")

    store.add_entry({"name": "srv", "command": "npx", "args": ["a"], "env": {"K": "1"}})
    store.add_entry({"name": "other", "url": "http://x/mcp"})
    store.add_entry({"name": "srv", "command": "node", "args": ["b.js"], "env": {}})

    with open(path, "rb") as f:
        data = tomllib.load(f)
    entries = {e["name"]: e for e in data["mcp"]["servers"]}
    assert list(entries) == ["other", "srv"]  # srv moved to the tail, one copy only
    assert entries["srv"]["command"] == "node"


def test_store_requires_command_or_url(tmp_path):
    store, path = _store(tmp_path)
    path.write_text(BASE_CONFIG, encoding="utf-8")
    with pytest.raises(ValueError):
        store.add_entry({"name": "empty"})


# --------------------------------------------------------------------------- #
# Publish trust model                                                           #
# --------------------------------------------------------------------------- #

class _Tool:
    def __init__(self, name, risk="medium", plugin_id="", tool_id=None, trusted=False, agent_visible=True):
        self.name = name
        self._risk = risk
        self.plugin_id = plugin_id
        self.tool_id = tool_id or f"id_{name}"
        if trusted:
            self._operator_trusted = True
        self._visible = agent_visible

    @property
    def risk_level(self):
        return self._risk

    @property
    def description(self):
        return ""

    @property
    def input_schema(self):
        return {"type": "object", "properties": {}}

    @property
    def agent_visible(self):
        return self._visible


class _Policy:
    """Minimal policy stub mirroring SecurityPolicy's interface."""

    def resolve_risk(self, tool_id, risk_level=None, tool=None):
        from Kerniq.security.policy import RiskLevel

        raw = str(getattr(tool, "risk_level", None) if tool is not None else risk_level or "medium")
        return RiskLevel(raw)

    def evaluate_tool_call(self, tool_id, arguments, risk_level="medium", tool=None):
        from Kerniq.security.policy import RiskLevel, PolicyDecision

        if tool_id in ("run_command", "terminal"):
            return PolicyDecision.DENY  # stand-in for terminal policy
        rank = {RiskLevel.READ_ONLY: 0, RiskLevel.LOW: 1, RiskLevel.MEDIUM: 2,
                RiskLevel.HIGH: 3, RiskLevel.CRITICAL: 4}
        risk = self.resolve_risk(tool_id, risk_level, tool)
        return PolicyDecision.ALLOW if rank[risk] <= rank[RiskLevel.LOW] else PolicyDecision.REQUIRE_APPROVAL


def test_publish_includes_plugin_tools_without_approval():
    from Kerniq.mcp.publish import resolve_published_names

    registry = ToolRegistry()
    for t in (
        _Tool("fs_read", risk="low"),
        _Tool("mail_status", plugin_id="plugin_mail"),          # medium + plugin -> publishable
        _Tool("skill_list", plugin_id="plugin_skill_manager"),
        _Tool("bridge_tool", tool_id="mcp_ext_ctx7_echo"),      # bridged external tool
        _Tool("dangerous", risk="critical"),                      # critical never auto-published
        _Tool("hidden_cmd", plugin_id="x", agent_visible=False),  # command, not a tool
    ):
        registry.register_tool(t)

    names = resolve_published_names(registry, _Policy(), [])
    assert "fs_read" in names
    assert "mail_status" in names and "skill_list" in names
    assert "bridge_tool" in names
    assert "dangerous" not in names
    assert "hidden_cmd" not in names


def test_call_decision_trust_rule():
    from Kerniq.mcp.publish import call_decision

    policy = _Policy()

    plain = _Tool("plain_medium")                      # medium, no trust source
    plugin = _Tool("plug_medium", plugin_id="p")       # trusted via plugin
    bridged = _Tool("b_med", tool_id="mcp_ext_x_t")    # trusted via bridge id
    meta = _Tool("meta_tool", risk="low", trusted=True)

    from Kerniq.security.policy import PolicyDecision

    assert call_decision(policy, plain, {}) == PolicyDecision.REQUIRE_APPROVAL
    assert call_decision(policy, plugin, {}) == PolicyDecision.ALLOW
    assert call_decision(policy, bridged, {}) == PolicyDecision.ALLOW
    assert call_decision(policy, meta, {}) == PolicyDecision.ALLOW


# --------------------------------------------------------------------------- #
# Registry remove_tool                                                          #
# --------------------------------------------------------------------------- #

def test_registry_remove_tool():
    registry = ToolRegistry()
    tool = _Tool("gone", plugin_id="p")
    registry.register_tool(tool)
    assert registry.get_tool("gone") is tool
    removed = registry.remove_tool("gone")
    assert removed is tool
    assert registry.get_tool("gone") is None
    assert registry.remove_tool("gone") is None