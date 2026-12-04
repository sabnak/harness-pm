"""
End-to-end integration, worktree, CLI, and operational safety tests for harness-pm.
"""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import subprocess
from typing import Any

import pytest

from harness_pm.domain.exceptions import (
    GitError,
    PluginNotFoundError,
    UnmanagedPluginConflictError,
)
from harness_pm.domain.interfaces.IPluginService import IPluginService
from harness_pm.domain.services.harnesses.AgyHarnessService import MARKER_FILE_NAME
from harness_pm.instruments.cli import main
from harness_pm.utils.git_exclude import EXCLUDE_END_MARKER, EXCLUDE_START_MARKER
from tests.conftest import GitTestHelper


def _setup_synced_git_project(
    tmp_path: Path,
    git_helper: GitTestHelper,
) -> tuple[Path, Path, Path]:
    """
    Create home, upstream plugin repo, and clean git project ready for sync

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :return:
        Tuple of (home_dir, upstream_repo, project_dir)
    """
    home_dir = tmp_path / "home"
    upstream_repo = tmp_path / "upstream"
    project_dir = tmp_path / "project"
    git_helper.create_sample_plugin_repo(upstream_repo)
    git_helper.init_repo(project_dir)
    git_helper.write_file(project_dir / ".gitignore", "*.log\n")
    git_helper.write_file(project_dir / ".git" / "info" / "exclude", "# user rule\nlocal.tmp\n")
    git_helper.write_json(
        project_dir / ".agents" / "plugins" / "manual" / "plugin.json",
        {"name": "manual"},
    )
    git_helper.commit_all(project_dir, "init project")
    git_helper.write_json(
        home_dir / "repos.json",
        [
            {"name": "repo-a", "url": str(upstream_repo)},
            {"name": "unused", "url": "git@invalid.local:does/not-exist.git"},
        ],
    )
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"repo-a": ["rm", "prod"]}}}],
    )
    return home_dir, upstream_repo, project_dir


def test_end_to_end_sync_on_disk_parity_and_clean_git_status(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    Full sync clones used repos, writes exact markers and exclude block, preserves manual plugins

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir, _, project_dir = _setup_synced_git_project(tmp_path, git_helper)

    make_app(home_dir, 120).sync()

    assert (project_dir / ".agents" / "plugins" / "rm" / "@common" / "helper.md").is_file()
    assert (project_dir / ".agents" / "plugins" / "rm" / "hooks.json").is_file()
    assert (project_dir / ".agents" / "plugins" / "prod" / "rules" / "AGENTS.md").is_file()
    assert (project_dir / ".agents" / "plugins" / "manual" / "plugin.json").is_file()
    assert not (home_dir / "cache" / "unused").exists()
    marker_data = json.loads(
        (project_dir / ".agents" / "plugins" / "rm" / MARKER_FILE_NAME).read_text(
            encoding="utf-8"
        )
    )
    assert marker_data == {"managed_by": "harness-pm", "repo": "repo-a", "plugin": "rm"}
    exclude_text = (project_dir / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert (
        f"{EXCLUDE_START_MARKER}\n.agents/plugins/prod/\n.agents/plugins/rm/\n{EXCLUDE_END_MARKER}\n"
        in exclude_text
    )
    assert (project_dir / ".gitignore").read_text(encoding="utf-8") == "*.log\n"
    assert git_helper.run_git(["status", "--porcelain"], cwd=project_dir) == ""


def test_sync_pulls_upstream_changes_and_prunes_removed_plugins_and_harness_section(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    Re-running sync pulls upstream commits, removes deleted files, and prunes omitted harnesses

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir, upstream_repo, project_dir = _setup_synced_git_project(tmp_path, git_helper)
    app = make_app(home_dir, 120)
    app.sync()

    git_helper.write_file(
        upstream_repo / "pm" / "rm" / "skills" / "triage" / "SKILL.md",
        "# Triage v2\n",
    )
    (upstream_repo / "pm" / "rm" / "hooks.json").unlink()
    git_helper.commit_all(upstream_repo, "update rm plugin")
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"repo-a": ["rm"]}}}],
    )
    app.sync()

    rm_dir = project_dir / ".agents" / "plugins" / "rm"
    assert (rm_dir / "skills" / "triage" / "SKILL.md").read_text(encoding="utf-8") == "# Triage v2\n"
    assert not (rm_dir / "hooks.json").exists()
    assert not (project_dir / ".agents" / "plugins" / "prod").exists()
    exclude_text = (project_dir / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".agents/plugins/rm/" in exclude_text and ".agents/plugins/prod/" not in exclude_text
    assert git_helper.run_git(["status", "--porcelain"], cwd=project_dir) == ""

    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {}}],
    )
    app.sync()

    assert not rm_dir.exists()
    assert (project_dir / ".agents" / "plugins" / "manual" / "plugin.json").is_file()
    cleaned_exclude = (project_dir / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert EXCLUDE_START_MARKER not in cleaned_exclude
    assert EXCLUDE_END_MARKER not in cleaned_exclude
    assert "local.tmp" in cleaned_exclude
    assert git_helper.run_git(["status", "--porcelain"], cwd=project_dir) == ""


def test_sync_refuses_to_overwrite_unmanaged_plugin_before_git_clone(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    Unmanaged plugin conflict fails in pre-flight before cloning repositories

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir = tmp_path / "home"
    upstream_repo = tmp_path / "upstream"
    project_dir = tmp_path / "project"
    git_helper.create_sample_plugin_repo(upstream_repo)
    git_helper.write_json(
        project_dir / ".agents" / "plugins" / "rm" / "plugin.json",
        {"name": "rm"},
    )
    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "repo-a", "url": str(upstream_repo)}],
    )
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"repo-a": ["rm"]}}}],
    )

    with pytest.raises(UnmanagedPluginConflictError):
        make_app(home_dir, 120).sync()

    assert not (home_dir / "cache" / "repo-a").exists()


