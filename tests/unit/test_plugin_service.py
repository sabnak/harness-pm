"""
Unit tests for PluginService orchestration with fake collaborators.
"""

from __future__ import annotations

from collections.abc import Collection
import logging
from pathlib import Path

import pytest

from harness_pm.domain.entities.PluginSource import PluginSource
from harness_pm.domain.entities.ProjectConfig import ProjectConfig
from harness_pm.domain.entities.RepoConfig import RepoConfig
from harness_pm.domain.exceptions import (
    ConfigError,
    PluginNotFoundError,
    UnmanagedPluginConflictError,
    UnsupportedHarnessError,
)
from harness_pm.domain.interfaces.IConfigRepository import IConfigRepository
from harness_pm.domain.interfaces.IGitService import IGitService
from harness_pm.domain.interfaces.IHarnessService import IHarnessService
from harness_pm.domain.services.PluginService import PluginService


class FakeConfigRepository(IConfigRepository):

    _repos: dict[str, RepoConfig]
    _projects: list[ProjectConfig]

    def __init__(
        self,
        repos: dict[str, RepoConfig],
        projects: list[ProjectConfig],
    ) -> None:
        """
        Store static repos and projects for testing

        :param repos:
            Repository map to return
        :param projects:
            Project list to return
        :return:
        """
        self._repos = repos
        self._projects = projects

    def load_repos(self) -> dict[str, RepoConfig]:
        """
        Return configured repositories

        :return:
            Repository map
        """
        return dict(self._repos)

    def load_projects(self, repos: dict[str, RepoConfig]) -> list[ProjectConfig]:
        """
        Return configured projects

        :param repos:
            Known repositories
        :return:
            Project list
        """
        return list(self._projects)


class FakeGitService(IGitService):

    synced_repos: list[RepoConfig]
    validated_excludes: list[Path]
    exclude_updates: list[dict[Path, list[str]]]
    bad_exclude_paths: set[Path]
    _cache_root: Path

    def __init__(self, cache_root: Path, bad_exclude_paths: set[Path] | None = None) -> None:
        """
        Initialize fake git service tracking all invocations

        :param cache_root:
            Fake cache root directory
        :param bad_exclude_paths:
            Project paths for which validate_exclude raises ConfigError
        :return:
        """
        self._cache_root = cache_root
        self.synced_repos = []
        self.validated_excludes = []
        self.exclude_updates = []
        self.bad_exclude_paths = bad_exclude_paths or set()

    def get_repo_dir(self, repo_name: str) -> Path:
        """
        Return fake cache directory for repo_name

        :param repo_name:
            Repository name
        :return:
            Fake local cache path
        """
        return self._cache_root / repo_name

    def sync_repos(self, repos: list[RepoConfig]) -> None:
        """
        Record synchronized repositories

        :param repos:
            Repositories to sync
        :return:
        """
        self.synced_repos.extend(repos)

    def validate_exclude(self, project_path: Path) -> None:
        """
        Record exclude validation and raise ConfigError for configured bad paths

        :param project_path:
            Project root path
        :return:
        """
        self.validated_excludes.append(project_path)
        if project_path in self.bad_exclude_paths:
            raise ConfigError(f"Malformed exclude markers at {project_path}")

    def update_excludes(self, project_excludes: dict[Path, list[str]]) -> None:
        """
        Record batch exclude updates

        :param project_excludes:
            Mapping of project path to exclude paths
        :return:
        """
        self.exclude_updates.append(dict(project_excludes))


