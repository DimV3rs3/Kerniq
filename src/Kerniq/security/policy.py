"""Security policy engine for tool execution and workspace access."""

from __future__ import annotations

from enum import Enum
from typing import Optional, List, Dict, Any
from pathlib import Path

from ..interfaces.errors import SecurityError, ErrorCode
from .command_guard import assess_command, blacklist_hit


def _alias_hit(path: Path, root: Path) -> bool:
    if path == root:
        return True
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _under_any(path: str, roots: list[str]) -> bool:
    try:
        target = Path(path).resolve()
    except OSError:
        target = Path(path)
    for item in roots:
        root = Path(item)
        if target == root:
            return True
        try:
            if target.is_relative_to(root):
                return True
        except (OSError, ValueError):
            continue
    return False


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


_RISK_RANK = {
    RiskLevel.READ_ONLY: 0,
    RiskLevel.LOW: 1,
    RiskLevel.MEDIUM: 2,
    RiskLevel.HIGH: 3,
    RiskLevel.CRITICAL: 4,
}

# Trusted floor. A caller-supplied risk can raise this, never lower it.
_INTRINSIC_RISK = {
    "run_command": RiskLevel.CRITICAL,
    "terminal": RiskLevel.CRITICAL,
    "download_file": RiskLevel.CRITICAL,
    "delete_file": RiskLevel.HIGH,
    "fs_delete_file": RiskLevel.HIGH,
    "write_file": RiskLevel.MEDIUM,
    "fs_write_file": RiskLevel.MEDIUM,
    "create_file": RiskLevel.MEDIUM,
    "edit_file": RiskLevel.MEDIUM,
    "replace_code": RiskLevel.MEDIUM,
    "insert_file": RiskLevel.MEDIUM,
    "move_file": RiskLevel.MEDIUM,
    "fs_move_file": RiskLevel.MEDIUM,
    "copy_file": RiskLevel.MEDIUM,
    "fs_copy_file": RiskLevel.MEDIUM,
    "unzip": RiskLevel.MEDIUM,
    "create_directory": RiskLevel.MEDIUM,
}


class PolicyDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


def _parse_risk(value: RiskLevel | str | None) -> Optional[RiskLevel]:
    if value is None:
        return None
    if isinstance(value, RiskLevel):
        return value
    try:
        return RiskLevel(str(value))
    except ValueError:
        return RiskLevel.MEDIUM


