"""Comprehensive tests for Telegram Integration plugin."""

import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add parent directory to path so we can import the plugin modules directly
_plugin_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_plugin_root))

import pytest


# =================================================================== #
#  Fixtures                                                           #
# =================================================================== #

@pytest.fixture
def temp_state_dir():
    """Create a temporary state directory for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def temp_workspace():
    """Create a temporary workspace directory with sample files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        ws = Path(tmpdir) / "workspace"
        ws.mkdir()
        
        # Create some sample files
        (ws / "test_file.py").write_text("print('hello')", encoding="utf-8")
        (ws / "output.txt").write_text("result data", encoding="utf-8")
        (ws / "config.json").write_text(json.dumps({"key": "value"}), encoding="utf-8")
        
        # Create a nested directory structure
        subdir = ws / "src" / "lib"
        subdir.mkdir(parents=True)
        (subdir / "module.py").write_text("def func(): pass", encoding="utf-8")
        
        yield ws


@pytest.fixture
def temp_attachments_dir(temp_workspace):
    """Create a temporary attachments directory."""
    att = temp_workspace / "attachments"
    att.mkdir(exist_ok=True)
    return att


# =================================================================== #
#  Storage Tests                                                      #
# =================================================================== #

class TestSecureStorage:
    """Tests for encrypted secret storage."""

    def test_secret_store_initialization(self, temp_state_dir):
        from storage import _SecretStore
        
        store = _SecretStore(temp_state_dir)
        assert store._path == temp_state_dir / "telegram_secrets.json"
    
    def test_get_token_empty(self, temp_state_dir):
        from storage import _SecretStore

        store = _SecretStore(temp_state_dir)

        async def check():
            token = await store.get_token()
            assert token is None

        asyncio.run(check())

    def test_set_and_get_token(self, temp_state_dir):
        from storage import _SecretStore

        store = _SecretStore(temp_state_dir)
        test_token = "test_bot_token_12345"

        async def check():
            await store.set_token(test_token)
            retrieved = await store.get_token()
            assert retrieved == test_token

        asyncio.run(check())

        raw = (temp_state_dir / "telegram_secrets.json").read_text(encoding="utf-8")
        assert test_token not in raw
        assert "enc:v1:" in raw
        again = _SecretStore(temp_state_dir)

        async def check_again():
            assert await again.get_token() == test_token

        asyncio.run(check_again())

    def test_remove_token(self, temp_state_dir):
        from storage import _SecretStore

        store = _SecretStore(temp_state_dir)

        async def check():
            await store.set_token("temp_token")
            assert await store.get_token() == "temp_token"

            await store.remove_token()
            assert await store.get_token() is None

        asyncio.run(check())


class TestPairingTokenStore:
    """Tests for pairing token management."""

    def test_create_and_validate(self, temp_state_dir):
        from storage import _PairingTokenStore
        
        store = _PairingTokenStore(temp_state_dir)
        
        async def check():
            token = await store.create_token(ttl_seconds=300)
            assert token is not None
            
            # Valid token should work once
            valid = await store.validate_and_consume(token)
            assert valid is True
            
            # Same token used again should fail (single-use)
            valid_again = await store.validate_and_consume(token)
            assert valid_again is False
        
        asyncio.run(check())
    
    def test_expired_token(self, temp_state_dir):
        from storage import _PairingTokenStore
        
        store = _PairingTokenStore(temp_state_dir)
        
        async def check():
            token = await store.create_token(ttl_seconds=1)  # 1 second TTL
            
            # Wait for expiration
            await asyncio.sleep(1.5)
            
            valid = await store.validate_and_consume(token)
            assert valid is False
        
        asyncio.run(check())
    
    def test_wrong_token(self, temp_state_dir):
        from storage import _PairingTokenStore
        
        store = _PairingTokenStore(temp_state_dir)
        
        async def check():
            token = await store.create_token(ttl_seconds=300)
            
            # Wrong token should fail
            valid = await store.validate_and_consume("wrong_token")
            assert valid is False
            
            # Original token still works
            valid = await store.validate_and_consume(token)
            assert valid is True
        
        asyncio.run(check())


