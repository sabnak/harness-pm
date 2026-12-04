"""
Frozen Pydantic entity representing one project entry from projects.json.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from harness_pm.utils.validation import validate_safe_name


class ProjectConfig(BaseModel):

    model_config = ConfigDict(frozen=True)

    path: Path
    plugins: dict[str, dict[str, list[str]]]

    @field_validator("path", mode="before")
    @classmethod
    def _validate_path(cls, value: Any) -> Path:
        """
        Validate and expand an absolute project path

        :param value:
            Raw path value from JSON or Path instance
        :return:
            Expanded absolute Path
        """
        if isinstance(value, Path):
            raw_path = value
        elif isinstance(value, str) and value.strip():
            raw_path = Path(value)
        else:
            raise ValueError("Project path must be a non-empty string")
        expanded = raw_path.expanduser()
        if not expanded.is_absolute():
            raise ValueError(f"Project path must be an absolute path: {value!r}")
        return expanded

    @field_validator("plugins")
    @classmethod
    def _validate_plugins(
        cls,
        value: dict[str, dict[str, list[str]]],
    ) -> dict[str, dict[str, list[str]]]:
        """
        Validate harness names, repository names, and plugin identifiers

        :param value:
            Nested mapping of harness -> repo -> plugin names
        :return:
            Validated plugins mapping
        """
        for harness_name, repo_map in value.items():
            if not harness_name.strip() or harness_name != harness_name.strip():
                raise ValueError(
                    f"Harness name must be a non-empty trimmed string: {harness_name!r}"
                )
            for repo_name, plugin_names in repo_map.items():
                validate_safe_name(repo_name, "Repository name")
                for plugin_name in plugin_names:
                    validate_safe_name(plugin_name, "Plugin name")
        return value
