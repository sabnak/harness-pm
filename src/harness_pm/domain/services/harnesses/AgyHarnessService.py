"""
Concrete AGY harness service for native plugin discovery, deployment, and exclude paths.
"""

from __future__ import annotations

from collections.abc import Collection
import json
from logging import Logger
import os
from pathlib import Path

from harness_pm.domain.entities.PluginSource import PluginSource
from harness_pm.domain.exceptions import (
    ConfigError,
    HarnessPmError,
    PluginCollisionError,
    UnmanagedPluginConflictError,
)
from harness_pm.domain.interfaces.IHarnessService import IHarnessService
from harness_pm.utils.filesystem import (
    install_directory_with_rollback,
    read_json_file,
    remove_directory,
)
from harness_pm.utils.validation import validate_safe_name


MARKER_FILE_NAME = ".harness-pm-managed"
PLUGINS_REL_DIR = Path(".agents") / "plugins"
NATIVE_MANIFEST_PATHS = (
    Path("plugin.json"),
    Path(".antigravity-plugin") / "plugin.json",
)


class AgyHarnessService(IHarnessService):

    _logger: Logger

    def __init__(self, logger: Logger) -> None:
        """
        Initialize AGY harness service with a logger

        :param logger:
            Logger for deployment progress messages
        :return:
        """
        self._logger = logger

    def discover_repo_plugins(
        self,
        repo_name: str,
        repo_dir: Path,
    ) -> dict[str, PluginSource]:
        """
        Discover all native AGY plugins inside a repository directory

        :param repo_name:
            Source repository name
        :param repo_dir:
            Local path to the cloned repository
        :return:
            Mapping of plugin identifier to PluginSource
        """
        discovered: dict[str, PluginSource] = {}
        for root_str, dirnames, _ in os.walk(repo_dir, topdown=True):
            current_dir = Path(root_str)
            manifest = self._find_manifest(current_dir)
            if manifest is not None:
                self._record_plugin(discovered, repo_name, current_dir, manifest)
                # Do not recurse into a discovered plugin's internal directories.
                dirnames[:] = []
                continue
            # Skip hidden dirs (.git, .claude-plugin, etc.) so foreign manifests are ignored.
            dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
        return discovered

    def validate_project_deploy(
        self,
        project_path: Path,
        plugin_names: Collection[str],
    ) -> None:
        """
        Pre-flight check that AGY plugin targets are writable and free of unmanaged conflicts

        :param project_path:
            Target project root directory
        :param plugin_names:
            Desired plugin identifiers for AGY
        :return:
        """
        agents_dir = project_path / ".agents"
        self._ensure_not_non_directory(agents_dir)
        plugins_root = project_path / PLUGINS_REL_DIR
        self._ensure_not_non_directory(plugins_root)
        for plugin_name in sorted(plugin_names):
            target_dir = plugins_root / plugin_name
            if target_dir.exists() or target_dir.is_symlink():
                if not self._is_managed_directory(target_dir):
                    raise UnmanagedPluginConflictError(
                        f"Refusing to overwrite unmanaged plugin at {target_dir}"
                    )

    def deploy_project(
        self,
        project_path: Path,
        desired: dict[str, PluginSource],
    ) -> None:
        """
        Synchronize managed AGY plugins in a target project directory

        :param project_path:
            Target project root directory
        :param desired:
            Mapping of desired plugin name to PluginSource
        :return:
        """
        plugins_root = project_path / PLUGINS_REL_DIR
        managed = self._find_managed_plugins(plugins_root)
        for stale_name in sorted(managed - desired.keys()):
            self._logger.info("[project] %s: removing %s", project_path, stale_name)
            try:
                remove_directory(plugins_root / stale_name)
            except OSError as exc:
                raise HarnessPmError(
                    f"Failed to remove stale plugin {stale_name!r} from {project_path}: {exc}"
                ) from exc
        if not desired:
            return
        for plugin_name in sorted(desired.keys()):
            self._logger.info("[project] %s: deploying %s", project_path, plugin_name)
            self._install_plugin(plugins_root, desired[plugin_name])

    def get_exclude_paths(self, plugin_names: list[str]) -> list[str]:
        """
        Return sorted relative POSIX exclude paths for deployed AGY plugins

        :param plugin_names:
            Deployed plugin identifiers
        :return:
            Sorted list of relative POSIX exclude paths
        """
        return [f".agents/plugins/{name}/" for name in sorted(plugin_names)]

    def _record_plugin(
        self,
        discovered: dict[str, PluginSource],
        repo_name: str,
        plugin_dir: Path,
        manifest: Path,
    ) -> None:
        """
        Add a discovered plugin to the catalog, rejecting duplicate identifiers

        :param discovered:
            Target mapping to populate
        :param repo_name:
            Source repository name
        :param plugin_dir:
            Root directory of the plugin
        :param manifest:
            Path to native AGY manifest
        :return:
        """
        plugin_name = self._read_plugin_name(manifest, plugin_dir)
        if plugin_name in discovered:
            raise PluginCollisionError(
                f"Duplicate plugin {plugin_name!r} in repo {repo_name!r}"
            )
        discovered[plugin_name] = PluginSource(
            repo_name=repo_name,
            plugin_name=plugin_name,
            source_dir=plugin_dir,
        )

    def _find_manifest(self, directory: Path) -> Path | None:
        """
        Return native AGY manifest path if directory is a plugin root

        :param directory:
            Candidate plugin root directory
        :return:
            Path to native manifest or None
        """
        for relative_manifest in NATIVE_MANIFEST_PATHS:
            candidate = directory / relative_manifest
            if candidate.is_file():
                return candidate
        return None

    def _read_plugin_name(self, manifest_path: Path, plugin_dir: Path) -> str:
        """
        Resolve plugin identifier from manifest name field or folder name when None

        :param manifest_path:
            Path to plugin.json manifest
        :param plugin_dir:
            Root directory of the plugin
        :return:
            Validated plugin identifier
        """
        try:
            data = read_json_file(manifest_path)
        except (FileNotFoundError, OSError, json.JSONDecodeError, ValueError) as exc:
            raise ConfigError(
                f"Failed to read plugin manifest {manifest_path}: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise ConfigError(f"Plugin manifest must be a JSON object: {manifest_path}")
        raw_name = data.get("name")
        try:
            if raw_name is None:
                return validate_safe_name(plugin_dir.name, f"Plugin folder ({manifest_path})")
            return validate_safe_name(raw_name, f"Manifest name ({manifest_path})")
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

    def _ensure_not_non_directory(self, path: Path) -> None:
        """
        Raise ConfigError if path exists as a non-directory entry or broken symlink

        :param path:
            Directory path expected to be absent or an actual directory
        :return:
        """
        if (path.exists() or path.is_symlink()) and (not path.is_dir() or path.is_symlink()):
            raise ConfigError(
                f"Expected directory at {path}, found a non-directory entry"
            )

    def _is_managed_directory(self, target_dir: Path) -> bool:
        """
        Return True when target_dir is a real directory containing the ownership marker

        :param target_dir:
            Candidate plugin target directory
        :return:
            True if managed by harness-pm
        """
        return (
            not target_dir.is_symlink()
            and target_dir.is_dir()
            and (target_dir / MARKER_FILE_NAME).is_file()
        )

    def _find_managed_plugins(self, plugins_root: Path) -> set[str]:
        """
        Return names of plugin directories managed by harness-pm under plugins_root

        :param plugins_root:
            Path to project's .agents/plugins directory
        :return:
            Set of managed plugin directory names
        """
        if not plugins_root.is_dir():
            return set()
        return {
            child.name
            for child in plugins_root.iterdir()
            if self._is_managed_directory(child)
        }

    def _install_plugin(self, plugins_root: Path, plugin: PluginSource) -> None:
        """
        Install one plugin directory with ownership marker and rollback safety

        :param plugins_root:
            Path to project's .agents/plugins directory
        :param plugin:
            Resolved plugin source descriptor
        :return:
        """
        payload = {
            "managed_by": "harness-pm",
            "repo": plugin.repo_name,
            "plugin": plugin.plugin_name,
        }
        try:
            install_directory_with_rollback(
                source_dir=plugin.source_dir,
                target_dir=plugins_root / plugin.plugin_name,
                marker_filename=MARKER_FILE_NAME,
                marker_payload=payload,
            )
        except OSError as exc:
            raise HarnessPmError(
                f"Failed to deploy plugin {plugin.plugin_name!r} into {plugins_root}: {exc}"
            ) from exc
