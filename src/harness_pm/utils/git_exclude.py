"""
Stateless .git/info/exclude resolution and marker-block patching utilities.
"""

from __future__ import annotations

from pathlib import Path


EXCLUDE_START_MARKER = "# harness-pm start"
EXCLUDE_END_MARKER = "# harness-pm end"


def _find_marker_indices(lines: list[str], target: str) -> list[int]:
    """
    Return all zero-based line indices matching target after stripping whitespace

    :param lines:
        List of text lines
    :param target:
        Target marker string
    :return:
        Matching zero-based line indices
    """
    return [idx for idx, line in enumerate(lines) if line.strip() == target]


def _resolve_marker_bounds(lines: list[str]) -> tuple[int | None, int | None]:
    """
    Locate and validate start/end harness-pm marker indices

    :param lines:
        Existing exclude file lines
    :return:
        Tuple of (start_index, end_index) or (None, None) when absent
    """
    start_indices = _find_marker_indices(lines, EXCLUDE_START_MARKER)
    end_indices = _find_marker_indices(lines, EXCLUDE_END_MARKER)
    if len(start_indices) > 1 or len(end_indices) > 1:
        raise ValueError("Duplicate harness-pm markers in .git/info/exclude")
    start_idx = start_indices[0] if start_indices else None
    end_idx = end_indices[0] if end_indices else None
    if (start_idx is None) != (end_idx is None):
        raise ValueError("Malformed harness-pm marker block in .git/info/exclude")
    if start_idx is not None and end_idx is not None and end_idx < start_idx:
        raise ValueError("Reversed harness-pm marker block in .git/info/exclude")
    return start_idx, end_idx


def resolve_exclude_path(project_path: Path) -> Path | None:
    """
    Locate .git/info/exclude if project_path is a git repository or linked worktree

    :param project_path:
        Root path of target project
    :return:
        Resolved path to info/exclude file, or None if not a git repo
    """
    git_entry = project_path / ".git"
    if git_entry.is_dir():
        return (git_entry / "info" / "exclude").resolve()
    if not git_entry.is_file():
        return None
    lines = git_entry.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].strip().lower().startswith("gitdir:"):
        return None
    raw_gitdir = lines[0].strip()[len("gitdir:"):].strip()
    if not raw_gitdir:
        return None
    gitdir = (project_path / raw_gitdir).resolve()
    commondir_file = gitdir / "commondir"
    if commondir_file.is_file():
        raw_commondir = commondir_file.read_text(encoding="utf-8").strip()
        if raw_commondir:
            gitdir = (gitdir / raw_commondir).resolve()
    return (gitdir / "info" / "exclude").resolve()


def build_updated_exclude_content(existing: str, exclude_paths: list[str]) -> str:
    """
    Produce updated exclude file text with synchronized harness-pm marker block

    :param existing:
        Existing contents of the exclude file
    :param exclude_paths:
        Relative POSIX exclude paths to place inside the managed block
    :return:
        Updated file contents
    """
    lines = existing.splitlines()
    start_idx, end_idx = _resolve_marker_bounds(lines)
    unique_paths = sorted(set(exclude_paths))
    block_lines = (
        [EXCLUDE_START_MARKER, *unique_paths, EXCLUDE_END_MARKER]
        if unique_paths
        else []
    )
    if start_idx is not None and end_idx is not None:
        new_lines = lines[:start_idx] + block_lines + lines[end_idx + 1:]
    elif block_lines:
        separator = [""] if lines and lines[-1] != "" else []
        new_lines = lines + separator + block_lines
    else:
        return existing
    return "\n".join(new_lines) + ("\n" if new_lines else "")
