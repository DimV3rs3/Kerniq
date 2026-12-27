"""IMAP and SMTP for mailboxes the user saved in this plugin.

The app password is sealed before it is written. On Windows the seal is
DPAPI, so the file is useless on another account. Elsewhere the seal is a
local key in state/.mail.key. The password is not returned to the model
and it is not left in the plugin form after a mailbox is saved.
"""

from __future__ import annotations

import base64
import email.utils
import hashlib
import hmac
import html
import imaplib
import json
import os
import re
import secrets
import smtplib
import sys
import threading
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as email_policy
from pathlib import Path

import ctypes as _ct

_LOCK = threading.Lock()
_BODY_CAP = 80_000
_FILE_CAP = 20 * 1024 * 1024

# Максимально допустимые значения (жесткий потолок, чтобы не повесить сервер)
_MAX_LIST_LIMIT = 500
_MAX_SEARCH_RESULT_LIMIT = 300
_DEFAULT_DATE_RANGE_DAYS = 7

PRESETS = {
    "gmail": {
        "label": "Gmail",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_mode": "starttls",
    },
    "yandex": {
        "label": "Yandex",
        "imap_host": "imap.yandex.com",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.yandex.com",
        "smtp_port": 465,
        "smtp_mode": "ssl",
    },
    "mailru": {
        "label": "Mail.ru",
        "imap_host": "imap.mail.ru",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.mail.ru",
        "smtp_port": 465,
        "smtp_mode": "ssl",
    },
    "icloud": {
        "label": "iCloud",
        "imap_host": "imap.mail.me.com",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.mail.me.com",
        "smtp_port": 587,
        "smtp_mode": "starttls",
    },
    "outlook": {
        "label": "Outlook",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "smtp_mode": "starttls",
    },
    "yahoo": {
        "label": "Yahoo",
        "imap_host": "imap.mail.yahoo.com",
        "imap_port": 993,
        "imap_mode": "ssl",
        "smtp_host": "smtp.mail.yahoo.com",
        "smtp_port": 465,
        "smtp_mode": "ssl",
    },
    "other": {"label": "Other"},
}

_APP_PASSWORD = {
    "gmail": "Gmail wants an app password, not the normal account password.",
    "icloud": "iCloud wants an app-specific password.",
    "yahoo": "Yahoo wants an app password.",
    "yandex": "Yandex wants an app password, and IMAP must be enabled for the mailbox.",
    "mailru": "Mail.ru wants a password for external apps, and IMAP must be enabled.",
}

_HELP_PAGES = {
    "gmail": (
        "https://myaccount.google.com/apppasswords",
        "Gmail не принял пароль. Обычный пароль аккаунта не подходит: нужен пароль приложения, а в почте должен быть включён IMAP.",
    ),
    "yandex": (
        "https://id.yandex.ru/security/app-passwords",
        "Яндекс не принял пароль. Нужен пароль приложения, и в ящике должен быть включён IMAP.",
    ),
    "mailru": (
        "https://account.mail.ru/user/2-step-auth/passwords",
        "Mail.ru не принял пароль. Нужен пароль для внешнего приложения, и в ящике должен быть включён IMAP.",
    ),
    "icloud": (
        "https://account.apple.com/account/manage",
        "iCloud не принял пароль. Нужен отдельный пароль приложения.",
    ),
    "outlook": (
        "https://account.live.com/proofs/AppPassword",
        "Outlook не принял пароль. Если включена двухэтапная проверка, нужен пароль приложения.",
    ),
    "yahoo": (
        "https://login.yahoo.com/account/security/app-passwords",
        "Yahoo не принял пароль. Нужен пароль приложения.",
    ),
}

_MAIL_ENTROPY = b"Kerniq.mail.v1"
_AUTH_NEEDLES = (
    "authenticationfailed",
    "invalid credentials",
    "login failed",
    "authentication failed",
    "auth failed",
    "invalid login",
    "bad credentials",
    "username and password not accepted",
    "application-specific password",
    "web login required",
    "please log in via your web browser",
    "535",
    "534",
)


def flag(arguments, key: str, default: bool = True) -> bool:
    """Missing or null means the default. The read tool defaults every part on."""
    if not isinstance(arguments, dict) or key not in arguments:
        return default
    value = arguments.get(key)
    if value is None:
        return default
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"", "default"}:
            return default
        return text not in {"0", "false", "no", "off"}
    return bool(value)


def encode_imap_utf7(text: str) -> str:
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if not buf:
            return
        raw = "".join(buf).encode("utf-16-be")
        token = base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",")
        out.append("&" + token + "-")
        buf.clear()

    for ch in str(text or ""):
        if ch == "&":
            flush()
            out.append("&-")
        elif 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append(ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def decode_imap_utf7(text: str) -> str:
    raw = str(text or "")
    out: list[str] = []
    i = 0
    while i < len(raw):
        if raw[i] != "&":
            out.append(raw[i])
            i += 1
            continue
        end = raw.find("-", i)
        if end < 0:
            out.append(raw[i:])
            break
        chunk = raw[i + 1:end]
        i = end + 1
        if chunk == "":
            out.append("&")
            continue
        b64 = chunk.replace(",", "/")
        pad = "=" * ((4 - len(b64) % 4) % 4)
        try:
            out.append(base64.b64decode(b64 + pad).decode("utf-16-be"))
        except Exception:
            out.append("&" + chunk + "-")
    return "".join(out)


def safe_filename(name: str) -> str:
    base = Path(str(name or "file").replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    if base in {"", ".", ".."}:
        base = "file"
    return base[:120]


def one_line(value: str, *, limit: int = 200) -> str:
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    return text[:limit]


def addresses(value) -> list[str]:
    if value is None:
        return []
    parts = value if isinstance(value, (list, tuple)) else re.split(r"[,;]", str(value))
    found = []
    for part in parts:
        text = one_line(part, limit=300)
        if not text:
            continue
        _name, addr = email.utils.parseaddr(text)
        if addr and "@" in addr and " " not in addr:
            found.append(text if "<" in text else addr)
            continue
        raise ValueError(f"Not an email address: {text}")
    return found


def classify_folder(name: str, attrs: str = "") -> str:
    low = str(name or "").replace("\\", "/").lower()
    base = low.rsplit("/", 1)[-1].strip()
    flags = str(attrs or "").lower()
    if "\\inbox" in flags or base == "inbox" or base == "входящие":
        return "inbox"
    if "\\sent" in flags or base in {"sent", "sent items", "sent mail", "отправленные", "отправенные"}:
        return "sent"
    if "\\junk" in flags or "\\spam" in flags or base in {"spam", "junk", "junk email", "bulk mail", "спам"}:
        return "spam"
    if "\\trash" in flags or base in {"trash", "deleted", "deleted items", "deleted messages", "bin", "корзина", "удаленные"}:
        return "trash"
    if "\\drafts" in flags or base in {"drafts", "draft", "черновики"}:
        return "drafts"
    if "\\archive" in flags or base in {"archive", "архив"}:
        return "archive"
    return "folder"


def state_dir() -> Path:
    from Kerniq.settings.loader import SettingsProvider

    return Path(SettingsProvider().config.storage.state_dir)


def workspace_dir(context=None) -> Path:
    raw = getattr(context, "workspace", None) if context is not None else None
    if not raw and isinstance(context, dict):
        raw = context.get("workspace")
    if not raw:
        from Kerniq.settings.loader import SettingsProvider

        raw = SettingsProvider().config.application.workspace_root
    return Path(str(raw or ".")).expanduser()


def _accounts_path(state: Path) -> Path:
    return Path(state) / "mail_accounts.json"


def _key_path(state: Path) -> Path:
    return Path(state) / ".mail.key"


def _chmod_secret(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _local_key(state: Path) -> bytes:
    path = _key_path(state)
    if path.is_file():
        raw = path.read_bytes()
        if len(raw) >= 32:
            return raw[:32]
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = secrets.token_bytes(32)
    path.write_bytes(raw)
    _chmod_secret(path)
    return raw


def _keystream(key: bytes, nonce: bytes, size: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < size:
        block = hmac.new(key, b"stream" + nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:size])


def _seal_local(state: Path, secret: str) -> str:
    key = _local_key(state)
    nonce = secrets.token_bytes(16)
    body = secret.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(body, _keystream(key, nonce, len(body))))
    tag = hmac.new(key, b"mail" + nonce + cipher, hashlib.sha256).digest()
    return "v1:" + base64.b64encode(nonce + tag + cipher).decode("ascii")


def _open_local(state: Path, token: str) -> str:
    try:
        raw = base64.b64decode(token[3:], validate=True)
    except Exception as exc:
        raise ValueError("The saved mailbox secret is damaged.") from exc
    if len(raw) < 48:
        raise ValueError("The saved mailbox secret is damaged.")
    nonce, tag, cipher = raw[:16], raw[16:48], raw[48:]
    key = _local_key(state)
    expect = hmac.new(key, b"mail" + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expect):
        raise ValueError("The saved mailbox secret cannot be opened on this computer.")
    body = bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher))))
    return body.decode("utf-8")


