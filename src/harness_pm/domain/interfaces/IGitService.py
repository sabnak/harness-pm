"""
Abstract service interface for git repository caching and .git/info/exclude management.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from harness_pm.domain.entities.RepoConfig import RepoConfig


class IGitService(ABC):

    @abstractmethod
    def get_repo_dir(self, repo_name: str) -> Path:
        """
        Return local cache path for a configured repository

        :param repo_name:
            Unique repository name
        :return:
            Local cache directory path
        """

    @abstractmethod
    def sync_repos(self, repos: list[RepoConfig]) -> None:
        """
        Clone missing repositories and fast-forward existing ones

        :param repos:
            Repositories to synchronize
        :return:
        """

    @abstractmethod
    def validate_exclude(self, project_path: Path) -> None:
        """
        Validate existing harness-pm marker blocks in a project's .git/info/exclude

        :param project_path:
            Root directory of target project
        :return:
        """

    @abstractmethod
    def update_excludes(self, project_excludes: dict[Path, list[str]]) -> None:
        """
        Update managed exclude blocks across projects, coalescing shared worktree commondirs

        :param project_excludes:
            Mapping of project root path to relative POSIX exclude paths
        :return:
        """
