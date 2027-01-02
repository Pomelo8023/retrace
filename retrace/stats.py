"""Project-level run statistics for Retrace."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .core import STATE_DIR, RetraceError, list_runs, run_summary


def directory_size(root: Path) -> int:
    total = 0
    if root.is_symlink():
        return total
    try:
        for path in root.rglob("*"):
            try:
                if path.is_symlink():
                    continue
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def compute_stats(
    project_root: Path | str,
    *,
    runs: list[dict[str, Any]] | None = None,
    storage_bytes: int | None = None,
) -> dict[str, Any]:
    """Compute read-only aggregate stats for a Retrace project.

    Callers that already loaded the run list (for example the desktop hub)
    can pass it here to avoid parsing every ``run.json`` twice. Passing a
    cached ``storage_bytes`` value similarly avoids walking the whole state
    directory on every UI poll.
    """
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")

    if runs is None:
        runs = list_runs(root)
    by_status: dict[str, int] = {"passed": 0, "failed": 0, "running": 0}
    failed_steps: Counter[str] = Counter()
    total_step_time_ms = 0
    total_steps = 0
    for run in runs:
        status = str(run.get("status") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        steps = run.get("steps") if isinstance(run.get("steps"), list) else []
        total_steps += len(steps)
        for step in steps:
            if isinstance(step, dict):
                duration = step.get("duration_ms", 0)
                if isinstance(duration, (int, float)) and not isinstance(
                    duration, bool
                ):
                    total_step_time_ms += int(duration)
        failed_step = run.get("failed_step")
        if status == "failed" and isinstance(failed_step, str) and failed_step:
            failed_steps[failed_step] += 1

    total_runs = len(runs)
    passed = by_status.get("passed", 0)
    summaries = [run_summary(run) for run in runs]
    return {
        "project": str(root),
        "total_runs": total_runs,
        "by_status": by_status,
        "pass_rate": round(passed / total_runs * 100, 1) if total_runs else 0.0,
        "total_steps": total_steps,
        "total_step_time_ms": total_step_time_ms,
        "storage_bytes": (
            storage_bytes
            if isinstance(storage_bytes, int)
            and not isinstance(storage_bytes, bool)
            and storage_bytes >= 0
            else directory_size(root / STATE_DIR)
        ),
        "failed_steps": [
            {"step": step, "count": count}
            for step, count in sorted(
                failed_steps.items(), key=lambda item: (-item[1], item[0])
            )[:5]
        ],
        "latest_run": summaries[0] if summaries else None,
    }


__all__ = ["compute_stats", "directory_size"]
