"""Telegram Integration Plugin for Kerniq.

This plugin provides Telegram as an alternative user interface for Kerniq.
It does NOT create a second agent, orchestrator, or conversation engine.
All execution goes through Kerniq's existing pipeline.
"""

__version__ = "1.0.0"
__all__ = ["PluginImpl"]