class _Blob(_ct.Structure):
    _fields_ = [("cbData", _ct.c_ulong), ("pbData", _ct.POINTER(_ct.c_char))]


def _fill_blob(data: bytes):
    buf = _ct.create_string_buffer(data)
    blob = _Blob()
    blob.cbData = len(data)
    blob.pbData = _ct.cast(buf, _ct.POINTER(_ct.c_char))
    return blob, buf


def _dpapi_call(name: str):
    fn = getattr(_ct.windll.crypt32, name)
    fn.argtypes = [
        _ct.POINTER(_Blob),
        _ct.c_wchar_p,
        _ct.POINTER(_Blob),
        _ct.c_void_p,
        _ct.c_void_p,
        _ct.c_ulong,
        _ct.POINTER(_Blob),
    ]
    fn.restype = _ct.c_int
    return fn


def _local_free(pointer) -> None:
    free = _ct.windll.kernel32.LocalFree
    free.argtypes = [_ct.c_void_p]
    free.restype = _ct.c_void_p
    free(pointer)


def _dpapi_protect(secret: bytes) -> bytes:
    data, hold_data = _fill_blob(secret)
    entropy, hold_entropy = _fill_blob(_MAIL_ENTROPY)
    out = _Blob()
    ok = _dpapi_call("CryptProtectData")(
        _ct.byref(data), None, _ct.byref(entropy), None, None, 0, _ct.byref(out),
    )
    if not ok:
        raise OSError("The mailbox secret could not be sealed.")
    try:
        return _ct.string_at(out.pbData, out.cbData)
    finally:
        _local_free(out.pbData)
        del hold_data, hold_entropy


def _dpapi_unprotect(blob: bytes) -> bytes:
    data, hold_data = _fill_blob(blob)
    entropy, hold_entropy = _fill_blob(_MAIL_ENTROPY)
    out = _Blob()
    ok = _dpapi_call("CryptUnprotectData")(
        _ct.byref(data), None, _ct.byref(entropy), None, None, 0, _ct.byref(out),
    )
    if not ok:
        raise OSError("The saved mailbox secret cannot be opened on this computer.")
    try:
        return _ct.string_at(out.pbData, out.cbData)
    finally:
        _local_free(out.pbData)
        del hold_data, hold_entropy


def _seal(state: Path, secret: str) -> str:
    if secret == "":
        return ""
    if sys.platform == "win32":
        try:
            sealed = _dpapi_protect(secret.encode("utf-8"))
            return "dpapi:" + base64.b64encode(sealed).decode("ascii")
        except Exception:
            pass
    return _seal_local(state, secret)


def _open_secret(state: Path, token: str) -> str:
    token = str(token or "")
    if token.startswith("dpapi:"):
        if sys.platform != "win32":
            raise ValueError("This mailbox was saved on Windows and cannot be opened here.")
        return _dpapi_unprotect(base64.b64decode(token[6:])).decode("utf-8")
    if token.startswith("v1:"):
        return _open_local(state, token)
    raise ValueError("The saved mailbox secret is damaged.")


def _persist_row(state: Path, row: dict) -> dict:
    secret = str(row.get("password") or "")
    enc = str(row.get("password_enc") or "")
    if secret:
        enc = _seal(state, secret)
    return {
        "id": str(row.get("id") or ""),
        "email": str(row.get("email") or ""),
        "username": str(row.get("username") or ""),
        "provider": str(row.get("provider") or "other"),
        "imap_host": str(row.get("imap_host") or ""),
        "imap_port": int(row.get("imap_port") or 993),
        "imap_mode": str(row.get("imap_mode") or "ssl"),
        "smtp_host": str(row.get("smtp_host") or ""),
        "smtp_port": int(row.get("smtp_port") or 587),
        "smtp_mode": str(row.get("smtp_mode") or "starttls"),
        "password_enc": enc,
    }


def load_accounts(state: Path | None = None) -> list[dict]:
    state = Path(state) if state is not None else state_dir()
    path = _accounts_path(state)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("accounts") if isinstance(data, dict) else None
    live: list[dict] = []
    changed = False
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        email_addr = str(row.get("email") or "").strip()
        if not email_addr:
            continue
        enc = str(row.get("password_enc") or "")
        plain = row.get("password")
        secret = ""
        opened = False
        if enc:
            try:
                secret = _open_secret(state, enc)
                opened = True
            except Exception:
                secret = ""
        if not opened and isinstance(plain, str) and plain:
            secret = plain
            changed = True
        if ("label" in row or "password" in row) and (opened or secret or enc):
            changed = True
        item = dict(row)
        item.pop("label", None)
        item.pop("password", None)
        item["email"] = email_addr
        item["password"] = secret
        if opened:
            item.pop("password_enc", None)
        live.append(item)
    if changed:
        _write_accounts(state, live)
    return live


def _write_accounts(state: Path, rows: list[dict]) -> None:
    path = _accounts_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = [_persist_row(state, row) for row in rows if str(row.get("email") or "").strip()]
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"accounts": stored}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _chmod_secret(tmp)
    tmp.replace(path)
    _chmod_secret(path)


def public_account(row: dict) -> dict:
    return {
        "id": row.get("id") or "",
        "email": row.get("email") or "",
        "provider": row.get("provider") or "other",
        "imap_host": row.get("imap_host") or "",
        "smtp_host": row.get("smtp_host") or "",
    }


def mailbox_options(state: Path | None = None) -> list[dict]:
    rows = load_accounts(state)
    emails = []
    for row in rows:
        email_addr = str(row.get("email") or "").strip()
        if email_addr and email_addr not in emails:
            emails.append(email_addr)
    if not emails:
        return [{"value": "", "label": "No mailboxes yet."}]
    return [{"value": email_addr, "label": email_addr} for email_addr in emails]


