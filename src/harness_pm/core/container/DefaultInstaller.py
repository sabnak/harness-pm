"""
Default concrete DI container installer for harness-pm.
"""

from __future__ import annotations

import logging
from logging import Logger

from dependency_injector import providers

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.core.container.IInstaller import IInstaller
from harness_pm.domain.interfaces.IHarnessService import IHarnessService
from harness_pm.domain.repositories.ConfigRepository import ConfigRepository
from harness_pm.domain.services.GitService import GitService
from harness_pm.domain.services.PluginService import PluginService
from harness_pm.domain.services.harnesses.AgyHarnessService import AgyHarnessService


class DefaultInstaller(IInstaller):

    _container: DIContainer
    _config: Config
    _logger: Logger | None

    def __init__(
        self,
        container: DIContainer,
        config: Config,
        logger: Logger | None = None,
    ) -> None:
        """
        Initialize installer with target container, runtime config, and optional logger

        :param container:
            DIContainer instance to configure
        :param config:
            Immutable runtime Config value object
        :param logger:
            Optional logger provided by the delivery layer
        :return:
        """
        self._container = container
        self._config = config
        self._logger = logger

    def install(self) -> None:
        """
        Override abstract container providers with concrete implementations

        :return:
        """
        resolved_logger = self._resolve_logger()
        harnesses: dict[str, IHarnessService] = {
            "AGY": AgyHarnessService(logger=resolved_logger),
        }
        self._container.config.override(providers.Object(self._config))
        self._container.logger.override(providers.Object(resolved_logger))
        self._container.config_repository.override(providers.Factory(ConfigRepository))
        self._container.git_service.override(providers.Factory(GitService))
        self._container.plugin_service.override(
            providers.Factory(PluginService, harnesses=harnesses)
        )

    def _resolve_logger(self) -> Logger:
        """
        Return injected logger or a quiet default logger with NullHandler

        :return:
            Logger instance for domain services
        """
        if self._logger is not None:
            return self._logger
        default_logger = logging.getLogger("harness_pm")
        if not default_logger.handlers:
            default_logger.addHandler(logging.NullHandler())
        return default_logger
