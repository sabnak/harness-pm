"""
JSON-backed configuration repository for repos.json and projects.json.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dependency_injector.wiring import Provide
from pydantic import ValidationError

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.domain.entities.ProjectConfig import ProjectConfig
from harness_pm.domain.entities.RepoConfig import RepoConfig
from harness_pm.domain.exceptions import ConfigError, PluginCollisionError
from harness_pm.domain.interfaces.IConfigRepository import IConfigRepository
from harness_pm.utils.filesystem import read_json_file


class ConfigRepository(IConfigRepository):

    _config: Config

    def __init__(
        self,
        config: Config = Provide[DIContainer.config],
    ) -> None:
        """
        Initialize repository with runtime configuration

        :param config:
            Immutable runtime Config injected via DIContainer
        :return:
        """
        self._config = config

    def load_repos(self) -> dict[str, RepoConfig]:
        """
        Load and validate repository entries from repos.json

        :return:
            Mapping of unique repository names to RepoConfig
        """
        raw_data = self._read_json_array(self._config.repos_config_path, "repos.json")
        repos: dict[str, RepoConfig] = {}
        for index, entry in enumerate(raw_data):
            repo = self._parse_repo_entry(entry, index)
            if repo.name in repos:
                raise ConfigError(
                    f"Duplicate repository name in repos.json: {repo.name!r}"
                )
            repos[repo.name] = repo
        return repos

    def load_projects(self, repos: dict[str, RepoConfig]) -> list[ProjectConfig]:
        """
        Load and validate project entries from projects.json

        :param repos:
            Known repository configurations keyed by name
        :return:
            List of validated ProjectConfig instances
        """
        raw_data = self._read_json_array(
            self._config.projects_config_path,
            "projects.json",
        )
        projects: list[ProjectConfig] = []
        seen_paths: set[Path] = set()
        for index, entry in enumerate(raw_data):
            project = self._parse_project_entry(entry, index, repos)
            normalized = Path(os.path.normcase(str(project.path.resolve())))
            if normalized in seen_paths:
                raise ConfigError(
                    f"Duplicate project path in projects.json: {project.path}"
                )
            seen_paths.add(normalized)
            projects.append(project)
        return projects

    def _read_json_array(self, file_path: Path, label: str) -> list[Any]:
        """
        Read a JSON configuration file and verify its top-level value is a list

        :param file_path:
            Path to configuration JSON file
        :param label:
            Human-readable file name for error messages
        :return:
            Parsed JSON array
        """
        try:
            raw_data = read_json_file(file_path)
        except (FileNotFoundError, OSError, json.JSONDecodeError, ValueError) as exc:
            raise ConfigError(f"Failed to read config file {file_path}: {exc}") from exc
        if not isinstance(raw_data, list):
            raise ConfigError(f"{label} must contain a JSON array")
        return raw_data

    def _parse_repo_entry(self, entry: Any, index: int) -> RepoConfig:
        """
        Validate one raw entry from repos.json using RepoConfig

        :param entry:
            Raw decoded JSON entry
        :param index:
            Entry index for error reporting
        :return:
            Validated RepoConfig instance
        """
        if not isinstance(entry, dict):
            raise ConfigError(f"Repository entry at index {index} must be an object")
        try:
            return RepoConfig.model_validate(entry)
        except ValidationError as exc:
            raise ConfigError(f"Invalid repository entry at index {index}: {exc}") from exc

    def _parse_project_entry(
        self,
        entry: Any,
        index: int,
        repos: dict[str, RepoConfig],
    ) -> ProjectConfig:
        """
        Validate one raw entry from projects.json and check cross-entity constraints

        :param entry:
            Raw decoded JSON entry
        :param index:
            Entry index for error reporting
        :param repos:
            Known repositories keyed by name
        :return:
            Validated ProjectConfig instance
        """
        if not isinstance(entry, dict):
            raise ConfigError(f"Project entry at index {index} must be an object")
        try:
            project = ProjectConfig.model_validate(entry)
        except ValidationError as exc:
            raise ConfigError(f"Invalid project entry at index {index}: {exc}") from exc
        self._validate_project_references(project, repos)
        return project

    def _validate_project_references(
        self,
        project: ProjectConfig,
        repos: dict[str, RepoConfig],
    ) -> None:
        """
        Verify referenced repositories exist and plugin names do not collide per harness

        :param project:
            Structurally validated ProjectConfig
        :param repos:
            Known repositories keyed by name
        :return:
        """
        for harness_name, repo_map in project.plugins.items():
            seen: dict[str, str] = {}
            for repo_name, plugin_names in repo_map.items():
                if repo_name not in repos:
                    raise ConfigError(
                        f"Unknown repository {repo_name!r} in project {project.path}"
                    )
                for plugin_name in plugin_names:
                    if plugin_name in seen:
                        first_repo = seen[plugin_name]
                        raise PluginCollisionError(
                            f"Plugin name collision {plugin_name!r} in project "
                            f"{project.path} for harness {harness_name!r} "
                            f"(repos {first_repo!r} and {repo_name!r})"
                        )
                    seen[plugin_name] = repo_name