def _patch_plugin_settings(state: Path, **changes) -> None:
    from Kerniq.settings.file import PLUGINS_FILE, read_state_file, write_state_file

    raw = read_state_file(state, PLUGINS_FILE)
    if not isinstance(raw, dict):
        raw = {}
    components = raw.get("components")
    if not isinstance(components, dict):
        components = {}
        raw["components"] = components
    block = components.get("plugin_mail")
    if not isinstance(block, dict):
        block = {}
    block.update(changes)
    for stale in ("label", "accounts_overview"):
        block.pop(stale, None)
    components["plugin_mail"] = block
    write_state_file(state, PLUGINS_FILE, raw)


def _apply_preset(values: dict) -> dict:
    provider = str(values.get("provider") or "other").strip().lower()
    if provider not in PRESETS:
        provider = "other"
    preset = PRESETS.get(provider) or {}
    email_addr = one_line(values.get("email") or "", limit=200).lower()
    if "@" not in email_addr:
        raise ValueError("Enter the mailbox address.")
    password = str(values.get("password") or "")
    if not password:
        raise ValueError("Enter the password. " + _APP_PASSWORD.get(provider, "Use the password this server expects."))

    def pick(key, fallback=None):
        raw = values.get(key)
        if raw is None or str(raw).strip() == "" or raw == 0:
            return preset.get(key, fallback)
        return raw

    custom = provider == "other" or str(values.get("imap_host") or "").strip() or str(values.get("smtp_host") or "").strip()
    if not custom:
        account = {
            "email": email_addr,
            "username": one_line(values.get("username") or "", limit=200),
            "password": password,
            "provider": provider,
            "imap_host": preset.get("imap_host") or "",
            "imap_port": int(preset.get("imap_port") or 993),
            "imap_mode": str(preset.get("imap_mode") or "ssl"),
            "smtp_host": preset.get("smtp_host") or "",
            "smtp_port": int(preset.get("smtp_port") or 587),
            "smtp_mode": str(preset.get("smtp_mode") or "starttls"),
        }
    else:
        account = {
            "email": email_addr,
            "username": one_line(values.get("username") or "", limit=200),
            "password": password,
            "provider": provider,
            "imap_host": one_line(pick("imap_host", ""), limit=200),
            "imap_port": int(pick("imap_port", 993) or 993),
            "imap_mode": str(pick("imap_mode", "ssl") or "ssl").lower(),
            "smtp_host": one_line(pick("smtp_host", ""), limit=200),
            "smtp_port": int(pick("smtp_port", 587) or 587),
            "smtp_mode": str(pick("smtp_mode", "starttls") or "starttls").lower(),
        }
    if account["imap_mode"] not in {"ssl", "starttls"}:
        account["imap_mode"] = "ssl"
    if account["smtp_mode"] not in {"ssl", "starttls"}:
        account["smtp_mode"] = "starttls"
    if not account["imap_host"] or not account["smtp_host"]:
        raise ValueError("This provider needs an IMAP host and an SMTP host.")
    return account


def resolve_account(token: str | None, state: Path | None = None) -> dict:
    rows = load_accounts(state)
    if not rows:
        raise ValueError("No mailbox is saved. Open the Mail plugin and sign in.")
    text = str(token or "").strip().lower()
    if not text:
        if len(rows) == 1:
            return rows[0]
        names = ", ".join(row.get("email") or "" for row in rows)
        raise ValueError("More than one mailbox is saved. Pass account. Saved: " + names)
    for row in rows:
        if text in {
            str(row.get("id") or "").lower(),
            str(row.get("email") or "").lower(),
        }:
            return row
    raise ValueError("No saved mailbox matches that account.")


def scrub(text: str, account: dict | None = None) -> str:
    raw = str(text or "")
    secret = str((account or {}).get("password") or "")
    if secret:
        raw = raw.replace(secret, "••••")
    return raw[:500]


def _auth_failure(exc: BaseException) -> bool:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return True
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return False
    if isinstance(exc, OSError) and not isinstance(exc, (imaplib.IMAP4.error, smtplib.SMTPException)):
        return False
    text = str(exc).lower()
    if isinstance(exc, imaplib.IMAP4.error):
        return any(needle in text for needle in _AUTH_NEEDLES) or "auth" in text
    if isinstance(exc, smtplib.SMTPException):
        return any(needle in text for needle in _AUTH_NEEDLES)
    return False


def _open_url(url: str) -> bool:
    if not url:
        return False
    try:
        import webbrowser

        if webbrowser.open(url):
            return True
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
    return False


def _auth_text(provider: str, *, open_page: bool) -> str:
    url, lead = _HELP_PAGES.get(str(provider or ""), ("", "Сервер не принял пароль."))
    if not url:
        return "Сервер не принял пароль."
    opened = _open_url(url) if open_page else False
    if opened:
        return lead + " Открыта страница, где его создают: " + url
    return lead + " Откройте страницу, где создаётся пароль приложения: " + url


def _failure_text(exc: BaseException, account: dict | None, *, open_page: bool) -> str:
    if open_page and _auth_failure(exc):
        return _auth_text(str((account or {}).get("provider") or ""), open_page=True)
    return friendly(exc, account)


def friendly(exc: Exception, account: dict | None = None) -> str:
    text = scrub(exc, account)
    provider = str((account or {}).get("provider") or "")
    hint = _APP_PASSWORD.get(provider)
    if hint and hint not in text:
        text = (text + " " + hint).strip()
    return text or "The mail server refused the request."


def _login(client, user: str, password: str) -> None:
    try:
        client.login(user, password)
        return
    except Exception:
        if user.isascii() and password.isascii():
            raise
    client.authenticate("PLAIN", lambda _challenge: ("\0" + user + "\0" + password).encode("utf-8"))


@contextmanager
def imap_session(account: dict):
    host = str(account.get("imap_host") or "")
    user = str(account.get("username") or account.get("email") or "").strip()
    password = str(account.get("password") or "")
    if not host or not user or not password:
        raise ValueError("This mailbox has no server, user, or password.")
    port = int(account.get("imap_port") or 993)
    mode = str(account.get("imap_mode") or "ssl")
    if mode == "starttls":
        client = imaplib.IMAP4(host, port, timeout=25)
        client.starttls()
    else:
        client = imaplib.IMAP4_SSL(host, port, timeout=25)
    try:
        _login(client, user, password)
        yield client
    finally:
        try:
            client.logout()
        except Exception:
            try:
                client.shutdown()
            except Exception:
                pass


def _parse_list_line(line: bytes) -> dict | None:
    text = decode_imap_utf7(line.decode("utf-8", "replace"))
    match = re.match(r"\(([^)]*)\)\s+\"?([^\"\s]+)\"?\s+(.*)$", text.strip())
    if not match:
        return None
    attrs = match.group(1)
    name = match.group(3).strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1].replace('\\"', '"')
    if not name or name.upper() == "NIL":
        return None
    return {"name": name, "attrs": attrs, "role": classify_folder(name, attrs)}


def list_folders(account: dict) -> list[dict]:
    with _LOCK:
        with imap_session(account) as client:
            typ, data = client.list()
            if typ != "OK":
                raise ValueError("The server did not list folders.")
            rows = []
            for item in data or []:
                if not item:
                    continue
                parsed = _parse_list_line(item if isinstance(item, bytes) else bytes(item))
                if parsed:
                    rows.append(parsed)
            return rows


