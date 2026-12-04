"""
Unit tests for stateless utility modules under harness_pm.utils.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import Any

import pytest

from harness_pm.utils.filesystem import (
    install_directory_with_rollback,
    read_json_file,
    remove_directory,
    write_text_atomic,
)
from harness_pm.utils.git_exclude import (
    EXCLUDE_END_MARKER,
    EXCLUDE_START_MARKER,
    build_updated_exclude_content,
    resolve_exclude_path,
)
from harness_pm.utils.validation import (
    sanitize_text_credentials,
    sanitize_url,
    validate_safe_name,
)


@pytest.mark.parametrize("valid_name", ["rm", "team-plugins", "v1.0_beta", "@common"])
def test_validate_safe_name_accepts_safe_identifiers(valid_name: str) -> None:
    """
    Valid filesystem-safe identifiers are returned unchanged

    :param valid_name:
        Safe identifier sample
    :return:
    """
    assert validate_safe_name(valid_name, "Plugin name") == valid_name


@pytest.mark.parametrize(
    "bad_value",
    [123, None, "", "   ", " leading", "trailing ", ".", "..", "a/b", "a\\b", "a\x00b"],
)
def test_validate_safe_name_rejects_unsafe_values(bad_value: Any) -> None:
    """
    Unsafe names, non-strings, traversal tokens, and padded values raise ValueError

    :param bad_value:
        Invalid identifier sample
    :return:
    """
    with pytest.raises(ValueError):
        validate_safe_name(bad_value, "Plugin name")


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("https://user:secret@example.com/org/repo.git", "https://example.com/org/repo.git"),
        ("http://ghp_token@example.com:8080/repo.git", "http://example.com:8080/repo.git"),
        ("ssh://user:pass@example.com:22/org/repo.git", "ssh://example.com:22/org/repo.git"),
        ("user:secret@example.com:org/repo.git", "example.com:org/repo.git"),
        ("git@example.com:org/repo.git", "git@example.com:org/repo.git"),
        ("https://example.com/org/repo.git", "https://example.com/org/repo.git"),
        ("C:\\Users\\dev\\repo", "C:\\Users\\dev\\repo"),
        ("/tmp/local/repo", "/tmp/local/repo"),
    ],
)
def test_sanitize_url_strips_userinfo_without_breaking_clean_urls(
    raw_url: str,
    expected: str,
) -> None:
    """
    sanitize_url removes embedded credentials while preserving clean URLs and paths

    :param raw_url:
        Input URL or path
    :param expected:
        Expected sanitized result
    :return:
    """
    assert sanitize_url(raw_url) == expected


def test_sanitize_text_credentials_redacts_embedded_urls() -> None:
    """
    Free-form error text has embedded URL credentials stripped

    :return:
    """
    raw = (
        "fatal: could not read from 'https://alice:s3cr3t@example.com/r.git' "
        "or 'bob:pw@git.local:org/r.git'"
    )
    sanitized = sanitize_text_credentials(raw)
    assert "s3cr3t" not in sanitized
    assert "pw" not in sanitized
    assert "https://example.com/r.git" in sanitized
    assert "git.local:org/r.git" in sanitized


def test_remove_directory_deletes_readonly_files(tmp_path: Path) -> None:
    """
    remove_directory deletes trees containing read-only files

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    target = tmp_path / "tree"
    nested = target / "sub" / "locked.txt"
    nested.parent.mkdir(parents=True)
    nested.write_text("readonly", encoding="utf-8")
    os.chmod(nested, stat.S_IREAD)

    remove_directory(target)

    assert not target.exists()


def test_read_json_file_reads_valid_and_raises_on_missing_or_invalid(tmp_path: Path) -> None:
    """
    read_json_file parses valid UTF-8 JSON and raises stdlib errors when missing or invalid

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    valid = tmp_path / "ok.json"
    valid.write_text('{"a": 1}\n', encoding="utf-8")
    assert read_json_file(valid) == {"a": 1}

    with pytest.raises(FileNotFoundError):
        read_json_file(tmp_path / "missing.json")

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        read_json_file(broken)


def test_write_text_atomic_replaces_content_without_leftover_temp_files(tmp_path: Path) -> None:
    """
    write_text_atomic replaces target contents cleanly leaving no temporary files

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    target = tmp_path / "sub" / "exclude"
    write_text_atomic(target, "first\n")
    assert target.read_text(encoding="utf-8") == "first\n"

    write_text_atomic(target, "second\n")
    assert target.read_text(encoding="utf-8") == "second\n"
    assert [child.name for child in target.parent.iterdir()] == ["exclude"]


