"""
Abstract orchestrator facade interface for plugin synchronization.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class IPluginService(ABC):

    @abstractmethod
    def sync(self) -> None:
        """
        Validate configuration, synchronize git caches, and deploy plugins to projects

        :return:
        """
