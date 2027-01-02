"""Polling file watcher that reruns a manifest when watched files change."""

from __future__ import annotations

import glob
import time
from pathlib import Path
from typing import Any, Callable

from .core import RetraceError, load_manifest, run_manifest

DEFAULT_IGNORES = {
    ".git",
    ".retrace",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
}


def _ignored(path: Path, root: Path) -> bool:
    try:
        parts = path.resolve().relative_to(root.resolve()).parts
    except ValueError:
        return True
    return any(part in DEFAULT_IGNORES for part in parts)


def _add_file(path: Path, root: Path, files: set[Path]) -> None:
    if not path.is_file() or _ignored(path, root):
        return
    files.add(path.resolve())


def _add_path(path: Path, root: Path, files: set[Path]) -> None:
    if path.is_file():
        _add_file(path, root, files)
    elif path.is_dir():
        if _ignored(path, root):
            return
        for child in path.rglob("*"):
            if child.is_file() and not _ignored(child, root):
                files.add(child.resolve())


def watched_files(
    manifest_path: Path, extra_paths: list[str] | None = None
) -> tuple[Path, list[Path]]:
    """Return the project root and current files to watch for a manifest."""
    manifest_path = manifest_path.expanduser().resolve()
    root, manifest = load_manifest(manifest_path)
    files: set[Path] = set()
    _add_file(manifest_path, root, files)
    for step in manifest.get("steps", []):
        for item in step.get("inputs", []):
            if not isinstance(item, str) or not item:
                continue
            candidate = (root / item).resolve()
            if glob.has_magic(item):
                for matched in glob.glob(str(root / item), recursive=True):
                    _add_path(Path(matched), root, files)
            elif candidate.is_dir():
                _add_path(candidate, root, files)
            elif not _ignored(candidate, root):
                # Track declared inputs even before they exist so creating a
                # missing input triggers a rerun on a later poll.
                files.add(candidate)
    for raw in extra_paths or []:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        if candidate.exists():
            _add_path(candidate, root, files)
        elif glob.has_magic(raw):
            for matched in glob.glob(str(candidate), recursive=True):
                _add_path(Path(matched), root, files)
        elif not _ignored(candidate, root):
            files.add(candidate.resolve())
    return root, sorted(files)


def snapshot(paths: list[Path]) -> dict[str, tuple[int, int]]:
    state: dict[str, tuple[int, int]] = {}
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        state[str(path)] = (stat.st_mtime_ns, stat.st_size)
    return state


def diff_snapshot(
    before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]
) -> list[str]:
    changed = set(before) ^ set(after)
    for key in set(before) & set(after):
        if before[key] != after[key]:
            changed.add(key)
    return sorted(changed)


def watch_manifest(
    manifest_path: Path | str,
    *,
    extra_paths: list[str] | None = None,
    interval: float = 1.0,
    run_immediately: bool = False,
    max_runs: int | None = None,
    max_polls: int | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_run: Callable[[dict[str, Any], list[str]], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Poll watched inputs and run the manifest after each change."""
    path = Path(manifest_path).expanduser().resolve()
    if not 0.05 <= interval <= 3600:
        raise RetraceError("interval must be between 0.05 and 3600 seconds")
    if max_runs is not None and (not isinstance(max_runs, int) or max_runs < 1):
        raise RetraceError("max_runs must be a positive integer")
    if max_polls is not None and (not isinstance(max_polls, int) or max_polls < 0):
        raise RetraceError("max_polls must be a non-negative integer")
    if on_run is None:
        raise RetraceError("watch requires an on_run callback")

    def report_error(exc: Exception) -> None:
        if on_error is not None:
            on_error(str(exc))

    results: list[dict[str, Any]] = []
    paths = watched_files(path, extra_paths)[1]
    current = snapshot(paths)
    first = True
    polls = 0
    while True:
        if first and run_immediately:
            try:
                run = run_manifest(path)
            except RetraceError as exc:
                report_error(exc)
            else:
                results.append(run)
                on_run(run, [])
                if max_runs is not None and len(results) >= max_runs:
                    break
            try:
                paths = watched_files(path, extra_paths)[1]
            except RetraceError as exc:
                report_error(exc)
            else:
                current = snapshot(paths)
        elif first:
            try:
                paths = watched_files(path, extra_paths)[1]
                current = snapshot(paths)
            except RetraceError as exc:
                report_error(exc)
        first = False

        if max_polls is not None and polls >= max_polls:
            break
        sleep_fn(interval)
        polls += 1
        try:
            paths = watched_files(path, extra_paths)[1]
        except RetraceError as exc:
            # The manifest may be mid-save; keep polling on the old inputs.
            report_error(exc)
            continue
        next_state = snapshot(paths)
        changed = diff_snapshot(current, next_state)
        current = next_state
        if not changed:
            continue
        try:
            run = run_manifest(path)
        except RetraceError as exc:
            # A transient invalid manifest or filesystem error must not kill
            # the watcher; the next change will be attempted again.
            report_error(exc)
            continue
        results.append(run)
        on_run(run, changed)
        if max_runs is not None and len(results) >= max_runs:
            break
        try:
            paths = watched_files(path, extra_paths)[1]
        except RetraceError as exc:
            # The manifest may have been edited while the run was executing;
            # keep watching the old file list until it is valid again.
            report_error(exc)
            continue
        current = snapshot(paths)
    return results


__all__ = [
    "DEFAULT_IGNORES",
    "diff_snapshot",
    "snapshot",
    "watch_manifest",
    "watched_files",
]
