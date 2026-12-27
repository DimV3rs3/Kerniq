# Telegram Integration Plugin for Kerniq

## Overview

Telegram Integration provides a Telegram bot interface to Kerniq's existing agent and orchestrator. It does NOT create a second agent, execution loop, or conversation engine — all work goes through Kerniq's native pipeline.

## Architecture

### Core Components

1. **Plugin Entry Point** (`main.py`)
   - `PluginImpl` class implementing the Kerniq plugin contract
   - Manages bot lifecycle (initialize/shutdown)
   - Provides settings schema and WebUI extension contributions

2. **Telegram Bot Manager** (`bot.py`)
   - Long-polling Telegram API client via aiogram 3.x
   - Message routing and command parsing
   - Status message management
   - File download and attachment processing

3. **Storage Layer** (`storage.py`)
   - Bot token encrypted with Kerniq's settings key (`enc:v1:`), not a per-process key
   - Single-use pairing tokens with expiration
   - Account registration and revocation
   - A short Telegram thread that is not a Kerniq chat

## Integration Points

### Conversation Model
- Each Telegram user has a separate thread in `state/telegram_threads.json`
- That thread is not listed with Kerniq chats and `/delete` clears only it
- The model sees the last 20 turns. At most 40 turns are stored
- Kerniq chats and the ChatLog are not created or deleted by this plugin

### Execution Pipeline
- A message runs the same agent, provider, and tool registry as the CLI
- The reply is one plain-text Telegram message. MarkdownV2 is not used
- Calls to Telegram are paced so the bot API is not flooded
- `/stop` cancels the running turn and does not deliver the reply
- If aiogram is not installed, the plugin stays loaded and the bot stays off

### Attachment Processing
- Incoming files → attachments directory via Kerniq's pipeline
- Same validation rules (blocked types, size limits)
- Per-user storage in Server Mode

### File Delivery
- Relevant files detected from execution events
- ZIP archive created with safe path filtering
- No Telegram-specific tools exposed to the model
- Automatic delivery upon task completion

## Commands

| Command | Description |
|---------|-------------|
| `/pair <token>` | Register account (unregistered users only) |
| `/delete` | Clear this Telegram thread only. Kerniq chats stay |
| `/stop` | Cancel the running reply and do not send it |
| `/status` | Show current Kerniq status and active tasks |
| `/config` | Display configuration summary (no secrets) |

## Security

### Authentication
- Secure pairing flow: token generated in WebUI → sent to bot → validated once
- Pairing tokens expire after 5 minutes
- Account revocation immediately prevents access
- Unregistered users can only use /pair command

### Secrets Storage
- Bot token is encrypted with Kerniq's settings key and is not plaintext on disk
- A new process can still read the token. The key is `state/.settings.key`
- Never exposed through /config or WebUI responses
- Fail-closed if secure storage unavailable

### File Safety
- Path traversal prevention for incoming files
- Sensitive file exclusion from archives (.env, secrets.json, etc.)
- Dependency directories excluded (node_modules, __pycache__)
- Size limits enforced per API implementation

## Installation

1. Install dependencies:
   ```bash
   pip install aiogram cryptography
   ```

2. Place plugin folder in Kerniq's plugins directory

3. Configure via WebUI → Telegram Integration settings:
   - Enter bot token (encrypted)
   - Set API URL (cloud or local Bot API Server)
   - Generate pairing tokens for users

## Testing

Run tests from the plugin directory:
```bash
cd plugins/plugin_telegram_integration
python -m pytest tests/test_telegram_plugin.py -v
```

Test categories:
- Storage (SecureStorage, PairingTokenStore, AccountStore, ConversationStateStore)
- File Delivery (RelevanceDetector, ArchiveCreator, FilePathValidator)
- Synchronization (ConversationSyncManager, EventForwarder, EchoPrevention)
- Settings Panel and Integration flows
- Full pairing flow and conversation lifecycle

## Limitations

1. **aiogram dependency required** — bot functionality unavailable without it
2. **cryptography recommended** — secure storage fallback exists but less protected
3. **No webhook support in initial version** — polling only
4. **Telegram markdown limitations** — complex formatting truncated at 4096 chars
5. **File delivery limit** — 10 files per archive, ~2GB max (local API) or 50MB (cloud)