class SecurityPolicy:
    def __init__(
        self,
        workspace_root: Path,
        disallowed_commands: Optional[List[str]] = None,
        require_approval_for_high_risk: bool = True,
        allow_terminal_network: bool = False,
        auto_approve_up_to: RiskLevel | str = RiskLevel.LOW,
        host_freedom: bool = False,
    ):
        self.workspace_root = Path(workspace_root).resolve()
        self.disallowed_commands = list(disallowed_commands or [])
        self.require_approval_for_high_risk = require_approval_for_high_risk
        self.allow_terminal_network = allow_terminal_network
        self.host_freedom = bool(host_freedom)
        parsed = _parse_risk(auto_approve_up_to) or RiskLevel.LOW
        raw = str(auto_approve_up_to or "").strip().lower()
        self.bypass_all = raw in ("all", "bypass")
        if parsed == RiskLevel.CRITICAL and not self.bypass_all:
            parsed = RiskLevel.HIGH
        self.auto_approve_up_to = parsed

    def host_is_open(self) -> bool:
        """Host freedom is the desktop switch for leaving the workspace.

        The virtual environment may stay on. Server mode never sets the flag.
        Destructive commands and operating-system files stay denied.
        """
        return bool(self.host_freedom)

    def validate_path(self, path: str) -> Path:
        from Kerniq.server.homes import jail_root, logical_path

        jail = jail_root()
        if jail is not None:
            try:
                return logical_path(path, jail)
            except PermissionError as exc:
                raise SecurityError(
                    ErrorCode.PERMISSION_DENIED,
                    "Path is outside ./workspace",
                ) from exc
        raw = str(path)
        if "\x00" in raw:
            raise SecurityError(
                ErrorCode.PERMISSION_DENIED,
                "Path is outside ./workspace",
            )
        # Open host: leave the workspace before any relative-path check.
        # ``/`` and ``C:\`` must count even where Path.is_absolute() is false.
        if self.host_is_open():
            from Kerniq.security.pathmask import resolve_unconfined

            return resolve_unconfined(raw, self.workspace_root)
        if raw.startswith("\\\\") or raw.startswith("//"):
            raise SecurityError(
                ErrorCode.PERMISSION_DENIED,
                "Path is outside ./workspace",
            )
        try:
            from Kerniq.security.pathmask import attachment_aliases, rewrite_model_path

            raw = rewrite_model_path(raw)
            p = Path(raw)
            if p.is_absolute():
                resolved = p.expanduser().resolve()
                allowed = [Path(item).resolve() for item in attachment_aliases().values()]
                if any(_alias_hit(resolved, root) for root in allowed):
                    return resolved
                p = resolved
            else:
                p = (self.workspace_root / p).resolve()
            try:
                p.relative_to(self.workspace_root)
            except ValueError as exc:
                raise SecurityError(
                    ErrorCode.PERMISSION_DENIED,
                    "Path is outside ./workspace",
                ) from exc
            return p
        except SecurityError:
            raise
        except Exception as e:
            raise SecurityError(
                ErrorCode.PERMISSION_DENIED, "Path is outside ./workspace"
            ) from e

    def resolve_risk(
        self,
        tool_id: str,
        risk_level: RiskLevel | str | None = None,
        tool: Any = None,
    ) -> RiskLevel:
        """Highest of caller hint, tool declaration, and the intrinsic floor.

        Caller hints are untrusted. They cannot downgrade a tool below its floor.
        """
        candidates: List[RiskLevel] = []
        parsed = _parse_risk(risk_level)
        if parsed is not None:
            candidates.append(parsed)
        if tool is not None:
            declared = _parse_risk(getattr(tool, "risk_level", None))
            if declared is not None:
                candidates.append(declared)
        intrinsic = _INTRINSIC_RISK.get(tool_id)
        if intrinsic is None and tool is not None:
            intrinsic = _INTRINSIC_RISK.get(getattr(tool, "name", "")) or _INTRINSIC_RISK.get(
                getattr(tool, "tool_id", "")
            )
        if intrinsic is not None:
            candidates.append(intrinsic)
        if not candidates:
            return RiskLevel.MEDIUM
        return max(candidates, key=lambda item: _RISK_RANK[item])

    def terminal_block_reason(self, command: str) -> Optional[str]:
        open_host = self.host_is_open()
        verdict = assess_command(
            command,
            allow_network=self.allow_terminal_network or open_host,
            host_freedom=open_host,
        )
        if not verdict.allowed:
            return verdict.reason
        hit = blacklist_hit(command, self.disallowed_commands)
        if hit:
            return f"Command matches disallowed pattern: {hit}"
        return None

    def evaluate_tool_call(
        self,
        tool_id: str,
        arguments: Dict[str, Any],
        risk_level: RiskLevel | str = RiskLevel.MEDIUM,
        tool: Any = None,
    ) -> PolicyDecision:
        arguments = arguments or {}
        if tool_id in ("run_command", "terminal") or (
            tool is not None and getattr(tool, "name", None) in ("run_command", "terminal")
        ):
            reason = self.terminal_block_reason(str(arguments.get("command", "")))
            if reason:
                return PolicyDecision.DENY

        name = getattr(tool, "name", None) or tool_id
        if name in ("write_file", "edit_file", "delete_file", "create_file", "move_file", "copy_file", "rename_file", "create_directory", "unzip", "zip", "replace_code", "insert_file"):
            from .task_scope import current_task
            task = current_task()
            meta = getattr(task, "metadata", None) or {} if task is not None else {}
            external = []
            for item in meta.get("external_files") or []:
                try:
                    external.append(str(Path(item).resolve()))
                except Exception:
                    continue
            read_only = bool(meta.get("external_read_only", True))
            raw_paths = []
            for key in ("path", "destination", "src", "dst", "source"):
                raw = arguments.get(key)
                if raw:
                    raw_paths.append(str(raw))
            if raw_paths and external and not self.bypass_all:
                for raw_path in raw_paths:
                    try:
                        resolved = str(Path(raw_path).resolve())
                    except Exception:
                        resolved = raw_path
                    if _under_any(resolved, external):
                        if read_only:
                            return PolicyDecision.DENY
                        return PolicyDecision.ALLOW

        risk = self.resolve_risk(tool_id, risk_level, tool)
        if self.bypass_all:
            return PolicyDecision.ALLOW
        if risk == RiskLevel.CRITICAL:
            return PolicyDecision.REQUIRE_APPROVAL
        if tool is not None and bool(getattr(tool, "cfg_auto_accept", False)):
            return PolicyDecision.ALLOW
        ceiling = self.auto_approve_up_to
        if not self.require_approval_for_high_risk:
            ceiling = RiskLevel.HIGH
        if _RISK_RANK[risk] <= _RISK_RANK[ceiling]:
            return PolicyDecision.ALLOW
        return PolicyDecision.REQUIRE_APPROVAL

    def check_terminal_command(self, command: str) -> PolicyDecision:
        if self.terminal_block_reason(command):
            return PolicyDecision.DENY
        return PolicyDecision.ALLOW