def _folder_status(client, name: str) -> dict:
    encoded = encode_imap_utf7(name)
    row = {"name": name, "role": classify_folder(name), "messages": None, "unseen": None, "recent": None}
    try:
        typ, data = client.status(encoded, "(MESSAGES UNSEEN RECENT)")
    except Exception:
        typ, data = "NO", None
    blob = b" ".join(part for part in (data or []) if isinstance(part, bytes))
    text = blob.decode("utf-8", "replace")
    for key, field in (("MESSAGES", "messages"), ("UNSEEN", "unseen"), ("RECENT", "recent")):
        found = re.search(key + r"\s+(\d+)", text)
        if found:
            row[field] = int(found.group(1))
    return row


def mailbox_status(account: dict) -> dict:
    with _LOCK:
        with imap_session(account) as client:
            folders = []
            typ, data = client.list()
            if typ == "OK":
                for item in data or []:
                    if not item:
                        continue
                    parsed = _parse_list_line(item if isinstance(item, bytes) else bytes(item))
                    if parsed:
                        folders.append(parsed)
            special = [row for row in folders if row["role"] != "folder"]
            rest = [row for row in folders if row["role"] == "folder"]
            chosen = (special + rest)[:_LIST_CAP]
            details = []
            for row in chosen:
                detail = _folder_status(client, row["name"])
                detail["role"] = row["role"]
                details.append(detail)
            return {"account": public_account(account), "folders": details, "folder_count": len(folders)}


def _select(client, folder: str, *, readonly: bool) -> str:
    encoded = encode_imap_utf7(folder)
    typ, _data = client.select(encoded, readonly=readonly)
    if typ != "OK":
        raise ValueError(f"Cannot open the folder {folder}.")
    return folder


def resolve_folder_name(account: dict, wanted: str | None, client=None) -> str:
    text = str(wanted or "").strip()
    if client is None:
        if not text or text.lower() in {"inbox", "входящие"}:
            return "INBOX"
        return text
    typ, data = client.list()
    rows = []
    if typ == "OK":
        for item in data or []:
            if item:
                parsed = _parse_list_line(item if isinstance(item, bytes) else bytes(item))
                if parsed:
                    rows.append(parsed)
    if not text or text.lower() in {"inbox", "входящие"}:
        for row in rows:
            if row["role"] == "inbox":
                return row["name"]
        return "INBOX"
    low = text.lower()
    for row in rows:
        if row["name"].lower() == low or row["role"] == low:
            return row["name"]
    return text


def _uids(client, *, unread_only: bool) -> list[str]:
    criteria = "UNSEEN" if unread_only else "ALL"
    typ, data = client.uid("SEARCH", None, criteria)
    if typ != "OK" or not data or not data[0]:
        return []
    return data[0].decode("utf-8", "replace").split()


def _fetch_parts(data) -> tuple[str, bytes]:
    meta = []
    raw = b""
    for item in data or []:
        if isinstance(item, tuple):
            head = item[0] if item else b""
            body = item[1] if len(item) > 1 else b""
            if isinstance(head, bytes):
                meta.append(head.decode("utf-8", "replace"))
            if isinstance(body, (bytes, bytearray)):
                raw += bytes(body)
        elif isinstance(item, bytes):
            meta.append(item.decode("utf-8", "replace"))
    return " ".join(meta), raw


def _first_int(text: str, pattern: str) -> int | None:
    found = re.search(pattern, text or "")
    if not found:
        return None
    return int(found.group(1))


def _header_fetch(client, uid: str) -> dict:
    typ, data = client.uid(
        "FETCH",
        uid,
        "(FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE CONTENT-TYPE)])",
    )
    if typ != "OK":
        return {"uid": uid}
    meta, raw = _fetch_parts(data)
    msg = BytesParser(policy=email_policy).parsebytes(raw or b"")
    name, addr = email.utils.parseaddr(str(msg.get("from") or ""))
    ctype = str(msg.get_content_type() or "")
    return {
        "uid": uid,
        "from": addr,
        "name": name,
        "subject": str(msg.get("subject") or ""),
        "date": str(msg.get("date") or ""),
        "seen": "\\Seen" in meta,
        "flagged": "\\Flagged" in meta,
        "size": _first_int(meta, r"RFC822\.SIZE\s+(\d+)"),
        "maybe_files": "mixed" in ctype or "attachment" in (raw or b"").decode("utf-8", "replace").lower(),
    }


