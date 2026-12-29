"""Integrity verification for recorded Retrace runs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import (
    RetraceError,
    list_runs,
    load_run,
    resolve_under,
    run_directory,
    sha256_file,
)


def verify_run(project_root: Path | str, run_id: str) -> dict[str, Any]:
    """Recompute recorded input/output hashes and check log files still exist."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    run_dir = run_directory(root, run)
    issues: list[dict[str, Any]] = []
    files_checked = 0
    logs_checked = 0

    for step in run.get("steps", []):
        if not isinstance(step, dict):
            continue
        step_id = step.get("id")
        for kind in ("inputs", "outputs"):
            items = step.get(kind) or []
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                relative = item.get("path")
                files_checked += 1
                try:
                    path = resolve_under(root, relative)
                except RetraceError:
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "unsafe_path",
                        }
                    )
                    continue
                if not path.is_file():
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "missing",
                        }
                    )
                    continue
                try:
                    size = path.stat().st_size
                    actual_sha = sha256_file(path)
                except (OSError, RetraceError) as exc:
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "unreadable",
                            "detail": str(exc),
                        }
                    )
                    continue
                expected_sha = item.get("sha256")
                expected_size = item.get("size")
                if (expected_sha and actual_sha != expected_sha) or (
                    isinstance(expected_size, int) and size != expected_size
                ):
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "changed",
                            "expected_sha256": expected_sha,
                            "actual_sha256": actual_sha,
                            "expected_size": expected_size,
                            "actual_size": size,
                        }
                    )

        for field in ("stdout_path", "stderr_path"):
            relative = step.get(field)
            if not isinstance(relative, str) or not relative:
                continue
            logs_checked += 1
            path = (run_dir / relative).resolve()
            try:
                path.relative_to(run_dir.resolve())
            except ValueError:
                issues.append(
                    {
                        "step": step_id,
                        "kind": "log",
                        "path": relative,
                        "reason": "unsafe_path",
                    }
                )
                continue
            if not path.is_file():
                issues.append(
                    {
                        "step": step_id,
                        "kind": "log",
                        "path": relative,
                        "reason": "missing",
                    }
                )

    return {
        "run_id": run_id,
        "status": run.get("status"),
        "ok": not issues,
        "files_checked": files_checked,
        "logs_checked": logs_checked,
        "issues": issues,
    }


def verify_runs(
    project_root: Path | str, run_id: str | None = None
) -> list[dict[str, Any]]:
    """Verify one run, or every parseable run in the project."""
    if run_id is not None:
        return [verify_run(project_root, run_id)]
    results: list[dict[str, Any]] = []
    for summary in list_runs(project_root):
        candidate = str(summary.get("run_id") or "")
        try:
            results.append(verify_run(project_root, candidate))
        except RetraceError as exc:
            results.append(
                {
                    "run_id": candidate,
                    "status": summary.get("status"),
                    "ok": False,
                    "files_checked": 0,
                    "logs_checked": 0,
                    "issues": [{"reason": "invalid_record", "detail": str(exc)}],
                }
            )
    return results


__all__ = ["verify_run", "verify_runs"]
