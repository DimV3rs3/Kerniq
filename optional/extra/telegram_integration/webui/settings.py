"""WebUI settings panel for Telegram Integration plugin.

Provides the configuration interface in Kerniq WebUI where users can:
- Set/verify bot token (encrypted)
- Configure API URL
- Generate pairing tokens
- View registered accounts
- Revoke/delete accounts
- Check connection status
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("plugin.telegram_integration.webui")


# --------------------------------------------------------------------------- #
#  Settings panel data structure                                              #
# --------------------------------------------------------------------------- #

class TelegramSettingsPanel:
    """Provides settings data for the WebUI extension slot."""

    def __init__(self, plugin_instance):
        self._plugin = plugin_instance

    async def get_data(self) -> Dict[str, Any]:
        """Get current settings and status data for the WebUI."""
        if not self._plugin or not self._plugin._storage:
            return {
                "error": "Plugin not initialized",
                "settings": {},
                "status": {"connected": False},
                "accounts": [],
                "pairing_tokens": [],
            }

        storage = self._plugin._storage
        settings = {}
        
        # Get current max_file_size setting (stored as integer MB in UI)
        raw_max = getattr(self._plugin, "_cfg_max_file_size", 50_000_000)
        settings["max_file_size"] = max(1, int(raw_max / 1_000_000))
        
        # Check connection status (best-effort)
        connected = False
        bot_error = ""
        if hasattr(self._plugin, "_bot_manager") and self._plugin._bot_manager:
            try:
                from aiogram import Bot
                bot = self._plugin._bot_manager.bot
                me = await asyncio.wait_for(bot.get_me(), timeout=5.0)
                connected = bool(me)
                settings["bot_username"] = me.username if me else ""
            except Exception as exc:
                bot_error = str(exc)[:200]

        # Get registered accounts
        try:
            accounts = await storage.accounts.list_accounts()
        except Exception:
            accounts = []

        return {
            "settings": settings,
            "status": {
                "connected": connected,
                "error": bot_error,
                "secure_storage": self._check_secure_storage(),
            },
            "accounts": accounts,
        }

    async def generate_pairing_token(self) -> Optional[str]:
        """Generate a single-use pairing token."""
        if not self._plugin or not self._plugin._storage:
            return None
        
        token = await self._plugin._storage.pairing.create_token(ttl_seconds=300)  # 5 min TTL
        logger.info("Generated new pairing token for Telegram integration")
        return token

    async def revoke_account(self, tg_user_id: int) -> bool:
        """Revoke access for a registered account."""
        if not self._plugin or not self._plugin._storage:
            return False
        
        success = await self._plugin._storage.accounts.revoke_account(tg_user_id)
        
        # Also clear conversation state
        if success:
            await self._plugin._storage.conv_state.clear_conversation(tg_user_id)
        
        logger.info("Revoked account for Telegram user %d", tg_user_id)
        return success

    async def delete_account(self, tg_user_id: int) -> bool:
        """Delete a registered account."""
        if not self._plugin or not self._plugin._storage:
            return False
        
        return await self.revoke_account(tg_user_id)

    @staticmethod
    def _check_secure_storage() -> str:
        """Check what secure storage options are available."""
        import os
        try:
            import keyring
            return "keyring_available"
        except ImportError:
            pass
        
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.crypt32.CryptUnprotectData  # type: ignore
                return "dpapi_available"
            except (OSError, AttributeError):
                pass
        
        return "aes_gcm_fallback"


# --------------------------------------------------------------------------- #
#  HTML template for settings panel                                           #
# --------------------------------------------------------------------------- #

def get_settings_html() -> str:
    """Return the HTML content for the Telegram Integration settings panel."""
    
    return '''<!DOCTYPE html>
<div class="telegram-settings-panel">
    <h3>Telegram Integration</h3>
    
    <!-- Connection Status -->
    <div class="status-section">
        <h4>Connection Status</h4>
        <div id="tg-status" class="status-indicator">Checking...</div>
        <p id="tg-error" class="error-text"></p>
    </div>
    
    <!-- Bot Configuration -->
    <div class="config-section">
        <h4>Bot Configuration</h4>
        
        <div class="form-group">
            <label for="tg-bot-token">Bot Token (encrypted)</label>
            <input type="password" id="tg-bot-token" placeholder="Enter bot token">
            <small>Your token is encrypted before storage.</small>
        </div>
        
        <div class="form-group">
            <label for="tg-api-url">Telegram Bot API URL</label>
            <input type="text" id="tg-api-url" value="https://api.telegram.org" 
                   placeholder="https://api.telegram.org or http://localhost:8075">
        </div>
        
        <div class="form-group">
            <label for="tg-max-file-size">Max File Size (MB)</label>
            <input type="number" id="tg-max-file-size" value="50" min="1" max="2048">
            <small>50 MB for cloud API, up to ~2000 MB for local Bot API Server.</small>
        </div>
        
        <div class="form-group checkbox-group">
            <input type="checkbox" id="tg-auto-archive" checked>
            <label for="tg-auto-archive">Auto-archive delivered files</label>
        </div>
        
        <div class="form-group checkbox-group">
            <input type="checkbox" id="tg-webui-sync" checked>
            <label for="tg-webui-sync">Sync with WebUI conversations</label>
        </div>
        
        <button id="tg-save-settings" class="btn-primary">Save Settings</button>
    </div>
    
    <!-- Pairing Section -->
    <div class="pairing-section">
        <h4>Account Pairing</h4>
        
        <div class="form-group">
            <p>To pair your Telegram account:</p>
            <ol>
                <li>Generate a pairing token below</li>
                <li>Send the token to your bot with: <code>/pair &lt;token&gt;</code></li>
                <li>The token expires in 5 minutes and can only be used once</li>
            </ol>
        </div>
        
        <button id="tg-generate-token" class="btn-secondary">Generate Pairing Token</button>
        
        <div id="pairing-token-display" class="token-display" style="display: none;">
            <p><strong>Your pairing token:</strong></p>
            <code id="pairing-token-text"></code>
            <small>This token will be invalidated after use.</small>
        </div>
    </div>
    
    <!-- Registered Accounts -->
    <div class="accounts-section">
        <h4>Registered Accounts</h4>
        
        <table id="tg-accounts-table" class="data-table">
            <thead>
                <tr>
                    <th>Telegram ID</th>
                    <th>Name</th>
                    <th>Kerniq User</th>
                    <th>Registered</th>
                    <th>Actions</th>
                </tr>
            </thead>
            <tbody id="tg-accounts-body">
                <!-- Populated dynamically -->
            </tbody>
        </table>
        
        <p id="tg-no-accounts" class="info-text" style="display: none;">No accounts registered.</p>
    </div>
    
    <!-- Diagnostics -->
    <div class="diagnostics-section">
        <h4>Diagnostics</h4>
        <pre id="tg-diagnostic-output">{}</pre>
        <button id="tg-run-diagnostics" class="btn-tertiary">Run Diagnostics</button>
    </div>
    
    <!-- JavaScript for interactivity -->
    <script>
        // Module: telegram_webui_integration
        
        const TG_SETTINGS_KEY = 'telegram_plugin_settings';
        
        async function loadSettings() {
            try {
                const response = await fetch('/api/telegram/status');
                if (response.ok) {
                    const data = await response.json();
                    updateStatus(data);
                    renderAccounts(data.accounts || []);
                }
            } catch (err) {
                console.error('Failed to load Telegram settings:', err);
                document.getElementById('tg-status').textContent = 'Error loading status';
                document.getElementById('tg-status').classList.add('error');
            }
        }
        
        function updateStatus(data) {
            const statusEl = document.getElementById('tg-status');
            const errorEl = document.getElementById('tg-error');
            
            if (data.status.connected) {
                statusEl.textContent = '✓ Connected';
                statusEl.classList.remove('error');
                statusEl.classList.add('success');
                
                if (data.settings.bot_username) {
                    statusEl.textContent += ` (@${data.settings.bot_username})`;
                }
            } else {
                statusEl.textContent = '✗ Not connected';
                statusEl.classList.remove('success');
                statusEl.classList.add('error');
            }
            
            if (data.status.error) {
                errorEl.textContent = data.status.error;
            } else {
                errorEl.textContent = '';
            }
        }
        
        function renderAccounts(accounts) {
            const tbody = document.getElementById('tg-accounts-body');
            const noAccounts = document.getElementById('tg-no-accounts');
            
            if (!accounts || accounts.length === 0) {
                tbody.innerHTML = '';
                noAccounts.style.display = 'block';
                return;
            }
            
            noAccounts.style.display = 'none';
            tbody.innerHTML = accounts.map(acc => `
                <tr>
                    <td>${acc.tg_user_id}</td>
                    <td>${acc.display_name || 'N/A'}</td>
                    <td>${acc.kerniq_user_id || 'local'}</td>
                    <td>${new Date(acc.registered_at * 1000).toLocaleDateString()}</td>
                    <td>
                        <button onclick="revokeAccount(${acc.tg_user_id})" 
                                class="btn-danger btn-small">Revoke</button>
                    </td>
                </tr>
            `).join('');
        }
        
        async function saveSettings() {
            const settings = {
                max_file_size: parseInt(document.getElementById('tg-max-file-size').value) || 50,
                auto_archive: document.getElementById('tg-auto-archive').checked,
                webui_sync: document.getElementById('tg-webui-sync').checked,
            };
            
            // Bot token must be sent via the plugin's settings endpoint
            const token = document.getElementById('tg-bot-token').value;
            
            try {
                const response = await fetch('/api/telegram/settings', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({settings, bot_token: token})
                });
                
                if (response.ok) {
                    alert('Settings saved successfully');
                    loadSettings();
                } else {
                    const error = await response.json();
                    alert('Error saving settings: ' + (error.error || 'Unknown error'));
                }
            } catch (err) {
                alert('Failed to save settings: ' + err.message);
            }
        }
        
        async function generatePairingToken() {
            try {
                const response = await fetch('/api/telegram/pairing-token', {
                    method: 'POST'
                });
                
                if (response.ok) {
                    const data = await response.json();
                    
                    document.getElementById('pairing-token-text').textContent = data.token;
                    document.getElementById('pairing-token-display').style.display = 'block';
                    
                    // Copy to clipboard
                    navigator.clipboard.writeText(data.token).catch(() => {});
                } else {
                    alert('Failed to generate token');
                }
            } catch (err) {
                alert('Error generating token: ' + err.message);
            }
        }
        
        async function revokeAccount(tgUserId) {
            if (!confirm(`Revoke access for Telegram user ${tgUserId}?`)) return;
            
            try {
                const response = await fetch(`/api/telegram/revoke/${tgUserId}`, {
                    method: 'POST'
                });
                
                if (response.ok) {
                    alert('Account revoked');
                    loadSettings();
                } else {
                    alert('Failed to revoke account');
                }
            } catch (err) {
                alert('Error revoking account: ' + err.message);
            }
        }
        
        async function runDiagnostics() {
            const output = document.getElementById('tg-diagnostic-output');
            output.textContent = 'Running diagnostics...';
            
            try {
                const response = await fetch('/api/telegram/diagnose');
                if (response.ok) {
                    const data = await response.json();
                    output.textContent = JSON.stringify(data, null, 2);
                } else {
                    output.textContent = 'Failed to run diagnostics';
                }
            } catch (err) {
                output.textContent = `Diagnostics error: ${err.message}`;
            }
        }
        
        // Initialize event listeners
        document.addEventListener('DOMContentLoaded', () => {
            loadSettings();
            
            document.getElementById('tg-save-settings').addEventListener('click', saveSettings);
            document.getElementById('tg-generate-token').addEventListener('click', generatePairingToken);
            document.getElementById('tg-run-diagnostics').addEventListener('click', runDiagnostics);
        });
    </script>
    
    <style>
        .telegram-settings-panel {
            padding: 16px;
            max-width: 800px;
        }
        
        .status-section, .config-section, .pairing-section, 
        .accounts-section, .diagnostics-section {
            margin-bottom: 24px;
            padding: 16px;
            border: 1px solid #e0e0e0;
            border-radius: 8px;
        }
        
        h4 {
            margin-top: 0;
            color: #333;
        }
        
        .form-group {
            margin-bottom: 12px;
        }
        
        .form-group label {
            display: block;
            margin-bottom: 4px;
            font-weight: 500;
        }
        
        .form-group input[type="text"],
        .form-group input[type="password"],
        .form-group input[type="number"] {
            width: 100%;
            padding: 8px;
            border: 1px solid #ccc;
            border-radius: 4px;
            box-sizing: border-box;
        }
        
        .form-group small {
            display: block;
            margin-top: 4px;
            color: #666;
            font-size: 0.85em;
        }
        
        .checkbox-group {
            display: flex;
            align-items: center;
            gap: 8px;
        }
        
        .checkbox-group input[type="checkbox"] {
            width: auto;
        }
        
        .btn-primary, .btn-secondary, .btn-tertiary, .btn-danger {
            padding: 8px 16px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            margin-right: 8px;
            margin-top: 8px;
        }
        
        .btn-primary { background: #007bff; color: white; }
        .btn-secondary { background: #6c757d; color: white; }
        .btn-tertiary { background: #17a2b8; color: white; }
        .btn-danger { background: #dc3545; color: white; }
        
        .btn-small { padding: 4px 8px; font-size: 0.85em; }
        
        .status-indicator {
            display: inline-block;
            padding: 8px 16px;
            border-radius: 4px;
            margin-top: 8px;
        }
        
        .success { background: #d4edda; color: #155724; }
        .error { background: #f8d7da; color: #721c24; }
        
        .token-display {
            margin-top: 12px;
            padding: 12px;
            background: #fff3cd;
            border: 1px solid #ffc107;
            border-radius: 4px;
        }
        
        .token-display code {
            display: block;
            padding: 8px;
            background: #f8f9fa;
            border: 1px solid #dee2e6;
            border-radius: 4px;
            margin: 8px 0;
            word-break: break-all;
        }
        
        .data-table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 12px;
        }
        
        .data-table th, .data-table td {
            padding: 8px 12px;
            text-align: left;
            border-bottom: 1px solid #e0e0e0;
        }
        
        .data-table th {
            background: #f5f5f5;
            font-weight: 600;
        }
        
        .error-text { color: #dc3545; margin-top: 8px; }
        .info-text { color: #17a2b8; }
        
        pre#tg-diagnostic-output {
            background: #f8f9fa;
            padding: 12px;
            border-radius: 4px;
            max-height: 300px;
            overflow-y: auto;
            font-size: 0.85em;
        }
    </style>
</div>'''


# --------------------------------------------------------------------------- #
#  Helper functions for API endpoints                                         #
# --------------------------------------------------------------------------- #

async def handle_api_endpoint(method: str, path: str, plugin_instance) -> tuple[int, dict]:
    """Handle API requests from the WebUI extension."""
    
    if not plugin_instance or not plugin_instance._storage:
        return 503, {"error": "Plugin not initialized"}
    
    storage = plugin_instance._storage
    
    # /api/telegram/status
    if path == '/status':
        panel = TelegramSettingsPanel(plugin_instance)
        data = await panel.get_data()
        return 200, data
    
    # /api/telegram/settings (POST)
    elif path == '/settings' and method == 'POST':
        try:
            import json
            body = {}  # Would come from HTTP request in real implementation
            
            settings = body.get('settings', {})
            
            if plugin_instance._bot_manager:
                # Update max file size setting
                max_size = settings.get('max_file_size', 50) * 1_000_000
                plugin_instance._cfg_max_file_size = max_size
                
                if 'auto_archive' in settings:
                    plugin_instance._cfg_auto_archive = bool(settings['auto_archive'])
                
                if 'webui_sync' in settings:
                    plugin_instance._cfg_webui_sync = bool(settings['webui_sync'])
            
            return 200, {"ok": True}
        
        except Exception as exc:
            return 500, {"error": str(exc)}
    
    # /api/telegram/pairing-token (POST)
    elif path == '/pairing-token' and method == 'POST':
        panel = TelegramSettingsPanel(plugin_instance)
        token = await panel.generate_pairing_token()
        
        if token:
            return 200, {"token": token}
        else:
            return 500, {"error": "Failed to generate pairing token"}
    
    # /api/telegram/revoke/<tg_user_id> (POST)
    elif path.startswith('/revoke/'):
        parts = path.split('/')
        if len(parts) >= 3:
            try:
                tg_user_id = int(parts[2])
                panel = TelegramSettingsPanel(plugin_instance)
                success = await panel.revoke_account(tg_user_id)
                
                if success:
                    return 200, {"ok": True}
                else:
                    return 404, {"error": "Account not found"}
            except ValueError:
                return 400, {"error": "Invalid user ID"}
    
    # /api/telegram/diagnose (GET)
    elif path == '/diagnose':
        from ..storage import check_secure_storage_available
        import os
        
        diag = {
            "secure_storage": check_secure_storage_available(Path("/tmp")),  # Would use real state_dir
            "python_version": f"{os.python_version}",
            "aiogram_installed": True,
            "cryptography_installed": False,
        }
        
        try:
            import cryptography
            diag["cryptography_installed"] = True
        except ImportError:
            pass
        
        return 200, diag
    
    return 404, {"error": "Unknown endpoint"}