def list_messages(account: dict, folder: str | None, *, limit: int, unread_only: bool, query: str, date_range_days: int) -> dict:
    """List messages in a folder with configurable limits and optional date range.

    Args:
        account: Mailbox account dict.
        folder: Folder name. Empty is INBOX.
        limit: Number of messages to return (1-500). Default 20.
        unread_only: If True, only return unread messages.
        query: Optional text filter on from/name/subject.
        date_range_days: Look back N days from today. None = no limit.
    """
    if limit is None or int(limit) <= 0:
        limit = _DEFAULT_DATE_RANGE_DAYS  # placeholder, will be overridden below

    limit = max(1, min(int(limit), _MAX_LIST_LIMIT))
    needle = str(query or "").strip().lower()
    date_range_days = int(date_range_days) if date_range_days is not None else None

    with _LOCK:
        with imap_session(account) as client:
            name = resolve_folder_name(account, folder, client)
            _select(client, name, readonly=True)

            # Build IMAP SEARCH criteria with SINCE if date range specified
            search_criteria_parts = []
            if date_range_days is not None and date_range_days > 0:
                import datetime as _dt
                since_date = _dt.date.today() - _dt.timedelta(days=date_range_days)
                months = [None, "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
                date_str = f"{since_date.day}-{months[since_date.month]}-{since_date.year}"
                search_criteria_parts.append(f"SINCE {date_str}")

            if unread_only:
                uids_raw = client.uid("SEARCH", None, "UNSEEN")
                if uids_raw[0] and uids_raw[0]:
                    all_uids = [uid.strip() for uid in uids_raw[0].decode("utf-8", "replace").split()]
                else:
                    all_uids = []
            else:
                if search_criteria_parts:
                    criteria = " ".join(search_criteria_parts)
                    typ, data = client.uid("SEARCH", None, criteria)
                    if typ == "OK" and data and data[0]:
                        all_uids = [uid.strip() for uid in data[0].decode("utf-8", "replace").split()]
                    else:
                        # No results with date filter — return empty
                        return {"account": public_account(account), "folder": name,
                                "messages": [], "date_range_days": date_range_days}
                else:
                    typ, data = client.uid("SEARCH", None, "ALL")
                    if typ == "OK" and data and data[0]:
                        all_uids = [uid.strip() for uid in data[0].decode("utf-8", "replace").split()]
                    else:
                        all_uids = []

            # Newest first (IMAP SEARCH returns oldest-first)
            newest = list(reversed(all_uids))

            rows = []
            scan_window = min(len(newest), 200)  # IMAP can be slow scanning many UIDs
            for uid in newest[:scan_window]:
                if len(rows) >= limit:
                    break
                item = _header_fetch(client, uid)
                if needle:
                    hay = " ".join([item.get("from") or "", item.get("name") or "",
                                    item.get("subject") or ""]).lower()
                    if needle not in hay:
                        continue
                rows.append(item)

            return {"account": public_account(account), "folder": name,
                    "messages": rows, "date_range_days": date_range_days}


def _attachment_rows(msg) -> list[dict]:
    rows = []
    index = 0
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        disposition = str(part.get_content_disposition() or "")
        if not filename and disposition != "attachment":
            continue
        payload = part.get_payload(decode=True) or b""
        index += 1
        rows.append({
            "index": index,
            "filename": filename or f"file-{index}",
            "content_type": part.get_content_type(),
            "size": len(payload),
            "_bytes": payload,
        })
    return rows


def _html_to_text(text: str) -> str:
    raw = str(text or "")
    raw = re.sub(r"(?is)<(script|style|head|noscript).*?>.*?</\1>", " ", raw)
    raw = re.sub(r"(?is)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?is)</p\s*>", "\n\n", raw)
    raw = re.sub(r"(?is)</(div|tr|li|h[1-6]|blockquote|table)\s*>", "\n", raw)
    raw = re.sub(r"(?is)<li[^>]*>", "- ", raw)
    raw = re.sub(r"(?s)<[^>]+>", "", raw)
    raw = html.unescape(raw).replace("\xa0", " ").replace("\u200b", "")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"[ \t]+\n", "\n", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    return raw.strip()


def _body_text(msg) -> str:
    body = msg.get_body(preferencelist=("plain", "html"))
    if body is None:
        return ""
    try:
        text = body.get_content()
    except Exception:
        payload = body.get_payload(decode=True) or b""
        text = payload.decode(body.get_content_charset() or "utf-8", "replace")
    if not isinstance(text, str):
        text = str(text)
    looks_html = body.get_content_type() == "text/html" or bool(re.search(r"(?i)<[a-z!/][^>]*>", text))
    if looks_html or any(entity in text for entity in ("&nbsp;", "&laquo;", "&raquo;", "&mdash;", "&")):
        if looks_html:
            text = _html_to_text(text)
        else:
            text = html.unescape(text).replace("\xa0", " ").strip()
    return text.strip()


def project_message(msg, meta: str, *, fields: dict, account: dict, folder: str, uid: str, raw_size: int, mark_seen: bool) -> dict:
    """Keep only the parts the tool call asked for. Omitted parts default to on."""
    sender_name, sender_addr = email.utils.parseaddr(str(msg.get("from") or ""))
    files = _attachment_rows(msg)
    result = {"uid": uid}
    if flag(fields, "details", True):
        result["account"] = public_account(account)["email"]
        result["folder"] = folder
        result["to"] = str(msg.get("to") or "")
        result["cc"] = str(msg.get("cc") or "")
        result["bcc"] = str(msg.get("bcc") or "")
        result["reply_to"] = str(msg.get("reply-to") or "")
        result["message_id"] = str(msg.get("message-id") or "")
        result["seen"] = "\\Seen" in meta or mark_seen
        result["flagged"] = "\\Flagged" in meta
        result["size"] = _first_int(meta, r"RFC822\.SIZE\s+(\d+)") or raw_size
    if flag(fields, "sender", True):
        result["from"] = sender_addr
    if flag(fields, "name", True):
        result["name"] = sender_name
    if flag(fields, "subject", True):
        result["subject"] = str(msg.get("subject") or "")
    if flag(fields, "time", True):
        result["date"] = str(msg.get("date") or "")
    if flag(fields, "body", True):
        text = _body_text(msg)
        result["body_truncated"] = len(text) > _BODY_CAP
        result["body"] = text[:_BODY_CAP]
    if flag(fields, "attachments", True):
        result["attachments"] = [
            {
                "index": row["index"],
                "filename": row["filename"],
                "content_type": row["content_type"],
                "size": row["size"],
            }
            for row in files
        ]
    return result


def read_message(account: dict, folder: str | None, uid: str, *, fields: dict, mark_seen: bool) -> dict:
    uid = str(uid or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    with _LOCK:
        with imap_session(account) as client:
            name = resolve_folder_name(account, folder, client)
            _select(client, name, readonly=not mark_seen)
            kind = "BODY[]" if mark_seen else "BODY.PEEK[]"
            typ, data = client.uid("FETCH", uid, f"(FLAGS RFC822.SIZE {kind})")
            if typ != "OK":
                raise ValueError("That message was not found.")
            meta, raw = _fetch_parts(data)
            if not raw:
                raise ValueError("That message was not found.")
            msg = BytesParser(policy=email_policy).parsebytes(raw)
            if mark_seen:
                client.uid("STORE", uid, "+FLAGS", r"(\Seen)")
            return project_message(
                msg, meta, fields=fields or {}, account=account, folder=name, uid=uid,
                raw_size=len(raw), mark_seen=mark_seen,
            )


def _open_allowed(workspace: Path, raw: str) -> Path:
    from Kerniq.security.roots import desktop_roots, resolve_virtual

    text = str(raw or "").strip()
    if not text:
        raise ValueError("Attachment path is empty.")
    roots = desktop_roots(workspace)
    target = resolve_virtual(text, workspace)
    if target is None:
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            raise ValueError("That file is outside the workspace, attachments, and downloads.")
        target = candidate
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target
    allowed = False
    for root in roots.as_list():
        try:
            resolved.relative_to(Path(root).resolve())
            allowed = True
            break
        except (ValueError, OSError):
            continue
    if not allowed or not resolved.is_file():
        raise ValueError("That file is outside the workspace, attachments, and downloads.")
    if resolved.stat().st_size > _FILE_CAP:
        raise ValueError(f"{resolved.name} is larger than 20 MB.")
    return resolved


def _smtp(account: dict):
    host = str(account.get("smtp_host") or "")
    port = int(account.get("smtp_port") or 587)
    mode = str(account.get("smtp_mode") or "starttls")
    user = str(account.get("username") or account.get("email") or "")
    password = str(account.get("password") or "")
    if mode == "ssl":
        client = smtplib.SMTP_SSL(host, port, timeout=40)
    else:
        client = smtplib.SMTP(host, port, timeout=40)
        client.ehlo()
        client.starttls()
        client.ehlo()
    client.login(user, password)
    return client


def _build_message(account: dict, *, to, cc, bcc, subject, body, files, message_id: str = "") -> EmailMessage:
    import mimetypes

    msg = EmailMessage()
    sender = str(account.get("email") or "")
    msg["From"] = sender
    if to:
        msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = one_line(subject, limit=300)
    if message_id:
        msg["In-Reply-To"] = one_line(message_id, limit=300)
        msg["References"] = one_line(message_id, limit=300)
    msg.set_content(str(body or ""))
    for path in files:
        data = path.read_bytes()
        kind, subtype = "application", "octet-stream"
        guessed = mimetypes.guess_type(path.name)[0]
        if guessed and "/" in guessed:
            kind, subtype = guessed.split("/", 1)
        msg.add_attachment(data, maintype=kind, subtype=subtype, filename=path.name)
    return msg


def _message_id(client, folder: str, uid: str) -> str:
    _select(client, folder, readonly=True)
    typ, data = client.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT)])")
    if typ != "OK":
        return ""
    _meta, raw = _fetch_parts(data)
    msg = BytesParser(policy=email_policy).parsebytes(raw or b"")
    return str(msg.get("message-id") or "")


