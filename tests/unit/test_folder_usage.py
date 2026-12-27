"""New space in a folder is what grew past the first measurement.

The accounting rule: only folders inside the managed roots
(./workspace|./attachments|./downloads) are counted, limited, and purged.
A user-selected folder outside them is the user's own space.
"""

import os
import time

import pytest

import Kerniq.storage.folder_usage as folder_usage
from Kerniq.storage.folder_usage import account, is_private_path, parse_quota, private_root, purge_older_than


@pytest.fixture(autouse=True)
def _managed_tmp_roots(tmp_path, monkeypatch):
    """Point the managed roots at the test's own tmp folder tree."""
    monkeypatch.setattr(
        folder_usage,
        "managed_roots",
        lambda: [tmp_path / "workspace", tmp_path / "attachments", tmp_path / "downloads"],
    )


def test_unmanaged_folder_counting_is_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(folder_usage, "managed_roots", lambda: [tmp_path / "elsewhere"])
    folder = tmp_path / "my-own-folder"
    folder.mkdir()
    (folder / "big.bin").write_bytes(b"x" * 1024)
    store = tmp_path / "usage.json"
    row = account(folder, store=store)
    assert row["counted"] is False
    assert row["used"] == 0
    assert row["full"] is False
    assert not store.exists(), "unmanaged folders must not be written to the store"
    assert purge_older_than(folder, 30) == 0, "Kerniq never purges user-selected space"


def test_managed_folder_counts_and_purges(tmp_path, monkeypatch):
    monkeypatch.setattr(
        folder_usage, "managed_roots", lambda: [tmp_path / "workspace", tmp_path / "downloads"]
    )
    folder = tmp_path / "workspace"
    folder.mkdir()
    (folder / "a.txt").write_text("hello")
    store = tmp_path / "usage.json"
    first = account(folder, store=store)
    assert first["counted"] is True
    assert store.exists()
    assert first["used"] == 0
    dl = tmp_path / "downloads"
    dl.mkdir()
    old = dl / "old.txt"
    old.write_text("gone")
    os.utime(old, (time.time() - 40 * 86400, time.time() - 40 * 86400))
    assert purge_older_than(dl, 30) == 1


def test_baseline_ignores_files_already_there(tmp_path):
    # The autouse fixture pins the managed roots to tmp_path, so this folder
    # is managed and the baseline rule applies.
    folder = tmp_path / "workspace"
    folder.mkdir()
    (folder / "old.txt").write_text("hello")
    store = tmp_path / "usage.json"
    first = account(folder, store=store)
    assert first["used"] == 0
    assert first["baseline"] == first["current"] > 0
    (folder / "new.txt").write_text("added-by-kerniq")
    second = account(folder, store=store)
    assert second["used"] == len("added-by-kerniq")
    assert second["used"] > 0


def test_shrink_never_goes_negative(tmp_path):
    folder = tmp_path / "workspace"
    folder.mkdir()
    target = folder / "old.txt"
    target.write_text("hello world")
    store = tmp_path / "usage.json"
    account(folder, store=store)
    target.write_text("x")
    again = account(folder, store=store)
    assert again["used"] == 0
    assert again["baseline"] == again["current"]


def test_downloads_purge_removes_only_old_files(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    old = folder / "old.txt"
    fresh = folder / "fresh.txt"
    old.write_text("gone")
    fresh.write_text("stay")
    os.utime(old, (time.time() - 40 * 86400, time.time() - 40 * 86400))
    assert purge_older_than(folder, 30) == 1
    assert not old.exists()
    assert fresh.read_text() == "stay"
    assert purge_older_than(folder, 0) == 0


def test_git_growth_counts_and_original_git_does_not(tmp_path):
    folder = tmp_path / "workspace"
    git = folder / ".git"
    git.mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    store = tmp_path / "usage.json"
    first = account(folder, store=store)
    assert first["used"] == 0
    (git / "objects").mkdir()
    (git / "objects" / "aa").write_text("pack")
    second = account(folder, store=store)
    assert second["used"] == len("pack")


def test_private_bookkeeping_is_hidden():
    assert is_private_path(private_root() / "folder_usage.json")
    assert is_private_path(private_root() / "git_sessions.json")


def test_quota_units():
    assert parse_quota(4, "gb") == 4 * 1024 * 1024 * 1024
    assert parse_quota(8, "mb") == 8 * 1024 * 1024
    assert parse_quota("", "gb") == 4 * 1024 * 1024 * 1024
