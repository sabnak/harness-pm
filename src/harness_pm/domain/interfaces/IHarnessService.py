"""
Abstract strategy interface for harness-specific plugin discovery and deployment.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Collection
from pathlib import Path

from harness_pm.domain.entities.PluginSource import PluginSource


class IHarnessService(ABC):

    @abstractmethod
    def discover_repo_plugins(
        self,
        repo_name: str,
        repo_dir: Path,
    ) -> dict[str, PluginSource]:
        """
        Discover all native plugins for this harness inside a repository directory

        :param repo_name:
            Source repository name
        :param repo_dir:
            Local path to the cloned repository
        :return:
            Mapping of plugin identifier to PluginSource
        """

    @abstractmethod
    def validate_project_deploy(
        self,
        project_path: Path,
        plugin_names: Collection[str],
    ) -> None:
        """
        Pre-flight check that target plugin paths are writable and free of unmanaged conflicts

        :param project_path:
            Target project root directory
        :param plugin_names:
            Desired plugin identifiers for this harness
        :return:
        """

    @abstractmethod
    def deploy_project(
        self,
        project_path: Path,
        desired: dict[str, PluginSource],
    ) -> None:
        """
        Synchronize managed plugins for this harness in a target project

        :param project_path:
            Target project root directory
        :param desired:
            Mapping of desired plugin name to PluginSource
        :return:
        """

    @abstractmethod
    def get_exclude_paths(self, plugin_names: list[str]) -> list[str]:
        """
        Compute relative POSIX exclude paths for deployed plugins of this harness

        :param plugin_names:
            Deployed plugin identifiers
        :return:
            Sorted list of relative POSIX exclude paths
        """
