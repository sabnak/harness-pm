"""
Shared pytest fixtures and DI container teardown helpers for harness-pm tests.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.core.container.DefaultInstaller import DefaultInstaller
from harness_pm.domain.interfaces.IPluginService import IPluginService


class GitTestHelper:

    def run_git(self, args: list[str], cwd: Path) -> str:
        """
        Execute a git command in a test repository and return stripped stdout

        :param args:
            Git CLI arguments
        :param cwd:
            Working directory
        :return:
            Stripped stdout output
        """
        result = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def init_repo(self, repo_dir: Path) -> None:
        """
        Initialize a local git repository with test user identity

        :param repo_dir:
            Directory to initialize
        :return:
        """
        repo_dir.mkdir(parents=True, exist_ok=True)
        self.run_git(["init"], cwd=repo_dir)
        self.run_git(["config", "user.email", "test@example.com"], cwd=repo_dir)
        self.run_git(["config", "user.name", "Test User"], cwd=repo_dir)

    def commit_all(self, repo_dir: Path, message: str) -> None:
        """
        Stage all files and commit in a test git repository

        :param repo_dir:
            Git repository directory
        :param message:
            Commit message
        :return:
        """
        self.run_git(["add", "."], cwd=repo_dir)
        self.run_git(["commit", "-m", message], cwd=repo_dir)

    def write_json(self, path: Path, payload: Any) -> None:
        """
        Write formatted JSON to disk creating parent directories

        :param path:
            Destination file path
        :param payload:
            JSON-serializable value
        :return:
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def write_file(self, path: Path, content: str) -> None:
        """
        Write UTF-8 text to disk creating parent directories

        :param path:
            Destination file path
        :param content:
            Text content
        :return:
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def create_sample_plugin_repo(self, repo_dir: Path) -> None:
        """
        Create a git repository with native AGY plugins and a foreign Claude plugin

        :param repo_dir:
            Directory for the source git repository
        :return:
        """
        self.init_repo(repo_dir)
        self.write_json(repo_dir / "pm" / "rm" / "plugin.json", {"name": "rm"})
        self.write_file(
            repo_dir / "pm" / "rm" / "skills" / "triage" / "SKILL.md",
            "# Triage v1\n",
        )
        self.write_file(
            repo_dir / "pm" / "rm" / "scripts" / "run.sh",
            "#!/bin/sh\necho ok\n",
        )
        self.write_file(
            repo_dir / "pm" / "rm" / "@common" / "helper.md",
            "common\n",
        )
        self.write_json(repo_dir / "pm" / "rm" / "hooks.json", {"hooks": []})
        self.write_json(repo_dir / "pm" / "rm" / "mcp_config.json", {"mcpServers": {}})
        self.write_json(
            repo_dir / "dev" / "prod" / ".antigravity-plugin" / "plugin.json",
            {},
        )
        self.write_file(
            repo_dir / "dev" / "prod" / "rules" / "AGENTS.md",
            "# Prod rules\n",
        )
        self.write_json(
            repo_dir / "foreign" / ".claude-plugin" / "plugin.json",
            {"name": "claude-only"},
        )
        self.commit_all(repo_dir, "initial plugins")


@pytest.fixture
def git_helper() -> GitTestHelper:
    """
    Provide shared git and fixture file helpers for tests

    :return:
        GitTestHelper instance
    """
    return GitTestHelper()


@pytest.fixture
def di_container() -> Iterator[DIContainer]:
    """
    Create a DIContainer and guarantee module unwiring during teardown

    :return:
        Yielded DIContainer instance
    """
    container = DIContainer()
    try:
        yield container
    finally:
        container.unwire()


@pytest.fixture
def make_app() -> Iterator[Callable[[Path, int], IPluginService]]:
    """
    Provide a factory building a wired IPluginService with automatic container unwiring

    :return:
        Callable accepting (home_dir, git_timeout_seconds) and returning IPluginService
    """
    active_containers: list[DIContainer] = []

    def _build(home_dir: Path, git_timeout_seconds: int = 120) -> IPluginService:
        while active_containers:
            active_containers.pop().unwire()
        config = Config(home_dir=home_dir, git_timeout_seconds=git_timeout_seconds)
        container = DIContainer()
        active_containers.append(container)
        DefaultInstaller(container, config).install()
        return container.plugin_service()

    try:
        yield _build
    finally:
        while active_containers:
            active_containers.pop().unwire()
