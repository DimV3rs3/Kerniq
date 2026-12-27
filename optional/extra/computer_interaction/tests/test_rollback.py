"""Tests: rollback journal + file actions with journaling (stage 13)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from cie.config import CIEConfig
from cie.contracts import ActionSpec
from cie.recovery.rollback import RollbackJournal


@pytest.fixture()
def journal(tmp_path):
    return RollbackJournal(tmp_path / "journal")


def test_journal_disabled_without_dir(tmp_path):
    j = RollbackJournal(None)
    assert j.enabled is False
    f = tmp_path / "a.txt"
    f.write_text("data", encoding="utf-8")
    assert j.backup_before_write(f) is None
    assert j.backup_before_delete(f) is None


def test_journal_backup_before_write(journal, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("original", encoding="utf-8")
    backup = journal.backup_before_write(f)
    assert backup is not None
    assert Path(backup).exists()
    assert Path(backup).read_text(encoding="utf-8") == "original"
    assert len(journal) == 1


def test_journal_backup_before_delete(journal, tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("to-delete", encoding="utf-8")
    backup = journal.backup_before_delete(f)
    assert backup is not None
    assert Path(backup).read_text(encoding="utf-8") == "to-delete"


def test_journal_restore_roundtrip(journal, tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("v1", encoding="utf-8")
    journal.backup_before_write(f)
    f.write_text("v2-corrupted", encoding="utf-8")
    assert f.read_text(encoding="utf-8") == "v2-corrupted"
    assert journal.restore(0) is True
    assert f.read_text(encoding="utf-8") == "v1"


def test_journal_restore_latest_for(journal, tmp_path):
    f = tmp_path / "d.txt"
    f.write_text("first", encoding="utf-8")
    journal.backup_before_write(f)
    f.write_text("second", encoding="utf-8")
    journal.backup_before_write(f)
    assert len(journal) == 2
    assert journal.restore_latest_for(f) is True
    assert f.read_text(encoding="utf-8") == "second"


def test_journal_restore_unknown_entry(journal):
    assert journal.restore(999) is False
    assert journal.restore_latest_for(Path("nope.txt")) is False


def test_journal_entries_listing(journal, tmp_path):
    f = tmp_path / "e.txt"
    f.write_text("x", encoding="utf-8")
    journal.backup_before_write(f)
    entries = journal.entries()
    assert len(entries) == 1
    assert entries[0]["op"] == "write"
    assert entries[0]["existed"] is True


def test_journal_jsonl_persistence(journal, tmp_path):
    f = tmp_path / "f.txt"
    marker = "UNIQUE_CONTENT_MARKER_XYZ"
    f.write_text(marker, encoding="utf-8")
    journal.backup_before_write(f)
    jsonl = journal.dir / "journal.jsonl"
    assert jsonl.exists()
    content = jsonl.read_text(encoding="utf-8")
    assert marker not in content  # journal stores metadata, not file content
    assert '"op": "write"' in content or '"op":"write"' in content


# ---- engine file actions ---------------------------------------------------------------------------


def _engine(tmp_path):
    from cie.engine import CIEEngine

    return CIEEngine(CIEConfig(), state_dir=tmp_path / "state")


def test_engine_file_write_backup_and_restore(tmp_path):
    eng = _engine(tmp_path)
    try:
        target = tmp_path / "note.txt"
        target.write_text("ORIGINAL", encoding="utf-8")

        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_write",
            params={"path": str(target), "text": "MODIFIED"},
        ), ""))
        assert res.success, res.error
        assert res.output["backed_up"] is True
        assert target.read_text(encoding="utf-8") == "MODIFIED"

        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_restore",
            params={"target": str(target)},
        ), ""))
        assert res.success, res.error
        assert target.read_text(encoding="utf-8") == "ORIGINAL"
    finally:
        eng.shutdown()


def test_engine_file_delete_then_restore(tmp_path):
    from cie.contracts import AutonomyMode

    eng = _engine(tmp_path)
    try:
        # file_delete is HIGH_RISK: assisted mode denies it pending approval,
        # autonomous mode allows it (with audit).
        eng.policy.set_mode(AutonomyMode.AUTONOMOUS)
        target = tmp_path / "gone.txt"
        target.write_text("BYE", encoding="utf-8")

        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_delete",
            params={"path": str(target)},
        ), ""))
        assert res.success
        assert res.output["deleted"] is True
        assert res.output["backed_up"] is True
        assert not target.exists()

        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_restore",
            params={"target": str(target)},
        ), ""))
        assert res.success
        assert target.read_text(encoding="utf-8") == "BYE"
    finally:
        eng.shutdown()


def test_engine_file_write_append(tmp_path):
    eng = _engine(tmp_path)
    try:
        target = tmp_path / "log.txt"
        asyncio.run(eng.execute(ActionSpec(
            action_type="file_write",
            params={"path": str(target), "text": "line1\n"},
        ), ""))
        asyncio.run(eng.execute(ActionSpec(
            action_type="file_write",
            params={"path": str(target), "text": "line2\n", "append": True},
        ), ""))
        assert target.read_text(encoding="utf-8") == "line1\nline2\n"
    finally:
        eng.shutdown()


def test_engine_file_actions_respect_policy_modes(tmp_path):
    """file_write is MEDIUM: allowed in assisted, blocked in observer."""
    from cie.contracts import AutonomyMode

    eng = _engine(tmp_path)
    try:
        eng.policy.set_mode(AutonomyMode.OBSERVER)
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_write",
            params={"path": str(tmp_path / "x.txt"), "text": "y"},
        ), ""))
        assert res.success is False
        assert res.status == "denied"

        eng.policy.set_mode(AutonomyMode.AUTONOMOUS)
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_write",
            params={"path": str(tmp_path / "x.txt"), "text": "y"},
        ), ""))
        assert res.success is True
    finally:
        eng.shutdown()


def test_engine_file_restore_without_journal_entry(tmp_path):
    eng = _engine(tmp_path)
    try:
        res = asyncio.run(eng.execute(ActionSpec(
            action_type="file_restore",
            params={"target": str(tmp_path / "never.txt")},
        ), ""))
        assert res.success is False
        assert res.status == "failed"
    finally:
        eng.shutdown()