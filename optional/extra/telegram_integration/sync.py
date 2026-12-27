"""Synchronization between Telegram conversations and Kerniq WebUI chat log.

This module handles:
- Detecting conversation deletion from WebUI
- Syncing task events to Telegram status messages
- Preventing duplicate message delivery
- Managing the single-conversation-per-account model
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("plugin.telegram_integration.sync")


# --------------------------------------------------------------------------- #
#  Conversation state synchronization                                       #
# --------------------------------------------------------------------------- _

class ConversationSyncManager:
    """Manages synchronization between Telegram and Kerniq WebUI conversations."""

    def __init__(self, storage, chat_log_instance=None):
        self._storage = storage
        self._chat_log = chat_log_instance
        self._valid_chat_ids: Optional[Set[str]] = None
        self._last_sync_time: float = 0
        self._sync_interval: int = 30  # seconds
        
        # Track which Telegram users have active runs
        self._active_tg_runs: Dict[int, str] = {}  # tg_user_id → run_id

    async def check_conversation_validity(self) -> None:
        """Check if stored conversations still exist in Kerniq."""
        now = time.monotonic()
        if now - self._last_sync_time < self._sync_interval:
            return
        
        try:
            # Get all valid chat IDs from ChatLog
            if self._chat_log is None:
                state_dir = Path("/tmp")  # Placeholder; should use real state_dir
                from ..persistence.chat_log import ChatLog
                self._chat_log = ChatLog(state_dir)
            
            chats = self._chat_log.list_chats()
            valid_ids = {str(c["id"]) for c in chats if c.get("id")}
            
            # Invalidate deleted conversations
            await self._storage.conv_state.invalidate_deleted(valid_ids)
            
            self._valid_chat_ids = valid_ids
            self._last_sync_time = now
            
        except Exception as exc:
            logger.error("Error checking conversation validity: %s", exc)

    async def get_valid_conversation(self, tg_user_id: int) -> Optional[str]:
        """Get the Kerniq chat ID for a Telegram user, if valid."""
        await self.check_conversation_validity()
        
        state = await self._storage.conv_state.get_state(tg_user_id)
        if not state or not state.get("kerniq_chat_id"):
            return None
        
        chat_id = str(state["kerniq_chat_id"])
        
        # Verify it still exists
        if self._valid_chat_ids and chat_id not in self._valid_chat_ids:
            logger.info(
                "Telegram conversation %s was deleted from WebUI. Clearing association.",
                chat_id,
            )
            await self._storage.conv_state.clear_conversation(tg_user_id)
            return None
        
        return chat_id

    async def create_new_conversation(self, tg_user_id: int) -> str:
        """Create a new Kerniq conversation for a Telegram user."""
        import uuid
        
        # Generate a unique chat ID with "Telegram" label
        chat_id = f"telegram_{tg_user_id}_{uuid.uuid4().hex[:8]}"
        
        # Create placeholder in ChatLog
        if self._chat_log is None:
            state_dir = Path("/tmp")  # Placeholder
            from ..persistence.chat_log import ChatLog
            self._chat_log = ChatLog(state_dir)
        
        try:
            temp_run_id = f"temp-{uuid.uuid4().hex[:8]}"
            self._chat_log.begin_chat(
                chat_id=chat_id,
                label="Telegram",
            )
            
            # Store the mapping
            await self._storage.conv_state.set_chat_id(tg_user_id, chat_id)
            
            logger.info("Created new Telegram conversation %s for user %d", chat_id, tg_user_id)
            return chat_id
            
        except Exception as exc:
            logger.error("Failed to create new conversation: %s", exc)
            raise

    async def delete_current_conversation(self, tg_user_id: int) -> bool:
        """Delete the current Telegram conversation from Kerniq."""
        state = await self._storage.conv_state.get_state(tg_user_id)
        if not state or not state.get("kerniq_chat_id"):
            return False
        
        chat_id = str(state["kerniq_chat_id"])
        
        # Delete from ChatLog
        if self._chat_log is None:
            state_dir = Path("/tmp")  # Placeholder
            from ..persistence.chat_log import ChatLog
            self._chat_log = ChatLog(state_dir)
        
        try:
            self._chat_log.forget(chat_id)
            
            # Clear local mapping
            await self._storage.conv_state.clear_conversation(tg_user_id)
            
            logger.info("Deleted Telegram conversation %s for user %d", chat_id, tg_user_id)
            return True
            
        except Exception as exc:
            logger.error("Failed to delete conversation: %s", exc)
            return False

    def register_active_run(self, tg_user_id: int, run_id: str) -> None:
        """Register an active task for a Telegram user."""
        self._active_tg_runs[tg_user_id] = run_id

    def unregister_active_run(self, tg_user_id: int) -> bool:
        """Unregister a completed/cancelled task. Returns True if it was active."""
        return self._active_tg_runs.pop(tg_user_id, None) is not None

    @property
    def has_active_run(self) -> Dict[int, str]:
        """Return copy of active runs dict."""
        return dict(self._active_tg_runs)


# --------------------------------------------------------------------------- #
#  Event forwarding to Telegram                                               #
# --------------------------------------------------------------------------- #

class TelegramEventForwarder:
    """Forwards Kerniq execution events to Telegram status messages."""

    def __init__(self, storage):
        self._storage = storage

    async def forward_status_update(
        self,
        tg_user_id: int,
        run_id: str,
        event_type: str,
        text: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Forward a status update to the Telegram user's active message.
        
        Returns True if the update was forwarded successfully.
        """
        try:
            # Get current state
            conv_state = await self._storage.conv_state.get_state(tg_user_id)
            
            # Find the bot instance for this user (would be passed separately in real impl)
            status_msg_id = await self._storage.conv_state.get_status_message(
                tg_user_id, run_id
            )
            
            if not conv_state or not conv_state.get("kerniq_chat_id"):
                return False
            
            # Format the update text based on event type
            formatted_text = self._format_event(event_type, text, details)
            
            if status_msg_id:
                # Try to edit existing message (saves messages in Telegram)
                # In real implementation, this would call bot.edit_message_text()
                logger.info(
                    "Would update Telegram message %d for run %s",
                    status_msg_id, run_id[:8],
                )
            else:
                # Create new status message
                logger.info(
                    "Would create new status message for run %s",
                    run_id[:8],
                )
            
            return True
            
        except Exception as exc:
            logger.error("Error forwarding event to Telegram: %s", exc)
            return False

    def _format_event(self, event_type: str, text: str, details: Optional[Dict] = None) -> str:
        """Format an event for Telegram display."""
        
        # Map event types to user-friendly labels
        type_map = {
            "status": "Status",
            "processing": "Processing",
            "thinking": "Thinking",
            "generating": "Generating",
            "tool": "Tool call",
            "tool_settled": "Tool completed",
            "assistant": "Response",
            "plan": "Plan update",
            "heartbeat": "Progress",
            "cleanup_think": "Cleanup",
        }
        
        label = type_map.get(event_type, event_type)
        
        lines = [f"*{label}*", f"{text}"]
        
        if details:
            for key, value in list(details.items())[:3]:  # Limit to 3 extra fields
                val_str = str(value)[:50]
                lines.append(f"  • {key}: {val_str}")
        
        return "\n".join(lines)

    async def forward_tool_event(
        self, tg_user_id: int, run_id: str, tool_name: str, status: str, summary: str = ""
    ) -> bool:
        """Forward a tool call event to Telegram."""
        
        # Only show successful or failed tools (not pending)
        if status in ("pending",):
            return False
        
        event_type = f"tool_{status}"
        text = f"Tool: {tool_name}"
        
        if summary:
            text += f"\n{summary[:100]}"
        
        return await self.forward_status_update(
            tg_user_id=tg_user_id,
            run_id=run_id,
            event_type=event_type,
            text=text,
        )

    async def forward_plan_event(
        self, tg_user_id: int, run_id: str, items: List[Dict], archive: Optional[List] = None
    ) -> bool:
        """Forward a plan update to Telegram."""
        
        if not items:
            return False
        
        open_items = [i for i in items if isinstance(i, dict) 
                      and str(i.get("status", "")) not in ("done", "skipped", "failed")]
        
        text = f"Plan: {len(open_items)} active items"
        
        # Show first 3 open items
        for item in open_items[:3]:
            if isinstance(item, dict):
                title = str(item.get("title", ""))
                status = str(item.get("status", "pending"))
                text += f"\n- [{status}] {title}"
        
        return await self.forward_status_update(
            tg_user_id=tg_user_id,
            run_id=run_id,
            event_type="plan",
            text=text,
        )


