"""
Immutable runtime configuration value object for harness-pm.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Config(BaseModel):

    model_config = ConfigDict(frozen=True)

    home_dir: Path
    git_timeout_seconds: int = Field(default=120, gt=0)

    @property
    def cache_dir(self) -> Path:
        """
        Return directory where source git repositories are cached

        :return:
            Path to cache directory
        """
        return self.home_dir / "cache"

    @property
    def repos_config_path(self) -> Path:
        """
        Return path to repos.json configuration file

        :return:
            Path to repos.json
        """
        return self.home_dir / "repos.json"

    @property
    def projects_config_path(self) -> Path:
        """
        Return path to projects.json configuration file

        :return:
            Path to projects.json
        """
        return self.home_dir / "projects.json"
