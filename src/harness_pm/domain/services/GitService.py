"""
Git repository cache synchronization and .git/info/exclude management service.
"""

from __future__ import annotations

from logging import Logger
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from dependency_injector.wiring import Provide

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.domain.entities.RepoConfig import RepoConfig
from harness_pm.domain.exceptions import ConfigError, GitError
from harness_pm.domain.interfaces.IGitService import IGitService
from harness_pm.utils.filesystem import remove_directory, write_text_atomic
from harness_pm.utils.git_exclude import (
    build_updated_exclude_content,
    resolve_exclude_path,
)
from harness_pm.utils.validation import sanitize_text_credentials, sanitize_url


class GitService(IGitService):

    _config: Config
    _logger: Logger

    def __init__(
        self,
        config: Config = Provide[DIContainer.config],
        logger: Logger = Provide[DIContainer.logger],
    ) -> None:
        """
        Initialize git service with runtime config and logger

        :param config:
            Immutable runtime Config injected via DIContainer
        :param logger:
            Logger instance injected via DIContainer
        :return:
        """
        self._config = config
        self._logger = logger

    def get_repo_dir(self, repo_name: str) -> Path:
        """
        Return local cache directory path for a repository

        :param repo_name:
            Unique repository name
        :return:
            Local path inside cache directory
        """
        return self._config.cache_dir / repo_name

    def sync_repos(self, repos: list[RepoConfig]) -> None:
        """
        Clone missing repositories and fast-forward existing ones

        :param repos:
            Repositories to synchronize
        :return:
        """
        if not repos:
            return
        try:
            self._config.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise GitError(
                f"Failed to create cache directory {self._config.cache_dir}: {exc}"
            ) from exc
        for repo in repos:
            self._sync_single_repo(repo)

    def validate_exclude(self, project_path: Path) -> None:
        """
        Validate existing harness-pm marker block in project's .git/info/exclude

        :param project_path:
            Root path of target project
        :return:
        """
        exclude_path = self._safe_resolve_exclude_path(project_path)
        if exclude_path is None or not exclude_path.is_file():
            return
        existing = self._read_exclude_text(exclude_path)
        try:
            build_updated_exclude_content(existing, [])
        except ValueError as exc:
            raise ConfigError(f"{exc} ({exclude_path})") from exc

    def update_excludes(self, project_excludes: dict[Path, list[str]]) -> None:
        """
        Update managed exclude blocks across projects, coalescing linked worktrees

        :param project_excludes:
            Mapping of project path to relative POSIX exclude paths
        :return:
        """
        grouped: dict[str, tuple[Path, set[str]]] = {}
        for project_path, paths in project_excludes.items():
            exclude_path = self._safe_resolve_exclude_path(project_path)
            if exclude_path is None:
                continue
            key = os.path.normcase(str(exclude_path))
            if key not in grouped:
                grouped[key] = (exclude_path, set())
            grouped[key][1].update(paths)
        for exclude_path, paths_set in grouped.values():
            self._write_exclude_file(exclude_path, sorted(paths_set))

    def _sync_single_repo(self, repo: RepoConfig) -> None:
        """
        Clone or fast-forward a single git repository

        :param repo:
            Repository configuration
        :return:
        """
        repo_dir = self.get_repo_dir(repo.name)
        if not repo_dir.exists():
            self._clone_repo(repo, repo_dir)
            return
        if not (repo_dir / ".git").exists():
            raise GitError(f"Cache path exists but is not a git repository: {repo_dir}")
        self._verify_origin_url(repo, repo_dir)
        self._logger.info("[repo] updating %s", repo.name)
        self._run_git(["fetch", "--prune"], cwd=repo_dir)
        self._run_git(["pull", "--ff-only"], cwd=repo_dir)

    def _clone_repo(self, repo: RepoConfig, repo_dir: Path) -> None:
        """
        Clone repository into a temporary sibling directory and rename atomically

        :param repo:
            Repository configuration
        :param repo_dir:
            Final cache directory path
        :return:
        """
        safe_url = sanitize_url(repo.url)
        self._logger.info("[repo] cloning %s from %s", repo.name, safe_url)
        temp_dir = self._config.cache_dir / f".harness-pm-clone-{repo.name}-{uuid4().hex}"
        try:
            self._run_git(["clone", repo.url, str(temp_dir)])
            try:
                os.rename(temp_dir, repo_dir)
            except OSError as exc:
                raise GitError(
                    f"Failed to finalize cloned repo {repo.name!r} at {repo_dir}: {exc}"
                ) from exc
        except BaseException:
            if temp_dir.exists():
                remove_directory(temp_dir)
            raise

    def _verify_origin_url(self, repo: RepoConfig, repo_dir: Path) -> None:
        """
        Verify cached repository origin URL matches declared RepoConfig.url

        :param repo:
            Expected repository configuration
        :param repo_dir:
            Cached repository directory
        :return:
        """
        # Read raw config value so ~/.gitconfig insteadOf rules do not cause false mismatches.
        actual_url = self._run_git(
            ["config", "--get", "remote.origin.url"],
            cwd=repo_dir,
        ).strip()
        if actual_url != repo.url:
            raise GitError(
                f"Cached repository {repo.name!r} at {repo_dir} points to "
                f"{sanitize_url(actual_url)!r}, expected {sanitize_url(repo.url)!r}. "
                f"Remove {repo_dir} and re-run sync."
            )

    def _run_git(self, args: list[str], cwd: Path | None = None) -> str:
        """
        Execute a non-interactive git subprocess with timeout and sanitized errors

        :param args:
            Git arguments without leading 'git'
        :param cwd:
            Optional working directory
        :return:
            Captured stdout text
        """
        command = ["git", *args]
        safe_cmd = " ".join(sanitize_url(arg) for arg in command)
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            result = subprocess.run(
                command,
                cwd=str(cwd) if cwd is not None else None,
                capture_output=True,
                text=True,
                check=False,
                timeout=self._config.git_timeout_seconds,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(
                f"Git command timed out after {self._config.git_timeout_seconds}s "
                f"({safe_cmd})"
            ) from exc
        except OSError as exc:
            safe_err = sanitize_text_credentials(str(exc))
            raise GitError(f"Failed to execute {safe_cmd}: {safe_err}") from exc
        if result.returncode != 0:
            raw_details = result.stderr.strip() or result.stdout.strip()
            safe_details = sanitize_text_credentials(raw_details)
            raise GitError(f"Git command failed ({safe_cmd}): {safe_details}")
        return result.stdout

    def _safe_resolve_exclude_path(self, project_path: Path) -> Path | None:
        """
        Resolve project info/exclude path translating OSError into GitError

        :param project_path:
            Target project root directory
        :return:
            Resolved exclude path or None
        """
        try:
            return resolve_exclude_path(project_path)
        except OSError as exc:
            raise GitError(
                f"Failed to resolve .git/info/exclude for {project_path}: {exc}"
            ) from exc

    def _read_exclude_text(self, exclude_path: Path) -> str:
        """
        Read UTF-8 exclude file contents translating OSError into GitError

        :param exclude_path:
            Path to info/exclude file
        :return:
            File contents or empty string when absent
        """
        if not exclude_path.is_file():
            return ""
        try:
            return exclude_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise GitError(f"Failed to read {exclude_path}: {exc}") from exc

    def _write_exclude_file(self, exclude_path: Path, paths: list[str]) -> None:
        """
        Patch and atomically write one physical info/exclude file if content changed

        :param exclude_path:
            Physical path to info/exclude
        :param paths:
            Sorted deduplicated relative POSIX exclude paths
        :return:
        """
        existing = self._read_exclude_text(exclude_path)
        try:
            updated = build_updated_exclude_content(existing, paths)
        except ValueError as exc:
            raise ConfigError(f"{exc} ({exclude_path})") from exc
        if updated == existing:
            return
        try:
            exclude_path.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(exclude_path, updated)
        except OSError as exc:
            raise GitError(f"Failed to write {exclude_path}: {exc}") from exc