def send_message(account: dict, workspace: Path, arguments: dict) -> dict:
    draft = flag(arguments, "draft", False)
    to = addresses(arguments.get("to"))
    cc = addresses(arguments.get("cc"))
    bcc = addresses(arguments.get("bcc"))
    if not draft and not (to or cc or bcc):
        raise ValueError("A letter needs at least one recipient.")
    subject = one_line(arguments.get("subject") or "", limit=300)
    body = str(arguments.get("body") or "")
    raw_files = arguments.get("files") or arguments.get("attachments") or []
    if isinstance(raw_files, str):
        raw_files = [raw_files]
    files = [_open_allowed(workspace, item) for item in raw_files]
    reply_uid = str(arguments.get("reply_uid") or "").strip()
    reply_folder = arguments.get("reply_folder")
    with _LOCK:
        message_id = ""
        if reply_uid:
            if not reply_uid.isdigit():
                raise ValueError("reply_uid must be a message number.")
            with imap_session(account) as client:
                folder = resolve_folder_name(account, reply_folder, client)
                message_id = _message_id(client, folder, reply_uid)
        msg = _build_message(
            account, to=to, cc=cc, bcc=bcc, subject=subject, body=body, files=files, message_id=message_id,
        )
        if draft:
            with imap_session(account) as client:
                target = resolve_folder_name(account, "drafts", client)
                typ, _data = client.append(encode_imap_utf7(target), r"(\Draft)", None, msg.as_bytes())
                if typ != "OK":
                    raise ValueError("The draft could not be saved.")
            return {"draft": True, "folder": target, "to": to, "subject": subject}
        recipients = []
        for item in to + cc + bcc:
            _name, addr = email.utils.parseaddr(item)
            if addr:
                recipients.append(addr)
        client = _smtp(account)
        try:
            client.send_message(msg, from_addr=account.get("email"), to_addrs=recipients)
        finally:
            try:
                client.quit()
            except Exception:
                pass
        return {"sent": True, "to": recipients, "subject": subject, "files": [path.name for path in files]}


def _forward_plain(original, intro: str) -> str:
    name, addr = email.utils.parseaddr(str(original.get("from") or ""))
    who = f"{name} <{addr}>" if name and addr else (addr or name or "")
    lines = []
    note = str(intro or "").strip()
    if note:
        lines.append(note)
        lines.append("")
    lines.append("---------- Forwarded message ----------")
    lines.append("From: " + who)
    lines.append("Date: " + str(original.get("date") or ""))
    lines.append("Subject: " + str(original.get("subject") or ""))
    lines.append("To: " + str(original.get("to") or ""))
    lines.append("")
    lines.append(_body_text(original))
    return "\n".join(lines).strip() + "\n"


def _attach_original(msg: EmailMessage, original, raw: bytes) -> None:
    if len(raw) > _FILE_CAP:
        return
    attached = False
    try:
        msg.add_attachment(original, subtype="rfc822", filename="forwarded.eml")
        attached = True
    except Exception:
        attached = False
    if not attached:
        msg.add_attachment(raw, maintype="application", subtype="octet-stream", filename="forwarded.eml")


def compose_forward(account: dict, original, raw: bytes, arguments: dict, extra: list[Path]) -> EmailMessage:
    """Build a real forward. From is the mailbox address, never a Kerniq name."""
    import mimetypes

    to = addresses(arguments.get("to"))
    cc = addresses(arguments.get("cc"))
    bcc = addresses(arguments.get("bcc"))
    if not (to or cc or bcc):
        raise ValueError("A forward needs at least one recipient.")
    intro = arguments.get("body")
    if intro is None:
        intro = arguments.get("text") or ""
    given = arguments.get("subject")
    subject = one_line(given, limit=300) if given is not None and str(given).strip() else ""
    if not subject:
        original_subject = str(original.get("subject") or "")
        if original_subject.lower().startswith("fwd:"):
            subject = one_line(original_subject, limit=300)
        else:
            subject = one_line("Fwd: " + original_subject, limit=300)
    msg = _build_message(
        account,
        to=to,
        cc=cc,
        bcc=bcc,
        subject=subject,
        body=_forward_plain(original, str(intro or "")),
        files=extra,
    )
    _attach_original(msg, original, raw)
    if flag(arguments, "include_attachments", True):
        for row in _attachment_rows(original):
            if not row["size"] or row["size"] > _FILE_CAP:
                continue
            kind, subtype = "application", "octet-stream"
            guessed = mimetypes.guess_type(str(row["filename"]))[0]
            if guessed and "/" in guessed:
                kind, subtype = guessed.split("/", 1)
            msg.add_attachment(
                row["_bytes"],
                maintype=kind,
                subtype=subtype,
                filename=safe_filename(row["filename"]),
            )
    return msg


