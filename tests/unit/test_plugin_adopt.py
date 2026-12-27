"""Dropped plugin archives: bundles, aliases, and test-only eval."""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _zip(path: Path, files: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, body in files.items():
            zf.writestr(name, body)


_MANIFEST = """
[plugin]
plugin_id = "sample_tool"
name = "Sample"
version = "1.0.0"
entry_point = "main.PluginImpl"
"""
_MAIN = """
class Sample:
    pass

PluginImpl = Sample
"""


def test_real_plugins_accept_pluginimpl_alias():
    from Kerniq.plugins.distribution import inspect_plugin

    extra = ROOT / "optional" / "extra"
    ssh = inspect_plugin(extra / "ssh_connector")
    github = inspect_plugin(extra / "plugin_github")
    assert ssh["standalone"], ssh["errors"]
    assert github["standalone"], github["errors"]


def test_bundle_spills_and_installs_inner_zip(tmp_path: Path):
    from Kerniq.plugins.distribution import adopt_plugin_archives

    plugins = tmp_path / "plugins"
    plugins.mkdir()
    inner = tmp_path / "Kerniq-plugin-sample_tool-1.0.0.zip"
    _zip(inner, {
        "manifest.toml": _MANIFEST,
        "main.py": _MAIN,
        "tests/test_skill.py": "eval('print(1)')\n",
    })
    bundle = plugins / "Kerniq-addictional-plugins-build.zip"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.write(inner, inner.name)
    note = plugins / "readme.txt"
    note.write_text("not a plugin", encoding="utf-8")

    report = adopt_plugin_archives(plugins)
    names = {row["archive"] for row in report}
    assert "Kerniq-addictional-plugins-build.zip" in names
    assert not bundle.exists()
    assert (plugins / "sample_tool" / "manifest.toml").is_file()
    assert not (plugins / inner.name).exists()
    assert note.is_file()
    assert all(row.get("ok") for row in report)


def test_plugin_tests_do_not_fail_the_security_scan(tmp_path: Path):
    from Kerniq.plugins.distribution import security_scan

    root = tmp_path / "sample_tool"
    (root / "tests").mkdir(parents=True)
    (root / "manifest.toml").write_text(_MANIFEST, encoding="utf-8")
    (root / "main.py").write_text(_MAIN, encoding="utf-8")
    (root / "tests" / "test_skill.py").write_text("eval('print(1)')\n", encoding="utf-8")
    scan = security_scan(root)
    assert scan["risk"] != "critical"
    assert not any("eval" in item for item in scan["findings"])
