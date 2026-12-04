"""
Frozen Pydantic entity representing a discovered plugin source inside a cached repo.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict


class PluginSource(BaseModel):

    model_config = ConfigDict(frozen=True)

    repo_name: str
    plugin_name: str
    source_dir: Path