def test_install_directory_with_rollback_swaps_and_cleans_backup(tmp_path: Path) -> None:
    """
    Normal replacement installs new files, writes marker, skips .git, and deletes backup

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    source = tmp_path / "source"
    (source / ".git").mkdir(parents=True)
    (source / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (source / "plugin.json").write_text('{"name": "rm"}\n', encoding="utf-8")
    (source / "v2.txt").write_text("new", encoding="utf-8")

    target = tmp_path / "plugins" / "rm"
    target.mkdir(parents=True)
    (target / "old.txt").write_text("old", encoding="utf-8")

    payload = {"managed_by": "harness-pm", "repo": "r1", "plugin": "rm"}
    install_directory_with_rollback(source, target, ".harness-pm-managed", payload)

    assert (target / "v2.txt").read_text(encoding="utf-8") == "new"
    assert not (target / "old.txt").exists()
    assert not (target / ".git").exists()
    assert json.loads((target / ".harness-pm-managed").read_text(encoding="utf-8")) == payload
    assert [child.name for child in target.parent.iterdir()] == ["rm"]


def test_install_directory_with_rollback_restores_target_on_swap_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    If moving staged directory into place fails, the displaced backup is restored

    :param tmp_path:
        Pytest temporary directory
    :param monkeypatch:
        Pytest monkeypatch fixture
    :return:
    """
    source = tmp_path / "source"
    source.mkdir()
    (source / "v2.txt").write_text("new", encoding="utf-8")

    target = tmp_path / "plugins" / "rm"
    target.mkdir(parents=True)
    (target / "v1.txt").write_text("old", encoding="utf-8")

    real_rename = os.rename
    calls = 0

    def _flaky_rename(src: Any, dst: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated swap lock")
        real_rename(src, dst)

    monkeypatch.setattr(os, "rename", _flaky_rename)
    with pytest.raises(OSError, match="simulated swap lock"):
        install_directory_with_rollback(
            source,
            target,
            ".harness-pm-managed",
            {"managed_by": "harness-pm", "repo": "r1", "plugin": "rm"},
        )

    assert (target / "v1.txt").read_text(encoding="utf-8") == "old"
    assert [child.name for child in target.parent.iterdir()] == ["rm"]


def test_install_directory_with_rollback_preserves_backup_on_double_fault(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    If both swap and rollback rename fail, the backup directory is preserved on disk

    :param tmp_path:
        Pytest temporary directory
    :param monkeypatch:
        Pytest monkeypatch fixture
    :return:
    """
    source = tmp_path / "source"
    source.mkdir()
    (source / "v2.txt").write_text("new", encoding="utf-8")

    target = tmp_path / "plugins" / "rm"
    target.mkdir(parents=True)
    (target / "v1.txt").write_text("old", encoding="utf-8")

    real_rename = os.rename
    calls = 0

    def _double_fault_rename(src: Any, dst: Any) -> None:
        nonlocal calls
        calls += 1
        if calls >= 2:
            raise OSError(f"simulated failure #{calls}")
        real_rename(src, dst)

    monkeypatch.setattr(os, "rename", _double_fault_rename)
    with pytest.raises(OSError, match="simulated failure #2"):
        install_directory_with_rollback(
            source,
            target,
            ".harness-pm-managed",
            {"managed_by": "harness-pm", "repo": "r1", "plugin": "rm"},
        )

    remaining = [child for child in target.parent.iterdir()]
    assert len(remaining) == 1
    assert remaining[0].name.startswith(".harness-pm-backup-rm-")
    assert (remaining[0] / "v1.txt").read_text(encoding="utf-8") == "old"


def test_resolve_exclude_path_handles_regular_nongit_and_worktree(tmp_path: Path) -> None:
    """
    resolve_exclude_path resolves standard repos, returns None for non-git, and follows commondir

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert resolve_exclude_path(non_git) is None

    regular = tmp_path / "regular"
    (regular / ".git").mkdir(parents=True)
    assert resolve_exclude_path(regular) == (regular / ".git" / "info" / "exclude").resolve()

    common_git = tmp_path / "main" / ".git"
    worktree_gitdir = common_git / "worktrees" / "wt1"
    worktree_gitdir.mkdir(parents=True)
    (worktree_gitdir / "commondir").write_text("../..\n", encoding="utf-8")
    worktree_root = tmp_path / "wt1"
    worktree_root.mkdir()
    (worktree_root / ".git").write_text(f"gitdir: {worktree_gitdir}\n", encoding="utf-8")

    assert resolve_exclude_path(worktree_root) == (common_git / "info" / "exclude").resolve()


def test_build_updated_exclude_content_updates_cleans_and_validates_markers() -> None:
    """
    build_updated_exclude_content patches in place, cleans empty blocks, and rejects bad markers

    :return:
    """
    initial = "# custom\nfoo.tmp\n"
    added = build_updated_exclude_content(initial, [".agents/plugins/rm/", ".agents/plugins/prod/"])
    assert "# custom\nfoo.tmp\n" in added
    assert (
        f"{EXCLUDE_START_MARKER}\n.agents/plugins/prod/\n.agents/plugins/rm/\n{EXCLUDE_END_MARKER}\n"
        in added
    )

    updated = build_updated_exclude_content(added, [".agents/plugins/rm/"])
    assert ".agents/plugins/prod/" not in updated
    assert ".agents/plugins/rm/" in updated

    cleaned = build_updated_exclude_content(updated, [])
    assert EXCLUDE_START_MARKER not in cleaned
    assert EXCLUDE_END_MARKER not in cleaned
    assert "foo.tmp" in cleaned

    assert build_updated_exclude_content(initial, []) == initial

    with pytest.raises(ValueError, match="Malformed"):
        build_updated_exclude_content(f"{EXCLUDE_START_MARKER}\n.agents/plugins/rm/\n", [])

    with pytest.raises(ValueError, match="Reversed"):
        build_updated_exclude_content(
            f"{EXCLUDE_END_MARKER}\n.agents/plugins/rm/\n{EXCLUDE_START_MARKER}\n",
            [],
        )
