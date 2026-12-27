"""Mail plugin behaviour that does not touch a server."""

from __future__ import annotations

import importlib.util
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_engine():
    name = "kerniq_mail_engine"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, ROOT / "engine.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_folder_names_roundtrip_and_roles():
    mail = load_engine()
    encoded = mail.encode_imap_utf7("Отправленные")
    assert encoded.startswith("&")
    assert mail.decode_imap_utf7(encoded) == "Отправленные"
    assert mail.decode_imap_utf7("A&-B") == "A&B"
    assert mail.classify_folder("INBOX") == "inbox"
    assert mail.classify_folder("[Gmail]/Sent Mail", "\\Sent") == "sent"
    assert mail.classify_folder("Спам") == "spam"
    assert mail.classify_folder("Корзина") == "trash"
    assert mail.classify_folder("Черновики") == "drafts"


def test_read_parts_default_on_and_can_be_left_out():
    mail = load_engine()
    msg = EmailMessage()
    msg["From"] = "Ada Lovelace <ada@example.com>"
    msg["To"] = "kerniq@example.com"
    msg["Subject"] = "Hello"
    msg["Date"] = "Fri, 6 Nov 2026 12:00:00 +0000"
    msg.set_content("The body.")
    msg.add_attachment(b"abc", maintype="text", subtype="plain", filename="note.txt")
    full = mail.project_message(
        msg, "FLAGS (\\Seen) RFC822.SIZE 40", fields={}, account={"email": "me@ex.com", "password": "secret"},
        folder="INBOX", uid="7", raw_size=40, mark_seen=False,
    )
    assert full["from"] == "ada@example.com"
    assert full["name"] == "Ada Lovelace"
    assert full["subject"] == "Hello"
    assert "The body." in full["body"]
    assert full["attachments"][0]["filename"] == "note.txt"
    assert full["attachments"][0]["size"] == 3
    assert "secret" not in str(full)
    quiet = mail.project_message(
        msg, "", fields={"body": False, "attachments": False, "details": False},
        account={"email": "me@ex.com"}, folder="INBOX", uid="7", raw_size=40, mark_seen=False,
    )
    assert "body" not in quiet
    assert "attachments" not in quiet
    assert "to" not in quiet
    assert quiet["subject"] == "Hello"
    assert mail.flag({}, "body", True) is True
    assert mail.flag({"body": "false"}, "body", True) is False
    assert mail.flag({"body": None}, "body", True) is True


def test_addresses_and_presets_do_not_keep_newlines():
    mail = load_engine()
    assert mail.addresses("Ada <ada@example.com>, bob@example.com") == ["Ada <ada@example.com>", "bob@example.com"]
    try:
        mail.addresses("ada@example.com\nBcc: x@y.z")
    except ValueError:
        pass
    else:
        raise AssertionError("a header break was accepted")
    account = mail._apply_preset({"provider": "gmail", "email": "ada@gmail.com", "password": "app-secret"})
    assert account["imap_host"] == "imap.gmail.com"
    assert account["smtp_host"] == "smtp.gmail.com"
    yandex = mail._apply_preset({
        "provider": "yandex", "email": "ada@yandex.ru", "password": "app-secret",
        "imap_port": 993, "smtp_port": 587, "imap_mode": "ssl", "smtp_mode": "starttls",
    })
    assert yandex["smtp_host"] == "smtp.yandex.com"
    assert yandex["smtp_port"] == 465
    assert yandex["smtp_mode"] == "ssl"
    assert "label" not in account
    assert account["email"] == "ada@gmail.com"
    try:
        mail._apply_preset({"provider": "other", "email": "a@b.c", "password": "x"})
        raise AssertionError("other without hosts was accepted")
    except ValueError:
        pass


