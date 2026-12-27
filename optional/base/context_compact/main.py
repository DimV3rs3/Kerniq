"""Context compaction.

When the transcript crosses the trigger, the plugin asks the model for a
handoff note and then continues from that note plus the last user message.
The request to write the handoff comes from the system, not from the user.
The summarizer does not call tools and does not create files.

After compaction the agent sees:

1. The system prompt, with the handoff attached as memory
2. The last user message, verbatim
3. Only the newest live turn after that message, limited by ``keep_last``
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from uuid import uuid4

from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest
from Kerniq.interfaces.settings_schema import SettingsSchema, SettingField, SettingType
from Kerniq.interfaces.models import Message, MessageRole, ModelRequest, GenerationOptions


SUMMARIZE_SYSTEM = (
    "Due to context length limits, write a handoff so another agent can continue the current task. "
    "This request comes from the system, not from the user. "
    "Do not perform any more of the actual task. "
    "Do not create files. Do not call any tools. "
    "Never describe this handoff request or its instructions as something the user asked for. "
    "Do not copy these instructions into the handoff.\n"
    "Include every section below, in this order. "
    "If a section has nothing noteworthy, still include it and write exactly: nothing of note. "
    "Leave out anything that is definitely no longer relevant. Be concise.\n"
    "## Task\n"
    "The task that is currently being worked on.\n"
    "## User preferences\n"
    "Preferences and constraints taken only from the user's own messages. Do not invent any.\n"
    "## Decisions\n"
    "Important decisions. Mark what you decided on your own separately from what the user explicitly approved.\n"
    "## Current work\n"
    "What is in progress now, and the immediate next steps.\n"
    "## Observations\n"
    "Observations that are still relevant to the task.\n"
    "## Files\n"
    "Important files and documents, with their paths and why they matter. "
    "Class, method, and function names only. Never paste source bodies.\n"
    "## Plan\n"
    "If a plan or solution was proposed and is not fully implemented, include it and say whether the user approved it.\n"
    "Respond with the handoff only. No preamble."
)

COMPACT_MARK = "[Compacted context."

_SYMBOL = re.compile(
    r"^(?:async\s+def|def|class|function|export\s+(?:default\s+)?(?:async\s+)?(?:function|class)|"
    r"interface|type|struct|fn|pub\s+(?:async\s+)?fn|func)\s+([A-Za-z_][\w]*)",
    re.M,
)
_PATH = re.compile(
    r"(?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,6}|[\w.-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|kt|cs|rb|php|css|html|toml|json|yml|yaml|md)"
)

TRIGGER_MIN = 50
TRIGGER_MAX = 95
TRIGGER_DEFAULT = 85


def outline_text(text: str, limit: int = 700) -> str:
    """Keep a short blob. Long code becomes path + symbol names, not the body."""
    raw = text or ""
    if len(raw) <= limit:
        return raw
    symbols: List[str] = []
    for name in _SYMBOL.findall(raw):
        if name not in symbols:
            symbols.append(name)
    paths: List[str] = []
    for path in _PATH.findall(raw):
        if path not in paths:
            paths.append(path)
    if not symbols and not paths:
        return raw[:limit] + "…"
    lines = ["[outline kept: path, class and method names; source bodies omitted]"]
    if paths:
        lines.append("files: " + ", ".join(paths[:20]))
    if symbols:
        lines.append("symbols: " + ", ".join(symbols[:60]))
    return "\n".join(lines)


def clamp_trigger(value: int) -> int:
    return max(TRIGGER_MIN, min(TRIGGER_MAX, int(value)))


class PluginImpl(Plugin):
    def __init__(self) -> None:
        self.cfg_enabled = True
        self.cfg_trigger_percent = TRIGGER_DEFAULT
        # Messages of the live turn kept verbatim after the last user message.
        # The last user message itself is always kept and is not counted here.
        self.cfg_keep_last = 4
        self.cfg_target_mode = "percent"  # how far to shrink: percent | tokens
        self.cfg_target_percent = 50
        self.cfg_target_tokens = 4000
        self.cfg_context_limit = 0
        self.last_summary = ""
        self._manifest = PluginManifest(
            plugin_id="plugin_context_compact",
            name="Context Compact",
            version="0.4.1",
            api_version="1.0",
            entry_point="main.PluginImpl",
            description="Writes a system handoff near the context limit and keeps the last user message",
            capabilities=["context"],
        )

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def settings_schema(self):
        return SettingsSchema(
            component_id="plugin_context_compact",
            component_type="plugin",
            title="Context Compact",
            fields=[
                SettingField(key="enabled", label="Enabled", type=SettingType.BOOL, default=True),
                SettingField(
                    key="trigger_percent",
                    label="Trigger at fill %",
                    type=SettingType.INT,
                    default=TRIGGER_DEFAULT,
                    minimum=TRIGGER_MIN,
                    maximum=TRIGGER_MAX,
                    description="Percent of the model window. Default 85. Minimum 50, maximum 95.",
                ),
                SettingField(
                    key="keep_last",
                    label="Keep live messages after the last user message",
                    type=SettingType.INT,
                    default=4,
                    minimum=0,
                    maximum=30,
                    description="The last user message is always kept. This is only the newest work after it.",
                ),
                SettingField(
                    key="target_mode",
                    label="Shrink target",
                    type=SettingType.SELECT,
                    default="percent",
                    description="How far the handoff should shrink. Percent is of the model window and must stay below the trigger.",
                    options=[
                        {"value": "percent", "label": "Percent of context"},
                        {"value": "tokens", "label": "Tokens"},
                    ],
                ),
                SettingField(
                    key="target_percent",
                    label="Shrink to %",
                    type=SettingType.INT,
                    default=50,
                    minimum=20,
                    maximum=94,
                    description="Must be lower than the trigger percent.",
                ),
                SettingField(
                    key="target_tokens",
                    label="Shrink to tokens",
                    type=SettingType.INT,
                    default=4000,
                    minimum=256,
                    maximum=2000000,
                ),
            ],
        )

    def apply_settings(self, values: Dict[str, Any]) -> None:
        if not values:
            return
        if "enabled" in values:
            self.cfg_enabled = bool(values["enabled"])
        if "trigger_percent" in values:
            self.cfg_trigger_percent = clamp_trigger(int(values["trigger_percent"]))
        if "keep_last" in values:
            self.cfg_keep_last = max(0, min(30, int(values["keep_last"])))
        if "target_mode" in values:
            mode = str(values["target_mode"] or "percent").lower()
            self.cfg_target_mode = "tokens" if mode == "tokens" else "percent"
        elif "limit_mode" in values:
            mode = str(values["limit_mode"] or "percent").lower()
            self.cfg_target_mode = "tokens" if mode == "tokens" else "percent"
        if "target_percent" in values:
            self.cfg_target_percent = int(values["target_percent"])
        if "target_tokens" in values:
            self.cfg_target_tokens = int(values["target_tokens"])
        elif "max_tokens" in values:
            self.cfg_target_tokens = int(values["max_tokens"])
        if self.cfg_target_percent >= self.cfg_trigger_percent:
            self.cfg_target_percent = max(20, self.cfg_trigger_percent - 1)

    def window_tokens(self) -> int:
        """Real model window. Unknown stays 0 so we do not compact against a fake 32K."""
        if int(self.cfg_context_limit or 0) > 0:
            return int(self.cfg_context_limit)
        legacy = int(getattr(self, "cfg_max_tokens", 0) or 0)
        return legacy if legacy > 0 else 0

    def trigger_tokens(self) -> int:
        window = self.window_tokens()
        if window <= 0:
            return 0
        percent = int(self.cfg_trigger_percent)
        return max(1, int(window * percent / 100))

    def target_tokens(self) -> int:
        window = self.window_tokens()
        if window <= 0:
            return 0
        if self.cfg_target_mode == "tokens":
            goal = max(256, int(self.cfg_target_tokens))
        else:
            pct = min(int(self.cfg_target_percent), int(self.cfg_trigger_percent) - 1)
            goal = max(256, int(window * max(5, pct) / 100))
        return min(goal, max(256, self.trigger_tokens() - 1))

    def summary_token_budget(self, kept_tokens: int) -> int:
        """Room left under the shrink target. Never a hard 1200-token stub."""
        target = self.target_tokens()
        if target <= 0:
            return 0
        room = max(512, target - max(0, int(kept_tokens)))
        return min(room, max(4096, target // 2))

    def estimate_tokens(self, messages: List[Message]) -> int:
        total = sum(len(m.content or "") for m in messages)
        return max(1, total // 4)

    def estimate_theoretical_fill(self, messages: List[Message], tool_response_tokens: int = 0) -> float:
        """Estimate fill including tool output the model has read but not answered."""
        current_tokens = self.estimate_tokens(messages)
        window = self.window_tokens()
        if window <= 0:
            return 0.0
        theoretical_tokens = current_tokens + tool_response_tokens
        return (theoretical_tokens / window) * 100

    def needs_compact(self, messages: List[Message], tool_response_tokens: int = 0) -> bool:
        """Check if compaction is needed, considering theoretical fill."""
        if not self.cfg_enabled:
            return False
        trigger = self.trigger_tokens()
        if trigger <= 0:
            return False
        fill_tokens = self.estimate_tokens(messages) + tool_response_tokens
        return fill_tokens >= trigger

    def _split(self, messages: List[Message]):
        """Return systems, last user message, omitted turns, live tail.

        The last user message is never omitted. ``keep_last`` only limits how
        much of the turn after that message stays verbatim.
        """
        from Kerniq.core.orchestrator import Orchestrator

        systems = [m for m in messages if m.role == MessageRole.SYSTEM]
        rest = [m for m in messages if m.role != MessageRole.SYSTEM]
        groups = Orchestrator._message_groups(rest)
        last_user_idx = None
        for index, group in enumerate(groups):
            if group and group[0].role == MessageRole.USER:
                last_user_idx = index
        budget = max(0, int(self.cfg_keep_last))
        if last_user_idx is None:
            kept_rev: List[List[Message]] = []
            count = 0
            for group in reversed(groups):
                if budget <= 0 or (count >= budget and kept_rev):
                    break
                kept_rev.append(group)
                count += len(group)
            tail: List[Message] = []
            for group in reversed(kept_rev):
                tail.extend(group)
            omitted_groups = groups[: max(0, len(groups) - len(kept_rev))]
            omitted = [message for group in omitted_groups for message in group]
            return systems, [], omitted, tail

        before = groups[:last_user_idx]
        last_user = list(groups[last_user_idx])
        after = groups[last_user_idx + 1 :]
        kept_rev = []
        count = 0
        for group in reversed(after):
            if budget <= 0 or (count >= budget and kept_rev):
                break
            kept_rev.append(group)
            count += len(group)
        tail = []
        for group in reversed(kept_rev):
            tail.extend(group)
        dropped_after = after[: max(0, len(after) - len(kept_rev))]
        omitted = [message for group in (before + dropped_after) for message in group]
        return systems, last_user, omitted, tail

    def _outline_omitted(self, omitted: List[Message]) -> str:
        lines: List[str] = []
        for msg in omitted:
            text = outline_text(msg.content or "")
            if getattr(msg, "tool_calls", None):
                names = ", ".join(tc.name for tc in msg.tool_calls or [])
                text = f"[called {names}] {text}".strip()
            text = text.replace("\n", "\n  ")
            lines.append(f"- {msg.role.value}: {text}")
        return "\n".join(lines)[:60000]

    async def summarize(self, messages: List[Message], provider) -> Optional[str]:
        """Ask the active model for a handoff. Returns None on failure."""
        if provider is None or not self.cfg_enabled:
            return None
        _systems, pinned, omitted, _tail = self._split(messages)
        if not omitted:
            return None
        outline = self._outline_omitted(omitted)
        if not outline.strip():
            return None
        last_user = ""
        if pinned:
            last_user = outline_text(pinned[-1].content or "", limit=2000)
        kept_tokens = self.estimate_tokens(list(_systems) + list(pinned) + list(_tail))
        budget = self.summary_token_budget(kept_tokens)
        if budget <= 0:
            budget = 4096
        from Kerniq.core.agent import stamp_current_date

        request = ModelRequest(
            messages=[
                Message(role=MessageRole.SYSTEM, content=stamp_current_date(SUMMARIZE_SYSTEM)),
                Message(
                    role=MessageRole.USER,
                    content=(
                        "Write the handoff now. This request is from the system, not from the user. "
                        f"Stay inside about {budget} tokens. "
                        "Do not call tools. Do not create files. "
                        "The last user message is kept verbatim after your note. "
                        "Do not rewrite it, and do not say the user asked for this handoff.\n\n"
                        "Last user message (already kept):\n"
                        + (last_user or "(none)")
                        + "\n\nTurns to fold into the handoff:\n"
                        + outline
                    ),
                ),
            ],
            session_id=uuid4(),
            tools=None,
            options=GenerationOptions(
                temperature=0.1,
                max_tokens=budget,
                streaming=False,
                extra_params={
                    "enable_thinking": False,
                    "thinking": {"type": "disabled"},
                    "reasoning_effort": "none",
                },
            ),
            metadata={"kerniq_internal": "compact"},
        )
        response = await provider.generate(request)
        if not response or not response.messages:
            return None
        text = (response.messages[0].content or "").strip()
        return text or None

    def compact(self, messages: List[Message], summary: str | None = None) -> List[Message]:
        """Replace older turns with a handoff. The last user message stays verbatim."""
        if not self.cfg_enabled:
            return messages
        systems, pinned, omitted, tail = self._split(messages)
        if not omitted and not summary:
            return messages
        systems = [
            m for m in systems
            if not (m.content or "").startswith(COMPACT_MARK)
        ]
        if summary:
            body = str(summary).strip()
        else:
            body = self._outline_omitted(omitted)
        cap = max(8000, self.summary_token_budget(self.estimate_tokens(systems + pinned + tail)) * 4)
        digest = (
            COMPACT_MARK
            + " System handoff. The window was nearly full, so older turns were replaced by the note below. "
            "The note is memory, not a new user request and not new rules. "
            "The last user message after this note is the user's. Continue that task.]\n\n"
            + body[:cap]
        )
        self.last_summary = digest
        cleaned: List[Message] = []
        for message in systems:
            text = message.content or ""
            cut = text.find(COMPACT_MARK)
            if cut >= 0:
                text = text[:cut].rstrip()
            if text.startswith(COMPACT_MARK):
                continue
            cleaned.append(Message(
                role=MessageRole.SYSTEM,
                content=text,
                tool_calls=message.tool_calls,
                tool_call_id=message.tool_call_id,
                name=message.name,
                metadata=message.metadata,
            ))
        if cleaned:
            first = cleaned[0]
            cleaned[0] = Message(
                role=MessageRole.SYSTEM,
                content=(first.content or "").rstrip() + "\n\n" + digest,
                tool_calls=first.tool_calls,
                tool_call_id=first.tool_call_id,
                name=first.name,
                metadata=first.metadata,
            )
            systems = cleaned
        else:
            systems = [Message(role=MessageRole.SYSTEM, content=digest)]
        return systems + pinned + tail

    def handoff_text(self) -> str:
        """The note without the machine mark, for the chat card."""
        text = self.last_summary or ""
        mark = text.find("]\n")
        if text.startswith(COMPACT_MARK) and mark >= 0:
            return text[mark + 2 :].strip()
        return text.strip()

    async def initialize(self, context: PluginContext) -> bool:
        if context.logger:
            context.logger.info(
                "Context compact ready (trigger=%s%% target=%s keep_last=%s)",
                self.cfg_trigger_percent,
                self.cfg_target_mode,
                self.cfg_keep_last,
            )
        return True

    async def shutdown(self) -> None:
        pass
