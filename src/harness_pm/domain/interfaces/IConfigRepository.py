"""
Abstract repository interface for loading harness-pm configuration files.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from harness_pm.domain.entities.ProjectConfig import ProjectConfig
from harness_pm.domain.entities.RepoConfig import RepoConfig


class IConfigRepository(ABC):

    @abstractmethod
    def load_repos(self) -> dict[str, RepoConfig]:
        """
        Load and validate repository configurations from repos.json

        :return:
            Mapping of unique repository names to RepoConfig
        """

    @abstractmethod
    def load_projects(self, repos: dict[str, RepoConfig]) -> list[ProjectConfig]:
        """
        Load and validate project configurations from projects.json

        :param repos:
            Known repository configurations keyed by name
        :return:
            List of validated ProjectConfig instances
        """