def test_sync_raises_when_requested_plugin_not_found(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    Requesting a non-existent or foreign-only plugin raises PluginNotFoundError

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir = tmp_path / "home"
    upstream_repo = tmp_path / "upstream"
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    git_helper.create_sample_plugin_repo(upstream_repo)
    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "repo-a", "url": str(upstream_repo)}],
    )
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"repo-a": ["claude-only"]}}}],
    )

    with pytest.raises(PluginNotFoundError, match="claude-only"):
        make_app(home_dir, 120).sync()


def test_sync_multiple_repos_into_non_git_project_and_cli_entry(
    tmp_path: Path,
    git_helper: GitTestHelper,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    CLI sync deploys plugins from multiple repos into a non-git project without creating .git

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param capsys:
        Pytest capture fixture
    :return:
    """
    home_dir, repo_a, repo_b = tmp_path / "home", tmp_path / "repo-a", tmp_path / "repo-b"
    project_dir = tmp_path / "plain-project"
    project_dir.mkdir()
    git_helper.create_sample_plugin_repo(repo_a)
    git_helper.init_repo(repo_b)
    git_helper.write_json(repo_b / "foo" / "plugin.json", {"name": "foo"})
    git_helper.commit_all(repo_b, "init foo")
    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "a", "url": str(repo_a)}, {"name": "b", "url": str(repo_b)}],
    )
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"a": ["rm"], "b": ["foo"]}}}],
    )

    main(["sync", "--home", str(home_dir)])

    captured = capsys.readouterr()
    assert "deploying rm" in captured.out
    assert "deploying foo" in captured.out
    assert (project_dir / ".agents" / "plugins" / "rm" / "plugin.json").is_file()
    assert (project_dir / ".agents" / "plugins" / "foo" / "plugin.json").is_file()
    assert not (project_dir / ".git").exists()


def test_cli_exits_nonzero_on_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    CLI prints Error: message to stderr and exits with code 1 when config is missing

    :param tmp_path:
        Pytest temporary directory
    :param capsys:
        Pytest capture fixture
    :return:
    """
    with pytest.raises(SystemExit) as exc_info:
        main(["sync", "--home", str(tmp_path)])
    assert exc_info.value.code == 1
    assert "Error:" in capsys.readouterr().err


def test_linked_git_worktrees_union_excludes_in_shared_commondir(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    Main repo and linked worktree share commondir/info/exclude and union their exclude paths

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir = tmp_path / "home"
    upstream_repo = tmp_path / "upstream"
    main_repo = tmp_path / "main-proj"
    worktree_dir = tmp_path / "wt-proj"

    git_helper.create_sample_plugin_repo(upstream_repo)
    git_helper.init_repo(main_repo)
    git_helper.write_file(main_repo / "README.md", "# main\n")
    git_helper.commit_all(main_repo, "init main")
    git_helper.run_git(["worktree", "add", "-b", "wt-branch", str(worktree_dir)], cwd=main_repo)

    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "repo-a", "url": str(upstream_repo)}],
    )
    git_helper.write_json(
        home_dir / "projects.json",
        [
            {"path": str(main_repo), "plugins": {"AGY": {"repo-a": ["rm"]}}},
            {"path": str(worktree_dir), "plugins": {"AGY": {"repo-a": ["prod"]}}},
        ],
    )

    make_app(home_dir, 120).sync()

    shared_exclude = (main_repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".agents/plugins/rm/" in shared_exclude
    assert ".agents/plugins/prod/" in shared_exclude
    assert git_helper.run_git(["status", "--porcelain"], cwd=main_repo) == ""
    assert git_helper.run_git(["status", "--porcelain"], cwd=worktree_dir) == ""


def test_cached_origin_url_drift_detection_and_insteadof_compatibility(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
) -> None:
    """
    URL drift raises GitError naming cache dir, while insteadOf rules do not trigger false drift

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :return:
    """
    home_dir, upstream_repo, project_dir = _setup_synced_git_project(tmp_path, git_helper)
    app = make_app(home_dir, 120)
    app.sync()

    cached_repo = home_dir / "cache" / "repo-a"
    alias_url = "https://alias.example.invalid/upstream"
    git_helper.run_git(["config", "remote.origin.url", alias_url], cwd=cached_repo)
    git_helper.run_git(
        ["config", f"url.{upstream_repo.as_posix()}.insteadOf", alias_url],
        cwd=cached_repo,
    )
    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "repo-a", "url": alias_url}],
    )
    # git remote get-url would return the insteadOf-rewritten path, while git config --get reads raw.
    app.sync()

    other_upstream = tmp_path / "other-upstream"
    git_helper.create_sample_plugin_repo(other_upstream)
    git_helper.write_json(
        home_dir / "repos.json",
        [{"name": "repo-a", "url": str(other_upstream)}],
    )

    with pytest.raises(GitError) as exc_info:
        app.sync()
    assert str(cached_repo) in str(exc_info.value)


