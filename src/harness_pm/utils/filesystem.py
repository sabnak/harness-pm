"""
Stateless cross-platform filesystem primitives.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from typing import Any
from uuid import uuid4


def remove_directory(path: Path) -> None:
    """
    Remove a directory tree including read-only files on Windows

    :param path:
        Directory path to remove
    :return:
    """
    def _clear_readonly(func: Any, target: str, _exc: Any) -> None:
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_clear_readonly)
        return
    shutil.rmtree(path, onerror=_clear_readonly)


def read_json_file(file_path: Path) -> Any:
    """
    Read and parse a UTF-8 JSON file

    :param file_path:
        Path to the JSON file
    :return:
        Parsed JSON content
    """
    if not file_path.is_file():
        raise FileNotFoundError(f"File not found: {file_path}")
    raw_text = file_path.read_text(encoding="utf-8")
    return json.loads(raw_text)


def write_text_atomic(file_path: Path, content: str) -> None:
    """
    Write UTF-8 text atomically via a same-directory temporary file and os.replace

    :param file_path:
        Destination file path
    :param content:
        UTF-8 text content to write
    :return:
    """
    file_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=".harness-pm-tmp-",
        dir=str(file_path.parent),
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        os.replace(temp_path, file_path)
    except BaseException:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise


def _swap_staged_directory(staged_dir: Path, target_dir: Path) -> Path | None:
    """
    Swap staged directory into target_dir with rollback on failure

    :param staged_dir:
        Staged plugin directory ready for activation
    :param target_dir:
        Final destination directory path
    :return:
        Path to displaced backup directory if target_dir existed, else None
    """
    backup_dir: Path | None = None
    if target_dir.exists() or target_dir.is_symlink():
        backup_dir = target_dir.parent / f".harness-pm-backup-{target_dir.name}-{uuid4().hex}"
        os.rename(target_dir, backup_dir)
    try:
        os.rename(staged_dir, target_dir)
    except OSError:
        if backup_dir is not None and not target_dir.exists():
            try:
                os.rename(backup_dir, target_dir)
            except OSError:
                # Preserve backup_dir on disk if rollback also fails.
                pass
        raise
    return backup_dir


def install_directory_with_rollback(
    source_dir: Path,
    target_dir: Path,
    marker_filename: str,
    marker_payload: dict[str, str],
) -> None:
    """
    Stage a directory copy with ownership marker and swap it into target_dir safely

    :param source_dir:
        Source directory tree to copy
    :param target_dir:
        Destination directory path
    :param marker_filename:
        Ownership marker file name to write inside the staged directory
    :param marker_payload:
        JSON-serializable ownership marker mapping
    :return:
    """
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(
        tempfile.mkdtemp(prefix=".harness-pm-stage-", dir=str(target_dir.parent))
    )
    try:
        staged_plugin = staging_dir / target_dir.name
        shutil.copytree(
            source_dir,
            staged_plugin,
            symlinks=False,
            ignore=shutil.ignore_patterns(".git"),
            copy_function=shutil.copy2,
        )
        marker_path = staged_plugin / marker_filename
        marker_path.write_text(
            json.dumps(marker_payload, indent=2) + "\n",
            encoding="utf-8",
        )
        backup_dir = _swap_staged_directory(staged_plugin, target_dir)
        if backup_dir is not None and backup_dir.exists():
            remove_directory(backup_dir)
    finally:
        if staging_dir.exists():
            remove_directory(staging_dir)