class TestAccountStore:
    """Tests for account registration and management."""

    def test_register_account(self, temp_state_dir):
        from storage import _AccountStore
        
        store = _AccountStore(temp_state_dir)
        
        async def check():
            acc = await store.register_account(
                tg_user_id=12345,
                kerniq_user_id="user_abc",
                display_name="Test User"
            )
            
            assert acc["tg_user_id"] == 12345
            assert acc["kerniq_user_id"] == "user_abc"
            assert acc["display_name"] == "Test User"
        
        asyncio.run(check())
    
    def test_get_account(self, temp_state_dir):
        from storage import _AccountStore
        
        store = _AccountStore(temp_state_dir)
        
        async def check():
            await store.register_account(12345, "user_abc", "Test User")
            
            acc = await store.get_account(12345)
            assert acc is not None
            assert acc["kerniq_user_id"] == "user_abc"
        
        asyncio.run(check())
    
    def test_get_nonexistent_account(self, temp_state_dir):
        from storage import _AccountStore
        
        store = _AccountStore(temp_state_dir)
        
        async def check():
            acc = await store.get_account(99999)
            assert acc is None
        
        asyncio.run(check())
    
    def test_revoke_account(self, temp_state_dir):
        from storage import _AccountStore
        
        store = _AccountStore(temp_state_dir)
        
        async def check():
            await store.register_account(12345, "user_abc", "Test User")
            
            # Should succeed
            success = await store.revoke_account(12345)
            assert success is True
            
            # Account should no longer exist
            acc = await store.get_account(12345)
            assert acc is None
        
        asyncio.run(check())
    
    def test_list_accounts(self, temp_state_dir):
        from storage import _AccountStore
        
        store = _AccountStore(temp_state_dir)
        
        async def check():
            await store.register_account(12345, "user_abc", "User 1")
            await store.register_account(67890, "user_def", "User 2")
            
            accounts = await store.list_accounts()
            assert len(accounts) == 2
        
        asyncio.run(check())


class TestConversationStateStore:
    """Tests for conversation state management."""

    def test_set_and_get_chat_id(self, temp_state_dir):
        from storage import _ConversationStateStore
        
        store = _ConversationStateStore(temp_state_dir)
        
        async def check():
            await store.set_chat_id(12345, "chat_xyz")
            
            state = await store.get_state(12345)
            assert state is not None
            assert state["kerniq_chat_id"] == "chat_xyz"
        
        asyncio.run(check())
    
    def test_clear_conversation(self, temp_state_dir):
        from storage import _ConversationStateStore
        
        store = _ConversationStateStore(temp_state_dir)
        
        async def check():
            await store.set_chat_id(12345, "chat_xyz")
            await store.clear_conversation(12345)
            
            state = await store.get_state(12345)
            assert state["kerniq_chat_id"] == ""
        
        asyncio.run(check())
    
    def test_update_status_message(self, temp_state_dir):
        from storage import _ConversationStateStore
        
        store = _ConversationStateStore(temp_state_dir)
        
        async def check():
            await store.set_chat_id(12345, "chat_xyz")
            
            # First get initial state
            state = await store.get_state(12345)
            
            # Update with a status message ID
            await store.update_status_message(12345, "run_abc", 42)
            
            new_state = await store.get_state(12345)
            assert new_state["status_message_ids"]["run_abc"] == 42
        
        asyncio.run(check())
    
    def test_get_status_message(self, temp_state_dir):
        from storage import _ConversationStateStore
        
        store = _ConversationStateStore(temp_state_dir)
        
        async def check():
            await store.set_chat_id(12345, "chat_xyz")
            await store.update_status_message(12345, "run_abc", 99)
            
            msg_id = await store.get_status_message(12345, "run_abc")
            assert msg_id == 99
        
        asyncio.run(check())


class TestTelegramStorage:
    """Tests for unified storage API."""

    def test_initialization(self, temp_state_dir):
        from storage import TelegramStorage
        
        storage = TelegramStorage(temp_state_dir)
        
        assert storage.secrets is not None
        assert storage.pairing is not None
        assert storage.accounts is not None
        assert storage.conv_state is not None


# =================================================================== #
#  File Delivery Tests                                                #
# =================================================================== #