class FakeHarnessService(IHarnessService):

    discovered_calls: list[tuple[str, Path]]
    deployed_calls: list[tuple[Path, dict[str, PluginSource]]]
    _catalog: dict[str, dict[str, PluginSource]]
    _exclude_prefix: str
    _conflict_projects: set[Path]

    def __init__(
        self,
        exclude_prefix: str,
        catalog: dict[str, dict[str, PluginSource]] | None = None,
        conflict_projects: set[Path] | None = None,
    ) -> None:
        """
        Initialize fake harness strategy recording calls

        :param exclude_prefix:
            Prefix used for get_exclude_paths
        :param catalog:
            Mapping of repo_name -> plugin_name -> PluginSource
        :param conflict_projects:
            Project paths where validate_project_deploy raises UnmanagedPluginConflictError
        :return:
        """
        self._exclude_prefix = exclude_prefix
        self._catalog = catalog or {}
        self._conflict_projects = conflict_projects or set()
        self.discovered_calls = []
        self.deployed_calls = []

    def discover_repo_plugins(
        self,
        repo_name: str,
        repo_dir: Path,
    ) -> dict[str, PluginSource]:
        """
        Record discovery call and return configured catalog entries

        :param repo_name:
            Repository name
        :param repo_dir:
            Cached repository directory
        :return:
            Mapping of plugin name to PluginSource
        """
        self.discovered_calls.append((repo_name, repo_dir))
        return dict(self._catalog.get(repo_name, {}))

    def validate_project_deploy(
        self,
        project_path: Path,
        plugin_names: Collection[str],
    ) -> None:
        """
        Raise UnmanagedPluginConflictError when project_path is configured as conflicting

        :param project_path:
            Target project path
        :param plugin_names:
            Requested plugin names
        :return:
        """
        if project_path in self._conflict_projects:
            raise UnmanagedPluginConflictError(
                f"Unmanaged conflict at {project_path} for {sorted(plugin_names)}"
            )

    def deploy_project(
        self,
        project_path: Path,
        desired: dict[str, PluginSource],
    ) -> None:
        """
        Record deployed plugins for project_path

        :param project_path:
            Target project path
        :param desired:
            Desired plugin map
        :return:
        """
        self.deployed_calls.append((project_path, dict(desired)))

    def get_exclude_paths(self, plugin_names: list[str]) -> list[str]:
        """
        Return fake exclude paths prefixed with _exclude_prefix

        :param plugin_names:
            Deployed plugin names
        :return:
            Sorted list of exclude paths
        """
        return [f"{self._exclude_prefix}/{name}/" for name in sorted(plugin_names)]


def _silent_logger() -> logging.Logger:
    """
    Create a silent test logger

    :return:
        Logger with NullHandler
    """
    logger = logging.getLogger("test_plugin_service")
    logger.addHandler(logging.NullHandler())
    return logger


def test_preflight_rejects_unsupported_harness_before_git_or_deploy(tmp_path: Path) -> None:
    """
    Unsupported harness fails in pre-flight before sync_repos or deploy_project runs

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    proj = tmp_path / "proj"
    proj.mkdir()
    repos = {"r1": RepoConfig(name="r1", url="https://example.com/r1.git")}
    projects = [ProjectConfig(path=proj, plugins={"Claude Code": {"r1": ["rm"]}})]
    git_service = FakeGitService(tmp_path / "cache")
    agy = FakeHarnessService(".agents/plugins")
    service = PluginService(
        harnesses={"AGY": agy},
        config_repository=FakeConfigRepository(repos, projects),
        git_service=git_service,
        logger=_silent_logger(),
    )

    with pytest.raises(UnsupportedHarnessError, match="Claude Code"):
        service.sync()

    assert git_service.synced_repos == []
    assert agy.deployed_calls == []


def test_preflight_rejects_missing_project_bad_exclude_and_second_project_conflict(
    tmp_path: Path,
) -> None:
    """
    Missing project dirs, bad exclude markers, and unmanaged conflicts on project #2 fail before git sync

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    repos = {"r1": RepoConfig(name="r1", url="https://example.com/r1.git")}
    missing_proj = tmp_path / "does-not-exist"
    git_missing = FakeGitService(tmp_path / "cache")
    agy_missing = FakeHarnessService(".agents/plugins")
    PluginService(
        harnesses={"AGY": agy_missing},
        config_repository=FakeConfigRepository(
            repos,
            [ProjectConfig(path=missing_proj, plugins={"AGY": {"r1": ["rm"]}})],
        ),
        git_service=git_missing,
        logger=_silent_logger(),
    )
    with pytest.raises(ConfigError, match="does not exist"):
        PluginService(
            harnesses={"AGY": agy_missing},
            config_repository=FakeConfigRepository(
                repos,
                [ProjectConfig(path=missing_proj, plugins={"AGY": {"r1": ["rm"]}})],
            ),
            git_service=git_missing,
            logger=_silent_logger(),
        ).sync()
    assert git_missing.synced_repos == []

    p1 = tmp_path / "p1"
    p2 = tmp_path / "p2"
    p1.mkdir()
    p2.mkdir()

    git_bad_exclude = FakeGitService(tmp_path / "cache", bad_exclude_paths={p2})
    agy_bad_exclude = FakeHarnessService(".agents/plugins")
    with pytest.raises(ConfigError, match="Malformed exclude"):
        PluginService(
            harnesses={"AGY": agy_bad_exclude},
            config_repository=FakeConfigRepository(
                repos,
                [
                    ProjectConfig(path=p1, plugins={"AGY": {"r1": ["rm"]}}),
                    ProjectConfig(path=p2, plugins={"AGY": {"r1": ["rm"]}}),
                ],
            ),
            git_service=git_bad_exclude,
            logger=_silent_logger(),
        ).sync()
    assert git_bad_exclude.synced_repos == []
    assert agy_bad_exclude.deployed_calls == []

    git_conflict = FakeGitService(tmp_path / "cache")
    agy_conflict = FakeHarnessService(".agents/plugins", conflict_projects={p2})
    with pytest.raises(UnmanagedPluginConflictError, match="Unmanaged conflict"):
        PluginService(
            harnesses={"AGY": agy_conflict},
            config_repository=FakeConfigRepository(
                repos,
                [
                    ProjectConfig(path=p1, plugins={"AGY": {"r1": ["rm"]}}),
                    ProjectConfig(path=p2, plugins={"AGY": {"r1": ["rm"]}}),
                ],
            ),
            git_service=git_conflict,
            logger=_silent_logger(),
        ).sync()
    assert git_conflict.synced_repos == []
    assert agy_conflict.deployed_calls == []


