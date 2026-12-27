"""Exception hierarchy for CIE.

Every error carries a stable machine-readable ``code`` so the Orchestrator,
policy engine and MCP tools can branch on it without string matching.
"""

from __future__ import annotations


class CIEError(Exception):
    """Base class for all CIE errors."""

    code = "CIE_ERROR"

    def __init__(self, message: str, *, code: str | None = None, **details) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.details = details


class ConfigurationError(CIEError):
    code = "CONFIG_ERROR"


class PermissionDeniedError(CIEError):
    code = "PERMISSION_DENIED"


class RiskBlockedError(PermissionDeniedError):
    code = "RISK_BLOCKED"


class ApprovalRequiredError(CIEError):
    """Raised when a HIGH_RISK/CRITICAL action needs explicit approval."""

    code = "APPROVAL_REQUIRED"


class EmergencyStopError(CIEError):
    code = "EMERGENCY_STOP"


class CIETimeoutError(CIEError):
    code = "TIMEOUT"


class WindowNotFoundError(CIEError):
    code = "WINDOW_NOT_FOUND"


class ProcessError(CIEError):
    code = "PROCESS_ERROR"


class ClipboardError(CIEError):
    code = "CLIPBOARD_ERROR"


class CaptureError(CIEError):
    code = "CAPTURE_ERROR"


class PlatformUnsupportedError(CIEError):
    code = "PLATFORM_UNSUPPORTED"