def test_git_error_redacts_credentials_and_cleans_partial_clone_on_timeout(
    tmp_path: Path,
    git_helper: GitTestHelper,
    make_app: Callable[[Path, int], IPluginService],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    GitService sets GIT_TERMINAL_PROMPT=0, redacts URL passwords, and cleans partial clones on timeout

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param make_app:
        DI app factory fixture
    :param monkeypatch:
        Pytest monkeypatch fixture
    :return:
    """
    home_dir = tmp_path / "home"
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    secret_url = "https://alice:s3cr3tPass@example.invalid/org/plugins.git"
    git_helper.write_json(home_dir / "repos.json", [{"name": "r1", "url": secret_url}])
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"r1": ["rm"]}}}],
    )

    captured_calls: list[dict[str, Any]] = []

    def _failing_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured_calls.append({"command": command, **kwargs})
        temp_target = Path(command[-1])
        temp_target.mkdir(parents=True, exist_ok=True)
        (temp_target / "partial.txt").write_text("partial", encoding="utf-8")
        return subprocess.CompletedProcess(
            args=command,
            returncode=128,
            stdout="",
            stderr=f"fatal: repository '{secret_url}' not found",
        )

    monkeypatch.setattr(subprocess, "run", _failing_run)
    with pytest.raises(GitError) as fail_exc:
        make_app(home_dir, 42).sync()

    assert "s3cr3tPass" not in str(fail_exc.value)
    assert "https://example.invalid/org/plugins.git" in str(fail_exc.value)
    assert captured_calls[0]["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert captured_calls[0]["timeout"] == 42
    assert list((home_dir / "cache").iterdir()) == []

    def _timeout_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        temp_target = Path(command[-1])
        temp_target.mkdir(parents=True, exist_ok=True)
        (temp_target / "partial.txt").write_text("partial", encoding="utf-8")
        raise subprocess.TimeoutExpired(cmd=command, timeout=kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", _timeout_run)
    with pytest.raises(GitError, match="timed out") as timeout_exc:
        make_app(home_dir, 7).sync()

    assert "s3cr3tPass" not in str(timeout_exc.value)
    assert list((home_dir / "cache").iterdir()) == []
