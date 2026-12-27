"""Regression tests for shell escapes and symlink traversal."""

from __future__ import annotations

import asyncio

import pytest

from Kerniq.security.command_guard import assess_command
from Kerniq.security.policy import PolicyDecision, SecurityPolicy
from Kerniq.tools.filesystem import FileSystemTools
from link_helpers import requires_symlinks


@pytest.mark.parametrize(
    "command",
    [
        "cat /etc/passwd",
        "Get-Content C:\\Windows\\win.ini",
        "Get-Content \\\\?\\C:\\Windows\\win.ini",
        "powershell -EncodedCommand QQ==",
        "python -c \"open('/etc/passwd').read()\"",
        "ls ../secret",
        "curl https://example.com",
        "echo rm -rf /",
        "powershell -En`codedCommand QQ==",
        "Get-Content ('C'+':\\Windows\\win.ini')",
        "python -c \"print(1)\"",
    ],
)
def test_shell_escapes_denied(command):
    verdict = assess_command(command, allow_network=False)
    assert verdict.allowed is False, command


@pytest.mark.parametrize(
    "command",
    [
        r"Get-Content $USERPROFILE\secret.txt",
        r"Get-Content $HOME\secret.txt",
        r"Get-Content $TEMP\x",
        "Add-Type -AssemblyName System.Windows.Forms",
        "New-Object -ComObject WScript.Shell",
        "Start-Process calc",
    ],
)
def test_shell_variables_and_host_escapes_denied(command):
    verdict = assess_command(command, allow_network=False)
    assert verdict.allowed is False, command


def test_powershell_literals_stay_allowed():
    assert assess_command("Write-Output $true", allow_network=False).allowed
    assert assess_command("python script.py", allow_network=False).allowed
    assert assess_command("ls -la", allow_network=False).allowed
    assert assess_command("python script.py", allow_network=False).allowed


def test_blacklist_ignores_inserted_spaces(tmp_path):
    policy = SecurityPolicy(tmp_path, disallowed_commands=["rm -rf"])
    assert policy.check_terminal_command("rm  -rf /tmp") == PolicyDecision.DENY


@requires_symlinks
def test_symlink_escape_is_denied(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret", encoding="utf-8")
    link = workspace / "link.txt"
    link.symlink_to(secret)
    tools = {t.name: t for t in FileSystemTools(str(workspace)).get_tools()}

    async def read():
        return await tools["read_file"].execute({"path": "link.txt"}, None)

    result = asyncio.run(read())
    assert result.success is False
    assert "outside" in (result.human_readable or "").lower() or "denied" in (result.human_readable or "").lower()


def test_missing_cwd_names_the_directory(tmp_path):
    from Kerniq.tools.packs.terminal.tools import TerminalTools

    workspace = tmp_path / "ws"
    workspace.mkdir()
    tool = TerminalTools(workspace, SecurityPolicy(workspace))

    async def run():
        return await tool.execute({"command": "echo hi", "cwd": "missing-dir", "timeout": 5}, None)

    result = asyncio.run(run())
    assert result.success is False
    assert "does not exist" in (result.human_readable or "").lower()
    assert "missing-dir" in (result.human_readable or "")


@requires_symlinks
def test_open_host_skips_the_symlink_gate(tmp_path):
    from Kerniq.tools.packs.terminal.tools import TerminalTools

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "out").symlink_to(tmp_path / "secret")
    closed = SecurityPolicy(workspace, host_freedom=False)
    held = SecurityPolicy(workspace, host_freedom=True)
    tool = TerminalTools(workspace, closed)

    async def run(policy):
        return await TerminalTools(workspace, policy).execute({"command": "pwd", "timeout": 5}, None)

    denied = asyncio.run(run(closed))
    assert denied.success is False
    assert "symlink" in (denied.human_readable or "").lower()
    opened = asyncio.run(run(held))
    assert opened.success is True
    assert "symlink" not in (opened.human_readable or "").lower()


def test_move_cannot_leave_workspace(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    src = workspace / "a.txt"
    src.write_text("a", encoding="utf-8")
    tools = {t.name: t for t in FileSystemTools(str(workspace)).get_tools()}

    async def move():
        return await tools["move_file"].execute(
            {"src": "a.txt", "dst": "../escaped.txt"}, None
        )

    result = asyncio.run(move())
    assert result.success is False
    assert src.exists()
    assert not (tmp_path / "escaped.txt").exists()
