"""
Domain exception hierarchy for harness-pm.
"""

from __future__ import annotations


class HarnessPmError(Exception):

    pass


class ConfigError(HarnessPmError):

    pass


class UnsupportedHarnessError(HarnessPmError):

    pass


class PluginCollisionError(HarnessPmError):

    pass


class PluginNotFoundError(HarnessPmError):

    pass


class UnmanagedPluginConflictError(HarnessPmError):

    pass


class GitError(HarnessPmError):

    pass
