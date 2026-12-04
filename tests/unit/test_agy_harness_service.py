"""
Unit tests for AgyHarnessService discovery, validation, deployment, and exclude paths.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from harness_pm.domain.entities.PluginSource import PluginSource
from harness_pm.domain.exceptions import (
    ConfigError,
    HarnessPmError,
    PluginCollisionError,
    UnmanagedPluginConflictError,
)
from harness_pm.domain.services.harnesses.AgyHarnessService import (
    AgyHarnessService,
    MARKER_FILE_NAME,
)
from tests.conftest import GitTestHelper


def _make_service() -> AgyHarnessService:
    """
    Construct an AgyHarnessService with a silent test logger

    :return:
        AgyHarnessService instance
    """
    logger = logging.getLogger("test_agy_harness_service")
    logger.addHandler(logging.NullHandler())
    return AgyHarnessService(logger=logger)


def test_discovery_finds_native_plugins_and_ignores_foreign_manifests(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Discovery finds nested plugin.json and .antigravity-plugin/plugin.json and ignores .claude-plugin

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    repo_dir = tmp_path / "repo"
    git_helper.create_sample_plugin_repo(repo_dir)
    service = _make_service()

    plugins = service.discover_repo_plugins("main", repo_dir)

    assert set(plugins.keys()) == {"rm", "prod"}
    assert plugins["rm"].source_dir == repo_dir / "pm" / "rm"
    assert plugins["prod"].source_dir == repo_dir / "dev" / "prod"


def test_discovery_rejects_duplicate_plugin_id_and_invalid_manifest_name(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Duplicate plugin IDs raise PluginCollisionError; non-None empty names raise ConfigError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    service = _make_service()

    dup_repo = tmp_path / "dup-repo"
    git_helper.write_json(dup_repo / "a" / "plugin.json", {"name": "same"})
    git_helper.write_json(dup_repo / "b" / "plugin.json", {"name": "same"})
    with pytest.raises(PluginCollisionError, match="same"):
        service.discover_repo_plugins("repo", dup_repo)

    empty_name_repo = tmp_path / "empty-name-repo"
    git_helper.write_json(empty_name_repo / "fallback-dir" / "plugin.json", {"name": ""})
    with pytest.raises(ConfigError, match="non-empty string"):
        service.discover_repo_plugins("repo", empty_name_repo)

    none_name_repo = tmp_path / "none-name-repo"
    git_helper.write_json(none_name_repo / "folder-id" / "plugin.json", {"name": None})
    discovered = service.discover_repo_plugins("repo", none_name_repo)
    assert list(discovered.keys()) == ["folder-id"]


def test_get_exclude_paths_returns_sorted_posix_paths() -> None:
    """
    get_exclude_paths returns sorted relative POSIX paths under .agents/plugins/

    :return:
    """
    service = _make_service()
    assert service.get_exclude_paths(["rm", "prod"]) == [
        ".agents/plugins/prod/",
        ".agents/plugins/rm/",
    ]
    assert service.get_exclude_paths([]) == []


def test_validate_project_deploy_detects_conflicts_files_and_dangling_symlinks(
    tmp_path: Path,
    git_helper: GitTestHelper,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Pre-flight rejects regular-file .agents, unmanaged dirs, and dangling symlinks

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param monkeypatch:
        Pytest monkeypatch fixture
    :return:
    """
    service = _make_service()

    file_agents_proj = tmp_path / "file-agents"
    file_agents_proj.mkdir()
    (file_agents_proj / ".agents").write_text("not a dir", encoding="utf-8")
    with pytest.raises(ConfigError, match="Expected directory"):
        service.validate_project_deploy(file_agents_proj, ["rm"])

    unmanaged_proj = tmp_path / "unmanaged"
    git_helper.write_json(
        unmanaged_proj / ".agents" / "plugins" / "rm" / "plugin.json",
        {"name": "rm"},
    )
    with pytest.raises(UnmanagedPluginConflictError, match="unmanaged"):
        service.validate_project_deploy(unmanaged_proj, ["rm"])

    managed_proj = tmp_path / "managed"
    git_helper.write_json(
        managed_proj / ".agents" / "plugins" / "rm" / MARKER_FILE_NAME,
        {"managed_by": "harness-pm", "repo": "r1", "plugin": "rm"},
    )
    service.validate_project_deploy(managed_proj, ["rm"])

    symlink_proj = tmp_path / "symlink-proj"
    plugins_dir = symlink_proj / ".agents" / "plugins"
    plugins_dir.mkdir(parents=True)
    dangling_target = plugins_dir / "rm"
    try:
        os.symlink(tmp_path / "nonexistent-target", dangling_target)
    except OSError:
        real_is_symlink = Path.is_symlink

        def _fake_is_symlink(self: Path) -> bool:
            if self == dangling_target:
                return True
            return real_is_symlink(self)

        monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)

    with pytest.raises(UnmanagedPluginConflictError, match="unmanaged"):
        service.validate_project_deploy(symlink_proj, ["rm"])


def test_deploy_project_installs_prunes_skips_empty_dir_and_wraps_oserror(
    tmp_path: Path,
    git_helper: GitTestHelper,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    deploy_project writes exact marker payload, removes stale managed plugins, and wraps OSError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param monkeypatch:
        Pytest monkeypatch fixture
    :return:
    """
    service = _make_service()

    empty_proj = tmp_path / "empty-proj"
    empty_proj.mkdir()
    service.deploy_project(empty_proj, {})
    assert not (empty_proj / ".agents").exists()

    source_dir = tmp_path / "src-rm"
    git_helper.write_json(source_dir / "plugin.json", {"name": "rm"})
    plugin = PluginSource(repo_name="repo-a", plugin_name="rm", source_dir=source_dir)

    proj = tmp_path / "proj"
    git_helper.write_json(
        proj / ".agents" / "plugins" / "stale" / MARKER_FILE_NAME,
        {"managed_by": "harness-pm", "repo": "repo-a", "plugin": "stale"},
    )
    git_helper.write_json(
        proj / ".agents" / "plugins" / "manual" / "plugin.json",
        {"name": "manual"},
    )

    service.deploy_project(proj, {"rm": plugin})

    marker_path = proj / ".agents" / "plugins" / "rm" / MARKER_FILE_NAME
    assert json.loads(marker_path.read_text(encoding="utf-8")) == {
        "managed_by": "harness-pm",
        "repo": "repo-a",
        "plugin": "rm",
    }
    assert not (proj / ".agents" / "plugins" / "stale").exists()
    assert (proj / ".agents" / "plugins" / "manual" / "plugin.json").is_file()

    def _raise_oserror(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(
        "harness_pm.domain.services.harnesses.AgyHarnessService.install_directory_with_rollback",
        _raise_oserror,
    )
    with pytest.raises(HarnessPmError, match="Failed to deploy plugin 'rm'"):
        service.deploy_project(proj, {"rm": plugin})
