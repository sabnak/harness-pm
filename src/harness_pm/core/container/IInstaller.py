"""
Abstract installer interface for wiring concrete providers into DIContainer.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class IInstaller(ABC):

    @abstractmethod
    def install(self) -> None:
        """
        Register concrete providers on the target DI container

        :return:
        """
