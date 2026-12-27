"""WebUI extensions for Telegram Integration plugin.

``settings.py`` defines the panel class and the HTML/API helpers; there is
no module-level ``get_settings_panel`` — importing one used to make every
``webui`` import of this package fail with ImportError.
"""

from .settings import TelegramSettingsPanel, get_settings_html, handle_api_endpoint

__all__ = ["TelegramSettingsPanel", "get_settings_html", "handle_api_endpoint"]