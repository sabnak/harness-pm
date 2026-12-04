"""
Orchestrator facade coordinating config loading, pre-flight checks, git sync, and deployment.
"""

from __future__ import annotations

from logging import Logger
from pathlib import Path

from dependency_injector.wiring import Provide

from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.domain.entities.PluginSource import PluginSource
from harness_pm.domain.entities.ProjectConfig import ProjectConfig
from harness_pm.domain.entities.RepoConfig import RepoConfig
from harness_pm.domain.exceptions import (
    ConfigError,
    PluginNotFoundError,
    UnsupportedHarnessError,
)
from harness_pm.domain.interfaces.IConfigRepository import IConfigRepository
from harness_pm.domain.interfaces.IGitService import IGitService
from harness_pm.domain.interfaces.IHarnessService import IHarnessService
from harness_pm.domain.interfaces.IPluginService import IPluginService


class PluginService(IPluginService):

    _harnesses: dict[str, IHarnessService]
    _config_repository: IConfigRepository
    _git_service: IGitService
    _logger: Logger

    def __init__(
        self,
        harnesses: dict[str, IHarnessService],
        config_repository: IConfigRepository = Provide[DIContainer.config_repository],
        git_service: IGitService = Provide[DIContainer.git_service],
        logger: Logger = Provide[DIContainer.logger],
    ) -> None:
        """
        Initialize plugin orchestrator with harness strategies and DI collaborators

        :param harnesses:
            Mapping of harness identifier to IHarnessService strategy
        :param config_repository:
            Configuration repository injected via DIContainer
        :param git_service:
            Git synchronization and exclude service injected via DIContainer
        :param logger:
            Logger instance injected via DIContainer
        :return:
        """
        self._harnesses = dict(harnesses)
        self._config_repository = config_repository
        self._git_service = git_service
        self._logger = logger

    def sync(self) -> None:
        """
        Execute fail-fast validation, repository sync, plugin discovery, and deployment

        :return:
        """
        repos = self._config_repository.load_repos()
        projects = self._config_repository.load_projects(repos)
        self._run_preflight(projects)
        referenced_pairs = self._collect_referenced_pairs(projects)
        used_repos = self._collect_used_repos(repos, referenced_pairs)
        self._git_service.sync_repos(used_repos)
        catalog = self._discover_plugins(referenced_pairs)
        planned = [
            (project, self._resolve_project_plugins(project, catalog))
            for project in projects
        ]
        self._apply_plan(planned)

    def _run_preflight(self, projects: list[ProjectConfig]) -> None:
        """
        Validate all harnesses, project paths, exclude markers, and deploy conflicts

        :param projects:
            Loaded project configurations
        :return:
        """
        for project in projects:
            for harness_name in project.plugins:
                if harness_name not in self._harnesses:
                    supported = ", ".join(sorted(self._harnesses))
                    raise UnsupportedHarnessError(
                        f"Unsupported harness {harness_name!r} in project {project.path}. "
                        f"Supported harnesses: {supported}."
                    )
            if not project.path.is_dir():
                raise ConfigError(
                    f"Project path does not exist or is not a directory: {project.path}"
                )
            self._git_service.validate_exclude(project.path)
            for harness_name, repo_map in project.plugins.items():
                plugin_names = [
                    name
                    for names in repo_map.values()
                    for name in names
                ]
                if plugin_names:
                    self._harnesses[harness_name].validate_project_deploy(
                        project.path,
                        plugin_names,
                    )

    def _collect_referenced_pairs(
        self,
        projects: list[ProjectConfig],
    ) -> list[tuple[str, str]]:
        """
        Collect ordered unique (harness_name, repo_name) pairs with non-empty plugin requests

        :param projects:
            Loaded project configurations
        :return:
            Ordered list of referenced (harness_name, repo_name) pairs
        """
        pairs: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for project in projects:
            for harness_name, repo_map in project.plugins.items():
                for repo_name, plugin_names in repo_map.items():
                    pair = (harness_name, repo_name)
                    if plugin_names and pair not in seen:
                        seen.add(pair)
                        pairs.append(pair)
        return pairs

    def _collect_used_repos(
        self,
        repos: dict[str, RepoConfig],
        referenced_pairs: list[tuple[str, str]],
    ) -> list[RepoConfig]:
        """
        Return ordered unique RepoConfig entries referenced by at least one plugin

        :param repos:
            All configured repositories
        :param referenced_pairs:
            Referenced (harness_name, repo_name) pairs
        :return:
            Ordered list of used RepoConfig entries
        """
        used: list[RepoConfig] = []
        seen: set[str] = set()
        for _, repo_name in referenced_pairs:
            if repo_name not in seen:
                seen.add(repo_name)
                used.append(repos[repo_name])
        return used

    def _discover_plugins(
        self,
        referenced_pairs: list[tuple[str, str]],
    ) -> dict[tuple[str, str], dict[str, PluginSource]]:
        """
        Discover plugins strictly for referenced (harness_name, repo_name) pairs

        :param referenced_pairs:
            Referenced (harness_name, repo_name) pairs
        :return:
            Mapping of (harness_name, repo_name) -> plugin_name -> PluginSource
        """
        catalog: dict[tuple[str, str], dict[str, PluginSource]] = {}
        for harness_name, repo_name in referenced_pairs:
            repo_dir = self._git_service.get_repo_dir(repo_name)
            harness = self._harnesses[harness_name]
            catalog[(harness_name, repo_name)] = harness.discover_repo_plugins(
                repo_name,
                repo_dir,
            )
        return catalog

    def _resolve_project_plugins(
        self,
        project: ProjectConfig,
        catalog: dict[tuple[str, str], dict[str, PluginSource]],
    ) -> dict[str, dict[str, PluginSource]]:
        """
        Resolve desired PluginSource map per registered harness for one project

        :param project:
            Project configuration
        :param catalog:
            Discovered plugins keyed by (harness_name, repo_name)
        :return:
            Mapping of harness_name -> plugin_name -> PluginSource
        """
        resolved: dict[str, dict[str, PluginSource]] = {}
        for harness_name in sorted(self._harnesses):
            desired: dict[str, PluginSource] = {}
            repo_map = project.plugins.get(harness_name, {})
            for repo_name, plugin_names in repo_map.items():
                repo_plugins = catalog.get((harness_name, repo_name), {})
                for plugin_name in plugin_names:
                    if plugin_name not in repo_plugins:
                        raise PluginNotFoundError(
                            f"Plugin {plugin_name!r} for harness {harness_name!r} "
                            f"not found in repository {repo_name!r} "
                            f"(requested by project {project.path})"
                        )
                    desired[plugin_name] = repo_plugins[plugin_name]
            resolved[harness_name] = desired
        return resolved

    def _apply_plan(
        self,
        planned: list[tuple[ProjectConfig, dict[str, dict[str, PluginSource]]]],
    ) -> None:
        """
        Deploy resolved plugins for all harnesses and batch-update project git excludes

        :param planned:
            List of (project, harness_name -> desired plugins) tuples
        :return:
        """
        project_excludes: dict[Path, list[str]] = {}
        for project, harness_desired in planned:
            exclude_paths: list[str] = []
            for harness_name in sorted(self._harnesses):
                desired = harness_desired.get(harness_name, {})
                harness = self._harnesses[harness_name]
                harness.deploy_project(project.path, desired)
                exclude_paths.extend(harness.get_exclude_paths(sorted(desired.keys())))
            project_excludes[project.path] = sorted(set(exclude_paths))
        self._git_service.update_excludes(project_excludes)
