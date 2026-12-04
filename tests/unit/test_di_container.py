"""
Unit tests for DIContainer wiring, DefaultInstaller, container isolation, and CLI logger teardown.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.core.container.DefaultInstaller import DefaultInstaller
from harness_pm.domain.repositories.ConfigRepository import ConfigRepository
from harness_pm.domain.services.GitService import GitService
from harness_pm.domain.services.PluginService import PluginService
from harness_pm.instruments.cli import main
from tests.conftest import GitTestHelper


def test_di_container_resolves_all_concrete_providers(
    tmp_path: Path,
    git_helper: GitTestHelper,
    di_container: DIContainer,
) -> None:
    """
    DefaultInstaller wires concrete Config, Logger, Repository, GitService, and PluginService

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param di_container:
        DIContainer fixture with guaranteed unwire teardown
    :return:
    """
    git_helper.write_json(tmp_path / "repos.json", [])
    git_helper.write_json(tmp_path / "projects.json", [])
    config = Config(home_dir=tmp_path)
    DefaultInstaller(di_container, config).install()

    resolved_config = di_container.config()
    resolved_logger = di_container.logger()
    repo = di_container.config_repository()
    git_service = di_container.git_service()
    plugin_service = di_container.plugin_service()

    assert resolved_config == config
    assert isinstance(resolved_logger, logging.Logger)
    assert type(repo) is ConfigRepository
    assert type(git_service) is GitService
    assert type(plugin_service) is PluginService
    assert repo.load_repos() == {}
    assert git_service.get_repo_dir("demo") == tmp_path / "cache" / "demo"
    plugin_service.sync()


def test_consecutive_containers_remain_isolated_after_unwire(tmp_path: Path) -> None:
    """
    Two consecutive container lifecycles with distinct Config(home_dir) remain fully isolated

    :param tmp_path:
        Pytest temporary directory
    :return:
    """
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"

    container_a = DIContainer()
    try:
        DefaultInstaller(container_a, Config(home_dir=home_a)).install()
        assert container_a.git_service().get_repo_dir("r1") == home_a / "cache" / "r1"
    finally:
        container_a.unwire()

    container_b = DIContainer()
    try:
        DefaultInstaller(container_b, Config(home_dir=home_b)).install()
        assert container_b.git_service().get_repo_dir("r1") == home_b / "cache" / "r1"
    finally:
        container_b.unwire()


def test_cli_logger_handler_teardown_across_consecutive_capsys_runs(
    tmp_path: Path,
    git_helper: GitTestHelper,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Consecutive cli.main() calls log cleanly to stdout without leaking or duplicating handlers

    :param tmp_path:
        Pytest temporary directory
    :param git_helper:
        Shared test helper
    :param capsys:
        Pytest stdout/stderr capture fixture
    :return:
    """
    home_dir = tmp_path / "home"
    repo_dir = tmp_path / "upstream"
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    git_helper.create_sample_plugin_repo(repo_dir)
    git_helper.write_json(home_dir / "repos.json", [{"name": "r1", "url": str(repo_dir)}])
    git_helper.write_json(
        home_dir / "projects.json",
        [{"path": str(project_dir), "plugins": {"AGY": {"r1": ["rm"]}}}],
    )

    main(["sync", "--home", str(home_dir)])
    first_out = capsys.readouterr().out
    assert first_out.count("deploying rm") == 1

    main(["sync", "--home", str(home_dir)])
    second_out = capsys.readouterr().out
    assert second_out.count("deploying rm") == 1

    stream_handlers = [
        handler
        for handler in logging.getLogger("harness_pm").handlers
        if type(handler) is logging.StreamHandler
    ]
    assert stream_handlers == []