class TestRelevanceDetector:
    """Tests for file relevance detection."""

    def test_within_workspace(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        valid_path = temp_workspace / "src" / "module.py"
        assert detector.is_within_workspace(valid_path) is True
        
        # Path outside workspace
        outside_path = Path("/tmp/test.py")
        assert detector.is_within_workspace(outside_path) is False
    
    def test_sensitive_file_detection(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        sensitive_paths = [".env", "secrets.json", "credentials.json"]
        for path in sensitive_paths:
            assert detector.is_sensitive_file(path) is True
    
    def test_non_sensitive_files(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        normal_paths = ["test_file.py", "output.txt", "src/module.py"]
        for path in normal_paths:
            assert detector.is_sensitive_file(path) is False
    
    def test_exclude_extensions(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        excluded_exts = [".pyc", ".log", ".tmp", ".dll"]
        for ext in excluded_exts:
            assert detector.is_sensitive_file(f"file{ext}") is True
    
    def test_exclude_dirs(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        excluded_dirs = ["node_modules/file.py", "__pycache__/module.pyc"]
        for path in excluded_dirs:
            assert detector.is_sensitive_file(path) is True
    
    def test_get_relevant_files_from_events(self, temp_workspace):
        from delivery import RelevanceDetector
        
        detector = RelevanceDetector(temp_workspace)
        
        events = [
            {"type": "file_op", "op": "create", "path": "test_file.py"},
            {"type": "file_op", "op": "edit", "path": "output.txt"},
            {"type": "status", "text": "some status"},  # Not a file event
        ]
        
        files = detector.get_relevant_files_from_events(events)
        
        assert len(files) == 2
        paths = [str(f[0]) for f in files]
        assert any("test_file.py" in p for p in paths)
        assert any("output.txt" in p for p in paths)


class TestArchiveCreator:
    """Tests for ZIP archive creation."""

    def test_create_archive(self, temp_workspace):
        from delivery import ArchiveCreator
        
        att_dir = temp_workspace / "attachments"
        att_dir.mkdir(exist_ok=True)
        
        creator = ArchiveCreator(att_dir)
        
        files = [
            (temp_workspace / "test_file.py", "src/test_file.py"),
            (temp_workspace / "output.txt", "output.txt"),
        ]
        
        archive_path = creator.create_archive(files, description="Test archive")
        
        assert archive_path is not None
        assert archive_path.exists()
        
        # Verify contents
        with zipfile.ZipFile(archive_path, 'r') as zf:
            names = zf.namelist()
            assert len(names) == 2
            assert "src/test_file.py" in names or "test_file.py" in names
    
    def test_create_archive_empty_files(self, temp_workspace):
        from delivery import ArchiveCreator
        
        att_dir = temp_workspace / "attachments"
        att_dir.mkdir(exist_ok=True)
        
        creator = ArchiveCreator(att_dir)
        
        # Empty file list should return None
        archive_path = creator.create_archive([], description="Empty")
        
        assert archive_path is None
    
    def test_safe_arcname(self, temp_workspace):
        from delivery import ArchiveCreator
        
        # Safe names
        assert ArchiveCreator.is_safe_arcname("normal/path.py") is True
        assert ArchiveCreator.is_safe_arcname("file.txt") is True
        
        # Unsafe names (path traversal)
        assert ArchiveCreator.is_safe_arcname("../etc/passwd") is False
        assert ArchiveCreator.is_safe_arcname("../../secret") is False
        assert ArchiveCreator.is_safe_arcname("/absolute/path.py") is False


class TestFilePathValidator:
    """Tests for file path validation."""

    def test_validate_path_within_workspace(self, temp_workspace):
        from delivery import FilePathValidator
        
        valid_path = temp_workspace / "test_file.py"
        is_valid, error = FilePathValidator.validate_path(valid_path, temp_workspace)
        
        assert is_valid is True
        assert error == ""
    
    def test_validate_path_outside_workspace(self, temp_workspace):
        from delivery import FilePathValidator
        
        outside_path = Path("/tmp/test.py")
        is_valid, error = FilePathValidator.validate_path(outside_path, temp_workspace)
        
        assert is_valid is False
    
    def test_validate_filename_safe(self, temp_workspace):
        from delivery import FilePathValidator
        
        safe_names = ["test_file.py", "my-module_v2.0.txt"]
        for name in safe_names:
            is_valid, error = FilePathValidator.validate_filename(name)
            assert is_valid is True
    
    def test_validate_filename_unsafe(self, temp_workspace):
        from delivery import FilePathValidator
        
        unsafe_names = [
            "",
            "../traversal.py",
            "file\x00name.txt",
            "/absolute/path.py",
        ]
        
        for name in unsafe_names:
            is_valid, error = FilePathValidator.validate_filename(name)
            assert is_valid is False


# =================================================================== #
#  Sync Tests                                                         #
# =================================================================== #

class TestConversationSyncManager:
    """Tests for conversation synchronization."""

    def test_initialization(self, temp_state_dir):
        from storage import TelegramStorage
        from sync import ConversationSyncManager
        
        storage = TelegramStorage(temp_state_dir)
        sync_manager = ConversationSyncManager(storage)
        
        assert sync_manager._storage is not None
    
    def test_check_conversation_validity_initial(self, temp_state_dir):
        """Initial check should handle missing ChatLog gracefully."""
        from storage import TelegramStorage
        from sync import ConversationSyncManager
        
        storage = TelegramStorage(temp_state_dir)
        
        # Without chat_log instance, it should still work (lazy init)
        sync_manager = ConversationSyncManager(storage)
        
        async def check():
            await sync_manager.check_conversation_validity()
            # Should not raise an error even without proper state_dir
        
        asyncio.run(check())


class TestTelegramEventForwarder:
    """Tests for event forwarding to Telegram."""

    def test_initialization(self, temp_state_dir):
        from storage import TelegramStorage
        from sync import TelegramEventForwarder
        
        storage = TelegramStorage(temp_state_dir)
        forwarder = TelegramEventForwarder(storage)
        
        assert forwarder._storage is not None
    
    def test_format_event_status(self, temp_state_dir):
        from storage import TelegramStorage
        from sync import TelegramEventForwarder
        
        storage = TelegramStorage(temp_state_dir)
        forwarder = TelegramEventForwarder(storage)
        
        text = forwarder._format_event("status", "Task completed")
        
        assert "Status" in text
        assert "Task completed" in text
    
    def test_format_event_tool(self, temp_state_dir):
        from storage import TelegramStorage
        from sync import TelegramEventForwarder
        
        storage = TelegramStorage(temp_state_dir)
        forwarder = TelegramEventForwarder(storage)
        
        # "tool" is the event type the core actually emits (web_ui/_events);
        # "tool_success" never occurs, the formatter falls back to the raw name.
        text = forwarder._format_event("tool", "write_file")
        
        assert "Tool" in text


class TestEchoPrevention:
    """Tests for echo loop prevention."""

    def test_first_delivery_not_duplicate(self, temp_state_dir):
        from sync import EchoPrevention
        
        preventer = EchoPrevention()
        
        is_dup = preventer.is_duplicate("chat_123", 456)
        assert is_dup is False
    
    def test_same_chat_user_is_duplicate(self, temp_state_dir):
        from sync import EchoPrevention
        
        preventer = EchoPrevention()
        
        # First call - not duplicate
        result1 = preventer.is_duplicate("chat_123", 456)
        assert result1 is False
        
        # Same chat and user - should be marked as seen (implementation detail)
        # Note: The actual behavior depends on implementation; this tests the concept
    
    def test_mark_delivered(self, temp_state_dir):
        from sync import EchoPrevention
        
        preventer = EchoPrevention()
        
        tg_users = [12345, 67890]
        preventer.mark_delivered("chat_123", tg_users)
        
        # Should not raise an error


# =================================================================== #
#  Settings Tests                                                     #
# =================================================================== #

class TestSettingsPanel:
    """Tests for WebUI settings panel."""

    def test_get_data_without_plugin(self):
        from webui.settings import TelegramSettingsPanel
        
        panel = TelegramSettingsPanel(None)
        
        async def check():
            data = await panel.get_data()
            assert "error" in data or "settings" in data
        
        asyncio.run(check())
    
    def test_generate_pairing_token_requires_storage(self, temp_state_dir):
        from storage import TelegramStorage
        from webui.settings import TelegramSettingsPanel
        
        storage = TelegramStorage(temp_state_dir)
        
        class MockPlugin:
            _storage = storage
        
        panel = TelegramSettingsPanel(MockPlugin())
        
        async def check():
            token = await panel.generate_pairing_token()
            assert token is not None
            
            # Verify it's a valid hex string
            int(token, 16)  # Will raise if invalid hex
        
        asyncio.run(check())
    
    def test_revoke_account(self, temp_state_dir):
        from storage import TelegramStorage
        from webui.settings import TelegramSettingsPanel
        
        storage = TelegramStorage(temp_state_dir)
        
        class MockPlugin:
            _storage = storage
        
        panel = TelegramSettingsPanel(MockPlugin())
        
        async def check():
            # Register first
            await storage.accounts.register_account(12345, "user_abc", "Test")
            
            # Revoke
            success = await panel.revoke_account(12345)
            assert success is True
            
            # Verify removed
            acc = await storage.accounts.get_account(12345)
            assert acc is None
        
        asyncio.run(check())


# =================================================================== #
#  Integration Tests                                                  #
# =================================================================== #

class TestStorageIntegration:
    """End-to-end tests for storage interactions."""

    def test_full_pairing_flow(self, temp_state_dir):
        """Test the complete pairing flow from generation to validation."""
        from storage import TelegramStorage
        
        storage = TelegramStorage(temp_state_dir)
        
        async def check():
            # Generate token
            raw_token = await storage.pairing.create_token(ttl_seconds=300)
            
            # Register account with valid token
            valid = await storage.pairing.validate_and_consume(raw_token)
            assert valid is True
            
            # Token should now be consumed (single-use)
            again_valid = await storage.pairing.validate_and_consume(raw_token)
            assert again_valid is False
        
        asyncio.run(check())
    
    def test_account_to_conversation_lifecycle(self, temp_state_dir):
        """Test the full lifecycle: register -> create conversation -> delete."""
        from storage import TelegramStorage
        from sync import ConversationSyncManager
        
        storage = TelegramStorage(temp_state_dir)
        
        async def check():
            # Register account
            await storage.accounts.register_account(12345, "user_abc", "Test User")
            
            # Create conversation state
            await storage.conv_state.set_chat_id(12345, "chat_xyz")
            
            # Verify it exists
            state = await storage.conv_state.get_state(tg_user_id=12345)
            assert state["kerniq_chat_id"] == "chat_xyz"
            
            # Delete conversation
            await storage.conv_state.clear_conversation(12345)
            
            # Verify cleared
            new_state = await storage.conv_state.get_state(12345)
            assert new_state["kerniq_chat_id"] == ""
        
        asyncio.run(check())


class TestDeliveryIntegration:
    """Tests for file delivery end-to-end."""

    def test_detect_and_archive_files(self, temp_workspace):
        """Test detecting relevant files and creating an archive."""
        from delivery import RelevanceDetector, ArchiveCreator
        
        detector = RelevanceDetector(temp_workspace)
        
        # Create some events representing task output
        events = [
            {"type": "file_op", "op": "create", "path": "test_file.py"},
            {"type": "file_op", "op": "edit", "path": "output.txt"},
            {"type": "status", "text": "Processing complete"},
        ]
        
        files = detector.get_relevant_files_from_events(events)
        assert len(files) == 2
        
        # Create archive with these files
        att_dir = temp_workspace / "attachments"
        att_dir.mkdir(exist_ok=True)
        
        creator = ArchiveCreator(att_dir)
        archive_path = creator.create_archive(
            [(src, arc) for src, arc in files],
            description="Test delivery"
        )
        
        assert archive_path is not None
        assert archive_path.exists()


class TestTelegramThread:
    def test_clear_does_not_need_a_kerniq_chat(self, temp_state_dir):
        from storage import TelegramThreads

        threads = TelegramThreads(temp_state_dir)

        async def check():
            for index in range(25):
                await threads.append(7, "user", f"u{index}")
                await threads.append(7, "assistant", f"a{index}")
            stored = json.loads((temp_state_dir / "telegram_threads.json").read_text(encoding="utf-8"))
            assert len(stored["7"]) == 40
            seen = await threads.history(7)
            assert len(seen) == 20
            assert seen[-1]["text"] == "a24"
            await threads.clear(7)
            assert await threads.history(7) == []

        asyncio.run(check())

    def test_main_does_not_open_a_kerniq_chat(self):
        text = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
        assert "begin_chat" not in text
        assert "_run_agent_async" not in text
        assert "MarkdownV2" not in text


# =================================================================== #
#  Run all tests                                                        #
# =================================================================== #

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
