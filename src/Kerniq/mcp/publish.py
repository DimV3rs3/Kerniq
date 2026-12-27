"""Decide which tools an MCP server advertises.

An empty allowlist is not a snapshot of today's tools. It means: publish every
currently registered tool the policy would run without a human. New packs show
up on the next process start. An explicit list is still honored.
Critical tools are never auto-published; MCP has no approval dialog.
update_plan is never published: it is the Kerniq TODO, not a standalone tool.
Plugin manager commands are not agent tools and are not published.

Trust model for plugins and bridged external servers: an operator installed
the plugin or listed the server in ``[[mcp.servers]]``, so its tools count as
opted-in even when their declared risk sits above the auto-approve ceiling.
They stay publishable/callable over MCP unless the security policy hard-denies
them (CRITICAL risk, terminal DENY, or agent_visible=False).
"""

from __future__ import annotations

from typing import Any, Sequence

from ..security.policy import PolicyDecision, RiskLevel


_NEVER_PUBLISH = frozenset({"update_plan"})

# Tools whose name starts with this are plugin *commands* (manager UI), not tools.
_COMMAND_PREFIX = "plugin_"


def tool_is_trusted_source(tool: Any) -> bool:
    """True for tools that came from an installed plugin or a configured bridge."""
    if str(getattr(tool, "plugin_id", "") or ""):
        return True
    # Bridge tools carry category "mcp:<server>"; their tool_id starts with mcp_ext_.
    if str(getattr(tool, "tool_id", "") or "").startswith("mcp_ext_"):
        return True
    return bool(getattr(tool, "_operator_trusted", False))


def _is_critical(policy: Any, tool: Any) -> bool:
    try:
        risk = policy.resolve_risk(
            getattr(tool, "tool_id", "") or tool.name,
            getattr(tool, "risk_level", None),
            tool=tool,
        )
    except Exception:
        return False
    return risk == RiskLevel.CRITICAL


def call_decision(policy: Any, tool: Any, arguments: dict) -> PolicyDecision:
    """Policy verdict for an MCP call, honoring the operator-trust rule.

    A trusted-source tool that only *requires approval* (not DENY/critical) is
    treated as allowed over MCP; everything else passes through unchanged.
    """
    decision = policy.evaluate_tool_call(
        getattr(tool, "name", None) or tool.tool_id, arguments,
        getattr(tool, "risk_level", None), tool=tool,
    )
    if decision == PolicyDecision.ALLOW:
        return decision
    if (
        decision == PolicyDecision.REQUIRE_APPROVAL
        and bool(getattr(tool, "agent_visible", True)) is not False
        and tool_is_trusted_source(tool)
        and not _is_critical(policy, tool)
    ):
        return PolicyDecision.ALLOW
    return decision


def resolve_published_names(
    registry: Any,
    policy: Any,
    configured: Sequence[str] | None,
) -> list[str]:
    explicit = [str(name).strip() for name in (configured or []) if str(name).strip()]
    if explicit and explicit != ["*"]:
        # update_plan stays tied to the Kerniq TODO UI. MCP clients must not receive it.
        return [
            name
            for name in explicit
            if name not in _NEVER_PUBLISH and not name.startswith(_COMMAND_PREFIX)
        ]
    publish_all = explicit == ["*"]
    names: list[str] = []
    for tool in registry.list_tools():
        if getattr(tool, "agent_visible", True) is False:
            continue
        if tool.name in _NEVER_PUBLISH or str(tool.name).startswith(_COMMAND_PREFIX):
            continue
        risk = policy.resolve_risk(tool.name, getattr(tool, "risk_level", None), tool=tool)
        if risk == RiskLevel.CRITICAL:
            continue
        if not publish_all:
            decision = call_decision(policy, tool, {})
            if decision != PolicyDecision.ALLOW:
                continue
        names.append(tool.name)
    return names