def test_saved_mailbox_seals_the_password(tmp_path, monkeypatch):
    mail = load_engine()
    monkeypatch.setattr(mail, "_patch_plugin_settings", lambda *args, **kwargs: None)
    monkeypatch.setattr(mail, "check_login", lambda account: "")
    result = mail.save_mailbox(
        {"provider": "yandex", "email": "ada@yandex.ru", "password": "secret-value", "label": "Ada"},
        tmp_path,
    )
    assert result["values"]["password"] == ""
    assert result["values"]["remove_account"] == "ada@yandex.ru"
    assert result["reload"] is True
    stored = mail.load_accounts(tmp_path)[0]
    assert stored["password"] == "secret-value"
    assert "label" not in stored
    public = mail.public_account(stored)
    assert "password" not in public
    assert "label" not in public
    assert "secret-value" not in str(public)
    assert "secret-value" not in result["summary"]
    raw = (tmp_path / "mail_accounts.json").read_text(encoding="utf-8")
    assert "secret-value" not in raw
    assert "Ada" not in raw
    assert '"password"' not in raw
    assert stored["email"] == "ada@yandex.ru"
    # Windows seals with DPAPI ("dpapi:"), other platforms with the local
    # key ("v1:"); both prove the password is sealed, never plaintext.
    assert ("v1:" in raw) or ("dpapi:" in raw)
    shown = mail.mailbox_options(tmp_path)
    assert shown == [{"value": "ada@yandex.ru", "label": "ada@yandex.ru"}]
    gone = mail.remove_mailbox("ada@yandex.ru", tmp_path)
    assert mail.load_accounts(tmp_path) == []
    assert "удалён" in gone["summary"]
    assert gone["reload"] is True


def test_windows_seal_does_not_keep_a_plaintext_password(tmp_path, monkeypatch):
    mail = load_engine()
    monkeypatch.setattr(mail.sys, "platform", "win32")

    def boom(_secret):
        raise OSError("dpapi unavailable")

    monkeypatch.setattr(mail, "_dpapi_protect", boom)
    token = mail._seal(tmp_path, "secret-value")
    assert token.startswith("v1:")
    assert "secret-value" not in token
    assert mail._open_secret(tmp_path, token) == "secret-value"
    mail = load_engine()
    (tmp_path / "mail_accounts.json").write_text(
        '{"accounts":[{"id":"abc","label":"DimV3rs3_Gmail","email":"ada@gmail.com","password":"secret-value","provider":"gmail"}]}',
        encoding="utf-8",
    )
    row = mail.load_accounts(tmp_path)[0]
    assert row["password"] == "secret-value"
    assert "label" not in row
    raw = (tmp_path / "mail_accounts.json").read_text(encoding="utf-8")
    assert "secret-value" not in raw
    assert "DimV3rs3_Gmail" not in raw
    assert "password_enc" in raw
    assert mail.load_accounts(tmp_path)[0]["password"] == "secret-value"
    assert b"secret-value" not in (tmp_path / ".mail.key").read_bytes()


def test_rejected_password_opens_the_app_password_page(tmp_path, monkeypatch):
    import imaplib

    mail = load_engine()
    opened = []
    monkeypatch.setattr(mail, "_open_url", lambda url: opened.append(url) or True)
    monkeypatch.setattr(mail, "_patch_plugin_settings", lambda *args, **kwargs: None)

    def boom(account):
        raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")

    monkeypatch.setattr(mail, "check_login", boom)
    try:
        mail.save_mailbox({"provider": "yandex", "email": "ada@yandex.ru", "password": "wrong"}, tmp_path)
    except ValueError as exc:
        text = str(exc)
    else:
        raise AssertionError("a rejected password was saved")
    assert opened == ["https://id.yandex.ru/security/app-passwords"]
    assert "пароль приложения" in text
    assert "https://id.yandex.ru/security/app-passwords" in text
    assert "secret" not in text
    assert not (tmp_path / "mail_accounts.json").exists()
    opened.clear()

    def timed_out(account):
        raise TimeoutError("timed out")

    monkeypatch.setattr(mail, "check_login", timed_out)
    try:
        mail.save_mailbox({"provider": "gmail", "email": "ada@gmail.com", "password": "wrong"}, tmp_path)
    except ValueError as exc:
        assert "apppasswords" not in str(exc)
    else:
        raise AssertionError("a timeout was saved")
    assert opened == []


