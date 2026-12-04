"""
Frozen Pydantic entity representing one repository entry from repos.json.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator

from harness_pm.utils.validation import validate_safe_name


class RepoConfig(BaseModel):

    model_config = ConfigDict(frozen=True)

    name: str
    url: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        """
        Validate repository name as a filesystem-safe identifier

        :param value:
            Raw repository name
        :return:
            Validated repository name
        """
        return validate_safe_name(value, "Repository name")

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        """
        Validate repository URL is non-empty and strip outer whitespace

        :param value:
            Raw repository URL
        :return:
            Trimmed repository URL
        """
        stripped = value.strip()
        if not stripped:
            raise ValueError("Repository url must be a non-empty string")
        return stripped