def test_scoped_discovery_stale_pruning_and_multi_harness_exclude_batching(
    tmp_path: Path,
) -> None:
    """
    Discovery queries only requested (harness, repo) pairs, omitted harnesses prune, and excludes batch once

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    p1 = tmp_path / "p1"
    p2 = tmp_path / "p2"
    p1.mkdir()
    p2.mkdir()
    repos = {
        "r1": RepoConfig(name="r1", url="https://example.com/r1.git"),
        "r2": RepoConfig(name="r2", url="https://example.com/r2.git"),
        "unused": RepoConfig(name="unused", url="https://example.com/unused.git"),
    }
    rm_src = PluginSource(repo_name="r1", plugin_name="rm", source_dir=tmp_path / "s1")
    beta_src = PluginSource(repo_name="r2", plugin_name="beta", source_dir=tmp_path / "s2")

    agy = FakeHarnessService(".agents/plugins", catalog={"r1": {"rm": rm_src}})
    other = FakeHarnessService(".other/plugins", catalog={"r2": {"beta": beta_src}})
    git_service = FakeGitService(tmp_path / "cache")

    projects = [
        ProjectConfig(
            path=p1,
            plugins={
                "AGY": {"r1": ["rm"]},
                "OTHER": {"r2": ["beta"]},
            },
        ),
        ProjectConfig(path=p2, plugins={}),
    ]
    service = PluginService(
        harnesses={"AGY": agy, "OTHER": other},
        config_repository=FakeConfigRepository(repos, projects),
        git_service=git_service,
        logger=_silent_logger(),
    )

    service.sync()

    assert [repo.name for repo in git_service.synced_repos] == ["r1", "r2"]
    assert [repo_name for repo_name, _ in agy.discovered_calls] == ["r1"]
    assert [repo_name for repo_name, _ in other.discovered_calls] == ["r2"]
    assert agy.deployed_calls == [(p1, {"rm": rm_src}), (p2, {})]
    assert other.deployed_calls == [(p1, {"beta": beta_src}), (p2, {})]
    assert git_service.exclude_updates == [
        {
            p1: [".agents/plugins/rm/", ".other/plugins/beta/"],
            p2: [],
        }
    ]


def test_missing_plugin_raises_before_any_project_deploy(tmp_path: Path) -> None:
    """
    PluginNotFoundError stops sync before any deploy_project call executes

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    p1 = tmp_path / "p1"
    p1.mkdir()
    repos = {"r1": RepoConfig(name="r1", url="https://example.com/r1.git")}
    projects = [ProjectConfig(path=p1, plugins={"AGY": {"r1": ["ghost"]}})]
    agy = FakeHarnessService(".agents/plugins", catalog={"r1": {}})
    git_service = FakeGitService(tmp_path / "cache")
    service = PluginService(
        harnesses={"AGY": agy},
        config_repository=FakeConfigRepository(repos, projects),
        git_service=git_service,
        logger=_silent_logger(),
    )

    with pytest.raises(PluginNotFoundError, match="ghost"):
        service.sync()

    assert agy.deployed_calls == []
    assert git_service.exclude_updates == []
