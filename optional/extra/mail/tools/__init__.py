"""Mail tools. The model sees them. Passwords never leave the plugin."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from Kerniq.interfaces.tools import Tool, ToolResult


def engine():
    path = Path(__file__).resolve().parent.parent / "engine.py"
    name = "kerniq_mail_engine"
    cached = sys.modules.get(name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("mail engine is missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _result(tool, context, text, output=None, *, ok=True):
    return ToolResult(
        tool_call_id=getattr(context, "last_tool_call_id", "unknown"),
        tool_id=tool.tool_id,
        status="success" if ok else "error",
        success=ok,
        output=output if output is not None else text,
        human_readable=text,
        error=None if ok else "MAIL",
    )


class _MailTool(Tool):
    _risk = "low"
    _plan = True
    _auto = True
    _phrase = "mail calls"

    def __init__(self) -> None:
        self._include_in_plan = self._plan
        self.cfg_auto_accept = self._auto

    def plan_membership_default(self) -> bool:
        return self._plan

    @property
    def risk_level(self) -> str:
        return self._risk

    @property
    def category(self) -> str:
        return "mail"

    @property
    def display_phrase(self) -> str:
        return self._phrase

    def _account(self, arguments):
        return engine().resolve_account((arguments or {}).get("account"))

    def _run(self, arguments, context):
        raise NotImplementedError

    async def execute(self, arguments, context):
        import asyncio

        try:
            text, output = await asyncio.to_thread(self._run, arguments or {}, context)
        except Exception as exc:
            text = str(exc)
            try:
                mail = engine()
                for row in mail.load_accounts():
                    text = mail.scrub(text, row)
            except Exception:
                text = str(exc)
            return _result(self, context, text, {"error": text}, ok=False)
        return _result(self, context, text, output)


_ACCOUNT = {
    "type": "string",
    "description": "Mailbox address or id. Empty uses the only saved mailbox.",
}
_FOLDER = {
    "type": "string",
    "description": "Folder name. Empty is Inbox. spam, sent, trash, and drafts also match a folder of that kind.",
}
_UID = {"type": "string", "description": "Message uid from mail_list."}


class MailAccountsTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_accounts"

    @property
    def name(self) -> str:
        return "mail_accounts"

    @property
    def description(self) -> str:
        return "List signed-in mailboxes. No passwords. Use the address as account in the other mail tools."

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {}}

    def _run(self, arguments, context):
        rows = [engine().public_account(row) for row in engine().load_accounts()]
        if not rows:
            return "No mailboxes are saved. The user can sign in under Settings, Mail.", {"accounts": []}
        lines = ["Saved mailboxes:"]
        for row in rows:
            lines.append(f"- {row['email']} · {row['provider']}")
        return "\n".join(lines), {"accounts": rows}


class MailFoldersTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_folders"

    @property
    def name(self) -> str:
        return "mail_folders"

    @property
    def description(self) -> str:
        return "List folders in a mailbox and what each one is (inbox, sent, spam, trash, drafts)."

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {"account": _ACCOUNT}}

    def _run(self, arguments, context):
        account = self._account(arguments)
        rows = engine().list_folders(account)
        lines = [account.get("email") or ""]
        for row in rows:
            lines.append(f"{row['role']}: {row['name']}")
        return "\n".join(lines), {"account": engine().public_account(account), "folders": rows}


class MailStatusTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_status"

    @property
    def name(self) -> str:
        return "mail_status"

    @property
    def description(self) -> str:
        return "Mailbox state: how many messages and unread messages are in Inbox, Sent, Spam, Trash, Drafts, and the other folders."

    @property
    def input_schema(self) -> dict:
        return {"type": "object", "properties": {"account": _ACCOUNT}}

    def _run(self, arguments, context):
        account = self._account(arguments)
        data = engine().mailbox_status(account)
        return engine().format_status(data), data


class MailListTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_list"

    @property
    def name(self) -> str:
        return "mail_list"

    @property
    def description(self) -> str:
        return (
            "List recent messages: uid, sender, subject, date, read state, and size. Pass uid to mail_read. "
            "Does not mark mail as read. The model can adjust how many messages to list via the 'limit' parameter "
            "(default 20). Use 'date_range_days' to filter by time window — for example last 7 days (default), "
            "last 14 days, or omit entirely to scan all messages."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "limit": {"type": "integer", "description": "How many messages to return. Default 20. Range 1-500. Increase if you need more history."},
                "unread_only": {"type": "boolean", "description": "Only unread messages. Default false."},
                "query": {"type": "string", "description": "Filter by text in sender or subject. Optional."},
                "date_range_days": {"type": "integer", "description": "Look back N days from today to limit the scan. Default 7 (last week). Set null/omit for no date limit."},
            },
        }

    def _run(self, arguments, context):
        data = engine().list_messages(
            self._account(arguments),
            arguments.get("folder"),
            limit=int(arguments.get("limit") or 20),
            unread_only=engine().flag(arguments, "unread_only", False),
            query=str(arguments.get("query") or ""),
            date_range_days=int(arguments["date_range_days"]) if arguments.get("date_range_days") is not None else None,
        )
        return engine().format_list(data), data


class MailSearchTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_search"

    @property
    def name(self) -> str:
        return "mail_search"

    @property
    def description(self) -> str:
        return (
            "Search the mailbox for messages matching a text query. Searches across subject and body content. "
            "Use 'max_results' to control how many matches are returned (default 50, max 300). "
            "Use 'date_range_days' to limit the search window — for example last 7 days (default) or last 30 days."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": {"type": "string", "description": "Folder to search. Empty or omit for Inbox. You can also specify 'sent', 'spam', 'trash', etc."},
                "query": {"type": "string", "description": "Text to search for in message subject and body. Required."},
                "max_results": {"type": "integer", "description": "Maximum number of matching messages to return. Default 50, max 300. Increase if you need more results."},
                "date_range_days": {"type": "integer", "description": "Look back N days from today to limit the search window. Default 7 (last week). Set null/omit for no date limit."},
            },
            "required": ["query"],
        }

    def _run(self, arguments, context):
        account = self._account(arguments)
        query = str(arguments.get("query") or "").strip()
        if not query:
            return "Search query cannot be empty.", {"error": "Empty query"}
        data = engine().search_inbox(
            account,
            arguments.get("folder"),
            query=query,
            max_results=int(arguments.get("max_results", 50)),
            date_range_days=int(arguments["date_range_days"]) if arguments.get("date_range_days") is not None else None,
        )
        return engine().format_search(data), data


class MailReadTool(_MailTool):
    @property
    def tool_id(self) -> str:
        return "mail_read"

    @property
    def name(self) -> str:
        return "mail_read"

    @property
    def description(self) -> str:
        return (
            "Read one message. By default every part is included: sender address, display name, "
            "subject, body, attachment names and sizes, time, and the other headers. "
            "Pass sender, name, subject, body, attachments, time, or details as false to leave that part out. "
            "Does not mark the message read unless mark_seen is true."
        )

    @property
    def input_schema(self) -> dict:
        switch = {"type": "boolean", "description": "Include this part. Default true."}
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "sender": switch,
                "name": dict(switch, description="Include the sender's display name. Default true."),
                "subject": switch,
                "body": dict(switch, description="Include the message text. Default true."),
                "attachments": dict(switch, description="Include file names, types, and sizes, not the file bytes. Default true."),
                "time": dict(switch, description="Include the date. Default true."),
                "details": dict(switch, description="Include To, Cc, flags, size, and ids. Default true."),
                "mark_seen": {"type": "boolean", "description": "Mark the message read. Default false."},
            },
            "required": ["uid"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.read_message(
            self._account(arguments),
            arguments.get("folder"),
            arguments.get("uid"),
            fields=arguments,
            mark_seen=mail.flag(arguments, "mark_seen", False),
        )
        return mail.format_message(data), data


class MailSendTool(_MailTool):
    _risk = "high"
    _plan = False
    _auto = False
    _phrase = "letters"

    @property
    def tool_id(self) -> str:
        return "mail_send"

    @property
    def name(self) -> str:
        return "mail_send"

    @property
    def description(self) -> str:
        return (
            "Send a new letter, or save a draft when draft is true. "
            "Do not use this to forward an existing letter: pasting the body loses the original "
            "and can copy HTML garbage. Use mail_forward for that. "
            "files are paths inside the workspace, attachments, or downloads. "
            "reply_uid sets In-Reply-To when answering a letter, which is not a forward. "
            "The From address is the mailbox address. Do not invent a sender name."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "to": {"type": "string", "description": "Recipients, separated by commas."},
                "cc": {"type": "string"},
                "bcc": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Files to attach."},
                "reply_uid": {"type": "string", "description": "Reply to this message uid."},
                "reply_folder": _FOLDER,
                "draft": {"type": "boolean", "description": "Save in Drafts instead of sending. Default false."},
            },
            "required": ["subject", "body"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.send_message(self._account(arguments), mail.workspace_dir(context), arguments)
        if data.get("draft"):
            text = f"Draft saved in {data.get('folder')}."
        else:
            text = "Sent to " + ", ".join(data.get("to") or []) + "."
            if data.get("subject"):
                text += " Subject: " + data["subject"]
        return text, data


class MailForwardTool(_MailTool):
    _risk = "high"
    _plan = False
    _auto = False
    _phrase = "letters"

    @property
    def tool_id(self) -> str:
        return "mail_forward"

    @property
    def name(self) -> str:
        return "mail_forward"

    @property
    def description(self) -> str:
        return (
            "Forward an existing message as a real forward, not as a newly typed letter. "
            "The original is attached and quoted with its real From, Date, Subject, and text. "
            "HTML is decoded. Pass body to add your own text above the letter, and subject to replace "
            "the default Fwd: subject. files adds extra files. include_attachments keeps the original "
            "files. The sender is the mailbox address, never a name stored in Kerniq."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "to": {"type": "string", "description": "Recipients, separated by commas."},
                "cc": {"type": "string"},
                "bcc": {"type": "string"},
                "subject": {"type": "string", "description": "Empty keeps Fwd: and the original subject."},
                "body": {"type": "string", "description": "Text added above the forwarded letter. Empty sends the letter as it is."},
                "include_attachments": {"type": "boolean", "description": "Also attach the original files. Default true. The original letter is always attached."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Extra files from the workspace, attachments, or downloads."},
            },
            "required": ["uid", "to"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.forward_message(self._account(arguments), mail.workspace_dir(context), arguments)
        text = "Forwarded to " + ", ".join(data.get("to") or []) + "."
        if data.get("subject"):
            text += " Subject: " + data["subject"]
        return text, data


class MailDownloadTool(_MailTool):
    _risk = "medium"
    _plan = False
    _auto = False
    _phrase = "files"

    @property
    def tool_id(self) -> str:
        return "mail_download"

    @property
    def name(self) -> str:
        return "mail_download"

    @property
    def description(self) -> str:
        return "Save attachments from a message into the downloads folder. names can be a filename, an index, or empty for every file."

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "names": {"type": "string", "description": "Filename or index. Empty downloads every attachment."},
            },
            "required": ["uid"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.download_attachments(
            self._account(arguments),
            mail.workspace_dir(context),
            arguments.get("folder"),
            arguments.get("uid"),
            arguments.get("names") or arguments.get("name"),
        )
        lines = ["Saved:"]
        for row in data.get("files") or []:
            lines.append(f"- {row['filename']} · {row['size']} B · {row['path']}")
        return "\n".join(lines), data


class MailMoveTool(_MailTool):
    _risk = "medium"
    _plan = False
    _auto = False

    @property
    def tool_id(self) -> str:
        return "mail_move"

    @property
    def name(self) -> str:
        return "mail_move"

    @property
    def description(self) -> str:
        return "Move a message into another folder. Pass copy true to leave the original where it is."

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "target": {"type": "string", "description": "Destination folder name, or sent, spam, trash, drafts, archive."},
                "copy": {"type": "boolean", "description": "Copy instead of move. Default false."},
            },
            "required": ["uid", "target"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.move_message(
            self._account(arguments),
            arguments.get("folder"),
            arguments.get("uid"),
            arguments.get("target"),
            copy=mail.flag(arguments, "copy", False),
        )
        verb = "Copied" if data.get("copied") else "Moved"
        return f"{verb} uid {data.get('uid')} from {data.get('folder')} to {data.get('target')}.", data


class MailDeleteTool(_MailTool):
    _risk = "high"
    _plan = False
    _auto = False

    @property
    def tool_id(self) -> str:
        return "mail_delete"

    @property
    def name(self) -> str:
        return "mail_delete"

    @property
    def description(self) -> str:
        return "Move a message to trash. Pass purge true to delete it permanently."

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "purge": {"type": "boolean", "description": "Delete permanently. Default false, which moves it to trash."},
            },
            "required": ["uid"],
        }

    def _run(self, arguments, context):
        mail = engine()
        data = mail.delete_message(
            self._account(arguments),
            arguments.get("folder"),
            arguments.get("uid"),
            purge=mail.flag(arguments, "purge", False),
        )
        if data.get("deleted"):
            return f"Deleted uid {data.get('uid')} from {data.get('folder')}.", data
        return f"Moved uid {data.get('uid')} to {data.get('target')}.", data


class MailMarkTool(_MailTool):
    _risk = "medium"
    _plan = False
    _auto = False

    @property
    def tool_id(self) -> str:
        return "mail_mark"

    @property
    def name(self) -> str:
        return "mail_mark"

    @property
    def description(self) -> str:
        return "Change the read state or the flag on one message. Pass seen and flagged as true or false."

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "account": _ACCOUNT,
                "folder": _FOLDER,
                "uid": _UID,
                "seen": {"type": "boolean", "description": "true marks read, false marks unread."},
                "flagged": {"type": "boolean", "description": "true adds a flag, false removes it."},
            },
            "required": ["uid"],
        }

    def _run(self, arguments, context):
        mail = engine()
        seen = arguments.get("seen") if "seen" in (arguments or {}) else None
        flagged = arguments.get("flagged") if "flagged" in (arguments or {}) else None
        if isinstance(seen, str):
            seen = mail.flag(arguments, "seen", True)
        if isinstance(flagged, str):
            flagged = mail.flag(arguments, "flagged", True)
        data = mail.mark_message(
            self._account(arguments), arguments.get("folder"), arguments.get("uid"), seen=seen, flagged=flagged,
        )
        return f"Updated uid {data.get('uid')} in {data.get('folder')}.", data


def create_tools(plugin):
    return [
        MailAccountsTool(),
        MailFoldersTool(),
        MailStatusTool(),
        MailListTool(),
        MailSearchTool(),
        MailReadTool(),
        MailSendTool(),
        MailForwardTool(),
        MailDownloadTool(),
        MailMoveTool(),
        MailDeleteTool(),
        MailMarkTool(),
    ]