# --------------------------------------------------------------------------- #
#  Echo prevention                                                          #
# --------------------------------------------------------------------------- _

class EchoPrevention:
    """Prevents duplicate messages between Telegram and WebUI."""

    def __init__(self):
        self._seen_messages: Dict[str, Set[int]] = {}  # chat_id → {tg_user_ids}
        self._cleanup_interval: int = 300  # 5 minutes
        self._last_cleanup: float = 0

    def is_duplicate(self, chat_id: str, tg_user_id: int) -> bool:
        """Check if this message has already been forwarded to this Telegram user."""
        key = f"{chat_id}_{tg_user_id}"
        
        # Quick check first
        if key in self._seen_messages:
            return True
        
        # Clean up old entries periodically
        now = time.monotonic()
        if now - self._last_cleanup > self._cleanup_interval:
            self._cleanup_old_entries()
        
        # Mark as seen (would use TTL-based storage in production)
        if chat_id not in self._seen_messages:
            self._seen_messages[chat_id] = set()
        
        self._seen_messages[chat_id].add(tg_user_id)
        return False  # First time, not a duplicate

    def mark_delivered(self, chat_id: str, tg_user_ids: List[int]) -> None:
        """Mark that messages were delivered to specific Telegram users."""
        for uid in tg_user_ids:
            key = f"{chat_id}_{uid}"
            if key not in self._seen_messages:
                self._seen_messages[key] = set()

    def _cleanup_old_entries(self) -> None:
        """Clean up old message tracking entries."""
        # In production, use a TTL-based approach or periodic cleanup task
        to_remove = []
        for key in list(self._seen_messages.keys()):
            # Remove entries older than 1 hour (simplified)
            if len(key.split("_")) > 2:  # Has timestamp component
                to_remove.append(key)
        
        for key in to_remove:
            del self._seen_messages[key]
        
        self._last_cleanup = time.monotonic()
