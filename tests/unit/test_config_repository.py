"""
Unit tests for ConfigRepository structural and cross-entity validation.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from harness_pm.core.Config import Config
from harness_pm.domain.exceptions import ConfigError, PluginCollisionError
from harness_pm.domain.repositories.ConfigRepository import ConfigRepository
from tests.conftest import GitTestHelper


def test_config_rejects_duplicate_repo_names(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Duplicate repository names in repos.json must raise ConfigError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    git_helper.write_json(
        tmp_path / "repos.json",
        [
            {"name": "dup", "url": "https://example.com/a.git"},
            {"name": "dup", "url": "https://example.com/b.git"},
        ],
    )
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    with pytest.raises(ConfigError, match="Duplicate repository name"):
        repo.load_repos()


def test_config_rejects_unknown_repo_reference(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Referencing an undeclared repository in projects.json must raise ConfigError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    git_helper.write_json(
        tmp_path / "repos.json",
        [{"name": "r1", "url": "https://example.com/r1.git"}],
    )
    git_helper.write_json(
        tmp_path / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"missing-repo": ["rm"]}}}],
    )
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    repos = repo.load_repos()
    with pytest.raises(ConfigError, match="Unknown repository"):
        repo.load_projects(repos)


def test_config_rejects_same_and_cross_repo_plugin_collisions(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Duplicate plugin names within one repo list or across repos raise PluginCollisionError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    git_helper.write_json(
        tmp_path / "repos.json",
        [
            {"name": "r1", "url": "https://example.com/r1.git"},
            {"name": "r2", "url": "https://example.com/r2.git"},
        ],
    )
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    repos = repo.load_repos()

    git_helper.write_json(
        tmp_path / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"r1": ["rm"], "r2": ["rm"]}}}],
    )
    with pytest.raises(PluginCollisionError, match="rm"):
        repo.load_projects(repos)

    git_helper.write_json(
        tmp_path / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"r1": ["rm", "rm"]}}}],
    )
    with pytest.raises(PluginCollisionError, match="rm"):
        repo.load_projects(repos)


def test_config_rejects_relative_and_duplicate_project_paths(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Relative or OS-normalized duplicate project paths in projects.json raise ConfigError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    git_helper.write_json(tmp_path / "repos.json", [])
    git_helper.write_json(
        tmp_path / "projects.json",
        [{"path": "relative/dir", "plugins": {}}],
    )
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    repos = repo.load_repos()
    with pytest.raises(ConfigError, match="absolute path"):
        repo.load_projects(repos)

    proj = tmp_path / "proj"
    proj.mkdir()
    alias_path = proj / "."
    git_helper.write_json(
        tmp_path / "projects.json",
        [{"path": str(proj), "plugins": {}}, {"path": str(alias_path), "plugins": {}}],
    )
    with pytest.raises(ConfigError, match="Duplicate project path"):
        repo.load_projects(repos)


def test_config_wraps_malformed_json_and_pydantic_validation_errors(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    Malformed JSON, missing files, and Pydantic field validation failures raise ConfigError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    with pytest.raises(ConfigError, match="Failed to read config file"):
        repo.load_repos()

    (tmp_path / "repos.json").write_text("{invalid json", encoding="utf-8")
    with pytest.raises(ConfigError, match="Failed to read config file"):
        repo.load_repos()

    git_helper.write_json(tmp_path / "repos.json", {"not": "a list"})
    with pytest.raises(ConfigError, match="JSON array"):
        repo.load_repos()

    git_helper.write_json(
        tmp_path / "repos.json",
        [{"name": "../escape", "url": "https://example.com/a.git"}],
    )
    with pytest.raises(ConfigError, match="Invalid repository entry"):
        repo.load_repos()

    git_helper.write_json(
        tmp_path / "repos.json",
        [{"name": "r1", "url": "   "}],
    )
    with pytest.raises(ConfigError, match="Invalid repository entry"):
        repo.load_repos()


def test_config_accepts_arbitrary_structurally_valid_harness_names(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> None:
    """
    ConfigRepository is harness-agnostic and accepts structurally valid harness keys

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
    """
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    git_helper.write_json(
        tmp_path / "repos.json",
        [{"name": "r1", "url": "https://example.com/r1.git"}],
    )
    git_helper.write_json(
        tmp_path / "projects.json",
        [
            {
                "path": str(project_dir),
                "plugins": {
                    "AGY": {"r1": ["rm"]},
                    "Claude Code": {"r1": ["rm"]},
                },
            }
        ],
    )
    repo = ConfigRepository(config=Config(home_dir=tmp_path))
    repos = repo.load_repos()
    projects = repo.load_projects(repos)
    assert len(projects) == 1
    assert set(projects[0].plugins.keys()) == {"AGY", "Claude Code"}
