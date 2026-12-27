"""Secrets stay encrypted, and a SQLite bind can move the settings files."""

import json

from Kerniq.interfaces.settings_schema import SettingField, SettingType, SettingsSchema
from Kerniq.settings.component_store import ComponentSettingsStore
from Kerniq.settings.secrets import is_secret_key, seal_tree
from Kerniq.settings.ui_store import UiSettingsStore
from Kerniq.storage import binding
from Kerniq.storage.folder_usage import row_for_setting


def test_secret_names_do_not_include_max_tokens(tmp_path):
    assert is_secret_key("api_token")
    assert is_secret_key("bot_token")
    assert is_secret_key("password")
    assert not is_secret_key("max_tokens")
    sealed = seal_tree(tmp_path, {"max_tokens": 100, "api_token": "sk-secret", "nested": {"bot_token": "123:ABC"}})
    assert sealed["max_tokens"] == 100
    assert sealed["api_token"].startswith("enc:v1:")
    assert sealed["nested"]["bot_token"].startswith("enc:v1:")
    assert "sk-secret" not in json.dumps(sealed)
    assert "123:ABC" not in json.dumps(sealed)


def test_plugin_password_is_encrypted_at_rest(tmp_path):
    schema = SettingsSchema(
        component_id="mail",
        component_type="plugin",
        title="Mail",
        fields=[SettingField(key="password", label="Password", type=SettingType.STRING, default="")],
    )
    store = ComponentSettingsStore(tmp_path)
    saved = store.save("plugin", "mail", {"password": "hunter2"}, schema)
    assert saved["password"] == "hunter2"
    raw = (tmp_path / "plugins.json").read_text(encoding="utf-8")
    assert "hunter2" not in raw
    assert "enc:v1:" in raw
    again = ComponentSettingsStore(tmp_path).load("plugin", "mail", schema)
    assert again["password"] == "hunter2"


def test_database_password_is_not_plaintext(tmp_path):
    binding._save_record(tmp_path, {"engine": "mysql", "password": "s3cret", "bound": False, "degraded": False})
    raw = (tmp_path / "database.bind.json").read_text(encoding="utf-8")
    assert "s3cret" not in raw
    assert "enc:v1:" in raw
    assert binding._record(tmp_path)["password"] == "s3cret"
    shown = binding.status(tmp_path)
    assert "password" not in shown


def test_sqlite_bind_unbind_and_resume(tmp_path):
    store = UiSettingsStore(tmp_path)
    settings = store.load()
    settings.api.api_token = "sk-secret"
    store.save(settings)
    assert (tmp_path / "settings.json").is_file()

    bound = binding.bind(tmp_path, {"engine": "sqlite"})
    assert bound["ok"], bound
    assert not (tmp_path / "settings.json").is_file()
    assert binding.active(tmp_path)
    fresh = UiSettingsStore(tmp_path)
    assert fresh.load().api.api_token == "sk-secret"

    row = binding._record(tmp_path)
    row["degraded"] = True
    binding._save_record(tmp_path, row)
    binding._PROBE.pop(str(tmp_path), None)
    assert binding.active(tmp_path) is False
    empty = binding.resume(tmp_path)
    assert empty["ok"], empty
    assert not (tmp_path / "settings.json").is_file()
    assert UiSettingsStore(tmp_path).load().api.api_token == "sk-secret"

    gone = binding.unbind(tmp_path)
    assert gone["ok"], gone
    text = (tmp_path / "settings.json").read_text(encoding="utf-8")
    assert "sk-secret" not in text
    assert binding.status(tmp_path)["bound"] is False
    assert UiSettingsStore(tmp_path).load().api.api_token == "sk-secret"


def test_standard_folder_ignores_a_custom_path(tmp_path):
    assert binding.standard_folder("./workspace", "workspace")
    assert binding.standard_folder("workspace", "workspace")
    assert not binding.standard_folder("../workspace", "workspace")
    assert not binding.standard_folder("../../../XXX", "workspace")
    folder = tmp_path / "workspace"
    folder.mkdir()
    (folder / "a.txt").write_text("hello")
    custom = row_for_setting("workspace", "../../../XXX", folder, store=tmp_path / "usage.json")
    assert custom["counted"] is False
    assert custom["used"] == 0
    assert not (tmp_path / "usage.json").exists()
