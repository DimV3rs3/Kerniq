"""kerniq update looks. kerniq upgrade installs. Kerniq goes before plugins."""

import asyncio

from Kerniq.devtools.update_check import run_packages


def _rows():
    return [
        {
            "target": "kerniq",
            "name": "Kerniq",
            "local": "0.2.0",
            "remote": "0.2.1",
            "update": True,
            "error": "",
            "note": "",
            "repo": "DimV3rs3/Kerniq",
        },
        {
            "target": "plugin",
            "name": "web_ui",
            "plugin_id": "web_ui",
            "local": "0.2.0",
            "remote": "0.2.2",
            "update": True,
            "error": "",
            "note": "",
            "repo": "DimV3rs3/Kerniq-web-ui",
            "version": "0.2.0",
        },
    ]


def _run(**kwargs):
    applied = []

    async def gather(**_ignored):
        return kwargs.pop("rows"), kwargs.pop("fatal", "")

    def apply_one(row):
        applied.append(row["name"])
        return True, f"installed {row['name']}"

    lines = []
    code = asyncio.run(run_packages(
        action=kwargs["action"],
        yes=kwargs.get("yes", False),
        all_targets=kwargs.get("all_targets", False),
        plugin=kwargs.get("plugin"),
        repo="DimV3rs3/Kerniq",
        strict_check=kwargs.get("strict_check", False),
        gather=gather,
        apply_one=apply_one,
        restart=lambda: "restarted",
        is_tty=lambda: kwargs.get("tty", True),
        ask=lambda: kwargs.get("answer", False),
        out=lines.append,
    ))
    return code, lines, applied


def test_update_never_installs():
    code, lines, applied = _run(action="update", yes=True, all_targets=True, rows=_rows())
    assert code == 0
    assert applied == []
    assert any("Kerniq: 0.2.0 -> 0.2.1" in line for line in lines)
    assert any("web_ui: 0.2.0 -> 0.2.2" in line for line in lines)


def test_update_check_exits_2_when_something_is_newer():
    code, _lines, applied = _run(action="update", strict_check=True, rows=_rows())
    assert code == 2
    assert applied == []


def test_upgrade_installs_kerniq_before_plugins_and_restarts():
    code, lines, applied = _run(action="upgrade", yes=True, all_targets=True, rows=_rows())
    assert code == 0
    assert applied == ["Kerniq", "web_ui"]
    assert lines[-1] == "restarted"


def test_upgrade_without_a_terminal_requires_yes():
    code, lines, applied = _run(action="upgrade", yes=False, tty=False, rows=_rows())
    assert code == 1
    assert applied == []
    assert any(line.startswith("Pass -y") for line in lines)


def test_upgrade_no_does_not_install():
    code, _lines, applied = _run(action="upgrade", yes=False, tty=True, answer=False, rows=_rows())
    assert code == 0
    assert applied == []


def test_missing_plugin_is_an_error():
    code, lines, applied = _run(action="update", plugin="missing", rows=[], fatal="Plugin not found: missing")
    assert code == 1
    assert applied == []
    assert lines == ["Plugin not found: missing"]