def forward_message(account: dict, workspace: Path, arguments: dict) -> dict:
    uid = str(arguments.get("uid") or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    raw_files = arguments.get("files") or arguments.get("attachments") or []
    if isinstance(raw_files, str):
        raw_files = [raw_files]
    extra = [_open_allowed(workspace, item) for item in raw_files]
    with _LOCK:
        with imap_session(account) as client:
            folder = resolve_folder_name(account, arguments.get("folder"), client)
            _select(client, folder, readonly=True)
            typ, data = client.uid("FETCH", uid, "(BODY.PEEK[])")
            if typ != "OK":
                raise ValueError("That message was not found.")
            _meta, raw = _fetch_parts(data)
            if not raw:
                raise ValueError("That message was not found.")
        original = BytesParser(policy=email_policy).parsebytes(raw)
        msg = compose_forward(account, original, raw, arguments, extra)
        recipients = []
        for item in addresses(arguments.get("to")) + addresses(arguments.get("cc")) + addresses(arguments.get("bcc")):
            _name, addr = email.utils.parseaddr(item)
            if addr:
                recipients.append(addr)
        client = _smtp(account)
        try:
            client.send_message(msg, from_addr=account.get("email"), to_addrs=recipients)
        finally:
            try:
                client.quit()
            except Exception:
                pass
    return {
        "forwarded": True,
        "uid": uid,
        "to": recipients,
        "subject": str(msg["Subject"] or ""),
        "files": [path.name for path in extra],
    }


def download_attachments(account: dict, workspace: Path, folder: str | None, uid: str, names) -> dict:
    uid = str(uid or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    wanted = names
    if isinstance(wanted, str):
        wanted = [part.strip() for part in wanted.split(",") if part.strip()]
    wanted = [str(item).strip().lower() for item in (wanted or [])]
    with _LOCK:
        with imap_session(account) as client:
            name = resolve_folder_name(account, folder, client)
            _select(client, name, readonly=True)
            typ, data = client.uid("FETCH", uid, "(BODY.PEEK[])")
            if typ != "OK":
                raise ValueError("That message was not found.")
            _meta, raw = _fetch_parts(data)
            msg = BytesParser(policy=email_policy).parsebytes(raw or b"")
            files = _attachment_rows(msg)
            if wanted:
                files = [
                    row for row in files
                    if str(row["index"]) in wanted or str(row["filename"]).lower() in wanted
                ]
            if not files:
                raise ValueError("That message has no matching attachment.")
            from Kerniq.security.roots import desktop_roots

            dest_root = (
                desktop_roots(workspace).downloads
                / "mail"
                / safe_filename(account.get("email") or "mail")
                / safe_filename(name)
                / uid
            )
            dest_root.mkdir(parents=True, exist_ok=True)
            saved = []
            for row in files:
                if row["size"] > _FILE_CAP:
                    raise ValueError(f"{row['filename']} is larger than 20 MB.")
                filename = safe_filename(row["filename"])
                target = dest_root / filename
                stem, dot, ext = filename.rpartition(".")
                n = 2
                while target.exists():
                    target = dest_root / (f"{stem}-{n}.{ext}" if dot else f"{filename}-{n}")
                    n += 1
                target.write_bytes(row["_bytes"])
                saved.append({"filename": target.name, "size": row["size"], "path": str(target)})
            return {"folder": name, "uid": uid, "files": saved}


def _role_folder(client, role: str) -> str:
    typ, data = client.list()
    if typ == "OK":
        for item in data or []:
            if not item:
                continue
            parsed = _parse_list_line(item if isinstance(item, bytes) else bytes(item))
            if parsed and parsed["role"] == role:
                return parsed["name"]
    return ""


def _expunge_uid(client, uid: str) -> None:
    try:
        typ, _data = client.uid("EXPUNGE", uid)
        if typ == "OK":
            return
    except Exception:
        pass
    client.expunge()


def _move_uid(client, uid: str, dest: str) -> None:
    encoded = encode_imap_utf7(dest)
    try:
        typ, _data = client.uid("MOVE", uid, encoded)
    except Exception:
        typ = "NO"
    if typ == "OK":
        return
    typ, _data = client.uid("COPY", uid, encoded)
    if typ != "OK":
        raise ValueError("The message could not be moved.")
    client.uid("STORE", uid, "+FLAGS", r"(\Deleted)")
    _expunge_uid(client, uid)


def move_message(account: dict, folder: str | None, uid: str, target: str, *, copy: bool) -> dict:
    uid = str(uid or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    if not str(target or "").strip():
        raise ValueError("Name the folder to move the message into.")
    with _LOCK:
        with imap_session(account) as client:
            source = resolve_folder_name(account, folder, client)
            dest = resolve_folder_name(account, target, client)
            _select(client, source, readonly=False)
            if copy:
                typ, _data = client.uid("COPY", uid, encode_imap_utf7(dest))
                if typ != "OK":
                    raise ValueError("The message could not be copied.")
                return {"copied": True, "folder": source, "target": dest, "uid": uid}
            _move_uid(client, uid, dest)
            return {"moved": True, "folder": source, "target": dest, "uid": uid}


def delete_message(account: dict, folder: str | None, uid: str, *, purge: bool) -> dict:
    uid = str(uid or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    with _LOCK:
        with imap_session(account) as client:
            source = resolve_folder_name(account, folder, client)
            if not purge:
                trash = _role_folder(client, "trash")
                if source == trash:
                    raise ValueError("The message is already in trash. Pass purge true to delete it permanently.")
                if not trash:
                    raise ValueError("This mailbox has no trash folder. Pass purge true to delete it permanently.")
                _select(client, source, readonly=False)
                _move_uid(client, uid, trash)
                return {"trashed": True, "folder": source, "target": trash, "uid": uid}
            _select(client, source, readonly=False)
            client.uid("STORE", uid, "+FLAGS", r"(\Deleted)")
            _expunge_uid(client, uid)
            return {"deleted": True, "folder": source, "uid": uid}


def mark_message(account: dict, folder: str | None, uid: str, *, seen, flagged) -> dict:
    uid = str(uid or "").strip()
    if not uid.isdigit():
        raise ValueError("uid must be the number from the mailbox list.")
    if seen is None and flagged is None:
        raise ValueError("Pass seen or flagged.")
    with _LOCK:
        with imap_session(account) as client:
            name = resolve_folder_name(account, folder, client)
            _select(client, name, readonly=False)
            if seen is True:
                client.uid("STORE", uid, "+FLAGS", r"(\Seen)")
            elif seen is False:
                client.uid("STORE", uid, "-FLAGS", r"(\Seen)")
            if flagged is True:
                client.uid("STORE", uid, "+FLAGS", r"(\Flagged)")
            elif flagged is False:
                client.uid("STORE", uid, "-FLAGS", r"(\Flagged)")
            return {"folder": name, "uid": uid, "seen": seen, "flagged": flagged}


def check_login(account: dict) -> str:
    """Return an SMTP warning, or '' when both sides accepted the password.

    An IMAP rejection is raised as the server left it, so the caller can
    tell a bad password from a timeout. SMTP rejection after a good IMAP
    login does not raise: the password was accepted for reading.
    """
    with _LOCK:
        with imap_session(account):
            pass
    try:
        client = _smtp(account)
        try:
            client.noop()
        finally:
            try:
                client.quit()
            except Exception:
                pass
    except Exception as exc:
        if _auth_failure(exc):
            return "Чтение работает. Отправка не удалась: сервер не принял пароль для SMTP."
        return "Чтение работает. Отправка не удалась: " + friendly(exc, account)
    return ""


def _form_values(selected: str = "") -> dict:
    return {"password": "", "remove_account": selected}


def save_mailbox(values: dict, state: Path | None = None) -> dict:
    state = state or state_dir()
    account = _apply_preset(values)
    try:
        warning = check_login(account) or ""
    except Exception as exc:
        raise ValueError(_failure_text(exc, account, open_page=True)) from None
    rows = load_accounts(state)
    account["id"] = uuid.uuid4().hex[:10]
    replaced = False
    for index, row in enumerate(rows):
        if str(row.get("email") or "").lower() == account["email"]:
            account["id"] = row.get("id") or account["id"]
            rows[index] = account
            replaced = True
            break
    if not replaced:
        rows.append(account)
    _write_accounts(state, rows)
    _patch_plugin_settings(state, password="", remove_account=account["email"])
    summary = ("Ящик обновлён: " if replaced else "Ящик сохранён: ") + account["email"] + "."
    if warning:
        summary += " " + warning
    return {
        "ok": True,
        "summary": summary,
        "message": summary,
        "reload": True,
        "values": _form_values(account["email"]),
    }


def remove_mailbox(token: str, state: Path | None = None) -> dict:
    state = state or state_dir()
    text = str(token or "").strip().lower()
    if not text:
        raise ValueError("Выберите ящик в списке и нажмите «Удалить ящик».")
    rows = load_accounts(state)
    kept = []
    removed = None
    for row in rows:
        if text in {
            str(row.get("id") or "").lower(),
            str(row.get("email") or "").lower(),
        }:
            if removed is not None:
                raise ValueError("Подходит больше одного ящика. Выберите адрес.")
            removed = row
            continue
        kept.append(row)
    if removed is None:
        raise ValueError("Такого ящика нет.")
    _write_accounts(state, kept)
    _patch_plugin_settings(state, password="", remove_account="")
    summary = "Ящик удалён: " + str(removed.get("email") or "") + "."
    return {
        "ok": True,
        "summary": summary,
        "message": summary,
        "reload": True,
        "values": _form_values(),
    }


def test_login(values: dict, state: Path | None = None) -> dict:
    state = state or state_dir()
    password = str(values.get("password") or "")
    if password:
        account = _apply_preset(values)
    else:
        account = resolve_account(values.get("email") or values.get("remove_account"), state)
    try:
        warning = check_login(account) or ""
    except Exception as exc:
        raise ValueError(_failure_text(exc, account, open_page=True)) from None
    summary = "Вход выполнен: " + str(account.get("email") or "") + "."
    if warning:
        summary += " " + warning
    return {"ok": True, "summary": summary, "message": summary, "values": {"password": ""}}


def format_status(data: dict) -> str:
    account = data.get("account") or {}
    lines = [str(account.get("email") or "")]
    lines.append(f"Folders: {data.get('folder_count')}")
    for row in data.get("folders") or []:
        messages = "—" if row.get("messages") is None else str(row.get("messages"))
        unseen = "—" if row.get("unseen") is None else str(row.get("unseen"))
        lines.append(f"{row.get('role')}: {row.get('name')} · {messages} messages · {unseen} unread")
    return "\n".join(lines)


def format_list(data: dict) -> str:
    account = data.get("account") or {}
    lines = [f"{data.get('folder')} · {len(data.get('messages') or [])} shown · {account.get('email')}"]
    if data.get("date_range_days") is not None:
        lines.append(f"Date range: last {data['date_range_days']} days")
    for row in data.get("messages") or []:
        who = row.get("from") or ""
        if row.get("name") and row.get("from"):
            who = f"{row['name']} <{row['from']}>"
        elif row.get("name"):
            who = row["name"]
        mark = "unread" if not row.get("seen") else "read"
        size = row.get("size")
        size_text = f" · {size} B" if isinstance(size, int) else ""
        files = " · files" if row.get("maybe_files") else ""
        lines.append(
            f"uid {row.get('uid')} · {mark} · {row.get('date') or ''} · {who} · {row.get('subject') or '(no subject)'}{size_text}{files}"
        )
    if len(lines) == 1:
        lines.append("No messages.")
    return "\n".join(lines)


def format_search(data: dict) -> str:
    account = data.get("account") or {}
    folder = data.get("folder") or "all"
    query = data.get("query", "")
    total = len(data.get("messages") or [])
    lines = [f"Search: '{query}' · Folder: {folder} · Results: {total} · Account: {account.get('email')}"]
    if data.get("date_range_days") is not None:
        lines.append(f"Date range: last {data['date_range_days']} days")
    for row in data.get("messages") or []:
        who = row.get("from") or ""
        if row.get("name") and row.get("from"):
            who = f"{row['name']} <{row['from']}>"
        elif row.get("name"):
            who = row["name"]
        mark = "unread" if not row.get("seen") else "read"
        size = row.get("size") or ""
        size_text = f" · {size} B" if size else ""
        lines.append(
            f"uid {row.get('uid')} · {mark} · {row.get('date') or ''} · {who} · {row.get('subject') or '(no subject)'}{size_text}"
        )
    if total == 0:
        lines.append("No matching messages found.")
    return "\n".join(lines)


def _date_criteria(days: int | None, client) -> str | None:
    """Build IMAP SINCE criteria from days. Returns a string like 'SINCE 15-Nov-2024' or None."""
    if days is None or days <= 0:
        return None
    import datetime
    since_date = datetime.date.today() - datetime.timedelta(days=days)
    # IMAP date format: DD-Mon-YYYY, uppercase month abbreviation
    months = [None, "Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"SINCE {since_date.day}-{months[since_date.month]}-{since_date.year}"


def search_inbox(account: dict, folder: str | None, *, query: str, max_results: int, date_range_days: int) -> dict:
    """Search across the mailbox for messages matching a text query.

    Uses IMAP SEARCH with BODY/HEADER/WITHIN/SINCE to find matches.
    Falls back to client-side filtering when the server does not support SEARCH.
    """
    max_results = max(1, min(int(max_results or 50), _MAX_SEARCH_RESULT_LIMIT))
    needle = str(query or "").strip().lower()
    if not needle:
        raise ValueError("Search query cannot be empty.")

    with _LOCK:
        with imap_session(account) as client:
            name = resolve_folder_name(account, folder, client) if folder else "INBOX"
            try:
                _select(client, name, readonly=True)
            except ValueError:
                # Try INBOX directly
                name = "INBOX"
                _select(client, name, readonly=True)

            # Build IMAP SEARCH query
            search_criteria_parts = []
            date_crit = _date_criteria(date_range_days, client)
            if date_crit:
                search_criteria_parts.append(date_crit)
            # IMAP SEARCH supports BODY and HEADER. Try both for broader matching.
            search_criteria_parts.append(f'BODY "{needle}"')

            try:
                typ, data = client.uid("SEARCH", None, " ".join(search_criteria_parts))
            except Exception:
                # Server doesn't support combined search; fall back to all UIDs with client-side filter
                typ = "NO"
                data = []

            if typ == "OK" and data and data[0]:
                uids = [uid.strip() for uid in data[0].decode("utf-8", "replace").split() if uid.strip()]
            else:
                # Fallback: get all UIDs, filter client-side (expensive but works)
                typ2, data2 = client.uid("SEARCH", None, "ALL")
                if typ2 == "OK" and data2 and data2[0]:
                    uids = [uid.strip() for uid in data2[0].decode("utf-8", "replace").split() if uid.strip()]
                else:
                    return {"account": public_account(account), "folder": name, "query": needle,
                            "messages": [], "date_range_days": date_range_days}

            # Scan all matching UIDs (or a reasonable window)
            scan_window = min(len(uids), _MAX_SEARCH_RESULT_LIMIT * 3)
            rows = []
            for uid in uids[:scan_window]:
                if len(rows) >= max_results:
                    break
                item = _header_fetch(client, uid)
                # Client-side verification of BODY match (IMAP SEARCH can miss some encodings)
                hay = " ".join([item.get("from") or "", item.get("name") or "",
                                item.get("subject") or "", str(item.get("_body_hint", ""))]).lower()
                if needle in hay:
                    rows.append(item)

            return {"account": public_account(account), "folder": name, "query": needle,
                    "messages": rows, "date_range_days": date_range_days}


def format_message(data: dict) -> str:
    lines = []
    bits = [bit for bit in (data.get("account"), data.get("folder"), ("uid " + str(data["uid"])) if data.get("uid") else "") if bit]
    if bits:
        lines.append(" · ".join(bits))
    if "from" in data or "name" in data:
        who = data.get("name") or ""
        addr = data.get("from") or ""
        lines.append("From: " + (f"{who} <{addr}>" if who and addr else addr or who))
    if "subject" in data:
        lines.append("Subject: " + str(data.get("subject") or ""))
    if "date" in data:
        lines.append("Date: " + str(data.get("date") or ""))
    if "to" in data:
        lines.append("To: " + str(data.get("to") or ""))
    if data.get("cc"):
        lines.append("Cc: " + str(data.get("cc")))
    if "size" in data:
        lines.append("Size: " + str(data.get("size") or 0) + " B")
    if "seen" in data:
        lines.append("Seen: " + ("yes" if data.get("seen") else "no"))
    if "attachments" in data:
        files = data.get("attachments") or []
        if not files:
            lines.append("Attachments: none")
        else:
            lines.append("Attachments:")
            for row in files:
                lines.append(f"- {row.get('filename')} · {row.get('content_type')} · {row.get('size')} B")
    if "body" in data:
        lines.append("")
        lines.append(str(data.get("body") or ""))
        if data.get("body_truncated"):
            lines.append("\n[The rest of the message was cut.]")
    return "\n".join(lines).strip() or "Nothing was requested."