def test_forward_is_not_a_pasted_html_letter():
    mail = load_engine()
    original = EmailMessage()
    original["From"] = "Портал госуслуг <noreply@gosuslugi.ru>"
    original["To"] = "ada@gmail.com"
    original["Subject"] = "Финал «Битвы роботов»"
    original["Date"] = "Fri, 6 Nov 2026 12:00:00 +0000"
    original.set_content(
        "<style>body{color:red}</style><p>Финал &laquo;Битвы роботов&raquo;</p>"
        "<p>Здравствуйте&nbsp;Не&nbsp;пропустите финал&mdash;тест</p>",
        subtype="html",
    )
    original.add_attachment(b"abc", maintype="text", subtype="plain", filename="note.txt")
    text = mail._body_text(original)
    assert "«Битвы роботов»" in text
    assert "&laquo;" not in text
    assert "&nbsp;" not in text
    assert "color:red" not in text
    assert "пропустите финал—тест" in text or "пропустите финал — тест" in text or "финал—тест" in text
    sent = mail.compose_forward(
        {"email": "ada@gmail.com", "label": "DimV3rs3_Gmail", "password": "secret-value"},
        original,
        original.as_bytes(),
        {"to": "bob@icloud.com", "body": "Смотри это"},
        [],
    )
    assert sent["From"] == "ada@gmail.com"
    assert "DimV3rs3" not in sent["From"]
    assert str(sent["Subject"]).startswith("Fwd:")
    plain = sent.get_body(preferencelist=("plain",)).get_content()
    assert "Смотри это" in plain
    assert "---------- Forwarded message ----------" in plain
    assert "noreply@gosuslugi.ru" in plain
    assert "DimV3rs3" not in plain
    assert "secret-value" not in plain
    assert "&nbsp;" not in plain
    assert "&laquo;" not in plain
    kinds = [part.get_content_type() for part in sent.iter_attachments()]
    names = [part.get_filename() for part in sent.iter_attachments()]
    assert "message/rfc822" in kinds or "forwarded.eml" in names
    assert "note.txt" in names
    custom = mail.compose_forward(
        {"email": "ada@gmail.com"},
        original,
        original.as_bytes(),
        {"to": "bob@icloud.com", "subject": "Пересылаю", "include_attachments": False},
        [],
    )
    assert custom["Subject"] == "Пересылаю"
    assert "note.txt" not in [part.get_filename() for part in custom.iter_attachments()]
    assert "forwarded.eml" in [part.get_filename() for part in custom.iter_attachments()]
    bare = mail._build_message(
        {"email": "ada@gmail.com", "label": "DimV3rs3_Gmail"},
        to=["bob@icloud.com"], cc=[], bcc=[], subject="Hi", body="x", files=[],
    )
    assert bare["From"] == "ada@gmail.com"
    assert "DimV3rs3" not in bare.as_string()


def test_plugin_is_installable_and_tools_are_for_the_model():
    sys.path.insert(0, "/tmp/kerniq-src/Kerniq/src")
    from Kerniq.plugins.distribution import inspect_plugin, security_scan

    report = inspect_plugin(ROOT)
    assert report["ok"] is True
    assert report["standalone"] is True
    assert report["plugin_id"] == "plugin_mail"
    scan = security_scan(ROOT)
    assert scan["findings"] == []
    assert scan["risk"] == "low"
    spec = importlib.util.spec_from_file_location("kerniq_mail_tools_test", ROOT / "tools" / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tools = module.create_tools(None)
    names = [tool.name for tool in tools]
    assert names == [
        "mail_accounts", "mail_folders", "mail_status", "mail_list", "mail_search", "mail_read",
        "mail_send", "mail_forward", "mail_download", "mail_move", "mail_delete", "mail_mark",
    ]
    read = next(tool for tool in tools if tool.name == "mail_read")
    for key in ("sender", "name", "subject", "body", "attachments", "time", "details"):
        assert key in read.input_schema["properties"]
    assert read.risk_level == "low"
    send = next(tool for tool in tools if tool.name == "mail_send")
    forward = next(tool for tool in tools if tool.name == "mail_forward")
    assert send.risk_level == "high"
    assert forward.risk_level == "high"
    assert forward.plan_membership_default() is False
    assert "mail_forward" in send.description
    assert "uid" in forward.input_schema["required"]
    assert "to" in forward.input_schema["required"]
    main_spec = importlib.util.spec_from_file_location("kerniq_mail_main_test", ROOT / "main.py")
    main_mod = importlib.util.module_from_spec(main_spec)
    main_spec.loader.exec_module(main_mod)
    mail = load_engine()
    mail.mailbox_options = lambda state=None: [{"value": "ada@gmail.com", "label": "ada@gmail.com"}]
    schema = main_mod.PluginImpl().settings_schema()
    keys = [field.key for field in schema.fields]
    assert "label" not in keys
    assert "accounts_overview" not in keys
    remove = next(field for field in schema.fields if field.key == "remove_account")
    assert remove.type.value == "select"
    assert remove.options == [{"value": "ada@gmail.com", "label": "ada@gmail.com"}]
    assert remove.label == "Saved mailboxes"
    assert main_mod.PluginImpl().manifest.version == "1.0.3"
