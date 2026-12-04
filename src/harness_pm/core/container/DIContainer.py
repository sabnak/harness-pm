"""
Interface-only dependency-injector container for harness-pm.
"""

from __future__ import annotations

from logging import Logger

from dependency_injector import containers, providers

from harness_pm.core.Config import Config
from harness_pm.domain.interfaces.IConfigRepository import IConfigRepository
from harness_pm.domain.interfaces.IGitService import IGitService
from harness_pm.domain.interfaces.IPluginService import IPluginService


class DIContainer(containers.DeclarativeContainer):

    wiring_config = containers.WiringConfiguration(packages=["harness_pm.domain"])

    config: providers.Provider[Config] = providers.Dependency(instance_of=Config)
    logger: providers.Provider[Logger] = providers.Dependency(instance_of=Logger)
    config_repository: providers.Provider[IConfigRepository] = providers.AbstractFactory(
        IConfigRepository
    )
    git_service: providers.Provider[IGitService] = providers.AbstractFactory(
        IGitService
    )
    plugin_service: providers.Provider[IPluginService] = providers.AbstractFactory(
        IPluginService
    )
