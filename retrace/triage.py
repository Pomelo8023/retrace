"""Failure-first triage helpers for Retrace runs.

These functions are read-only: they inspect persisted runs, find the latest
successful baseline for the same task, compare it with a failed run, and build
a compact failure context for CLI and MCP callers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import (
    RetraceError,
    diff_runs,
    list_runs,
    load_run,
    run_directory,
    run_summary,
)
from .search import parse_since

MAX_CONTEXT_LOG_CHARS = 50_000
DEFAULT_CONTEXT_LOG_CHARS = 8_000


def _parse_timestamp(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _task_key(run: dict[str, Any]) -> tuple[str, str]:
    return (
        str(run.get("project") or ""),
        str(run.get("manifest_path") or ""),
    )


def _is_older(candidate: dict[str, Any], current: dict[str, Any]) -> bool:
    candidate_at = _parse_timestamp(candidate.get("started_at"))
    current_at = _parse_timestamp(current.get("started_at"))
    if candidate_at is not None and current_at is not None:
        return candidate_at < current_at
    return str(candidate.get("run_id") or "") < str(current.get("run_id") or "")


def find_last_good_run(project_root: Path | str, run_id: str) -> dict[str, Any] | None:
    """Return the newest earlier passed run for the same task, if any."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    key = _task_key(run)
    for candidate in list_runs(root):
        if candidate.get("run_id") == run.get("run_id"):
            continue
        if candidate.get("status") != "passed":
            continue
        if _task_key(candidate) != key:
            continue
        if not _is_older(candidate, run):
            continue
        return candidate
    return None


def _failed_step_context(run: dict[str, Any]) -> dict[str, Any] | None:
    steps = [step for step in run.get("steps", []) if isinstance(step, dict)]
    failed_id = run.get("failed_step")
    selected: dict[str, Any] | None = None
    if isinstance(failed_id, str) and failed_id:
        for step in steps:
            if step.get("id") == failed_id:
                selected = step
                break
    if selected is None:
        for step in steps:
            if step.get("status") == "failed":
                selected = step
                break
    if selected is None:
        return None
    return {
        "id": selected.get("id"),
        "index": selected.get("index"),
        "status": selected.get("status"),
        "command": selected.get("command"),
        "cwd": selected.get("cwd"),
        "exit_code": selected.get("exit_code"),
        "error": selected.get("error"),
        "duration_ms": selected.get("duration_ms"),
        "inputs": selected.get("inputs") or [],
        "outputs": selected.get("outputs") or [],
        "missing_outputs": selected.get("missing_outputs") or [],
        "logs_recorded": selected.get("logs_recorded", run.get("logs_recorded", True)),
    }


def _safe_log_path(
    project_root: Path, run: dict[str, Any], step_id: str, stream: str
) -> Path | None:
    run_dir = run_directory(project_root, run).resolve()
    steps = run.get("steps", [])
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or step.get("id") != step_id:
            continue
        relative = step.get(f"{stream}_path")
        if not isinstance(relative, str) or not relative:
            return None
        candidate = (run_dir / relative).resolve()
        try:
            candidate.relative_to(run_dir)
        except (OSError, ValueError):
            return None
        return candidate if candidate.is_file() else None
    return None


def _read_tail(path: Path | None, limit_chars: int) -> str:
    if path is None or limit_chars <= 0:
        return ""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            # UTF-8 can need up to 4 bytes per character; read a modest tail
            # window and clip by characters after decoding.
            read_bytes = min(size, max(limit_chars * 4, 16384))
            if size > read_bytes:
                handle.seek(size - read_bytes)
            data = handle.read(read_bytes)
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    if len(text) > limit_chars:
        text = text[-limit_chars:]
    return text


def _diff_highlights(diff: dict[str, Any]) -> dict[str, Any]:
    steps = diff.get("steps") if isinstance(diff.get("steps"), dict) else {}
    changed_steps: list[dict[str, Any]] = []
    for item in steps.get("changed", []):
        if not isinstance(item, dict):
            continue
        changes = item.get("changes") or []
        fields = sorted(
            {
                str(change.get("field"))
                for change in changes
                if isinstance(change, dict) and change.get("field")
            }
        )
        changed_steps.append({"id": item.get("id"), "fields": fields})
    env_fields = [
        str(item.get("field"))
        for item in diff.get("environment_changes", [])
        if isinstance(item, dict) and item.get("field")
    ]
    return {
        "identical": bool(diff.get("identical")),
        "steps_added": list(steps.get("added") or []),
        "steps_removed": list(steps.get("removed") or []),
        "changed_steps": changed_steps,
        "environment_changed": env_fields,
    }


def last_good_context(project_root: Path | str, run_id: str) -> dict[str, Any]:
    """Return a failed run alongside its previous successful baseline and diff."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    baseline = find_last_good_run(root, run_id)
    diff: dict[str, Any] | None = None
    highlights: dict[str, Any] | None = None
    if baseline is not None:
        diff = diff_runs(root, str(baseline["run_id"]), run["run_id"])
        highlights = _diff_highlights(diff)
    failed = _failed_step_context(run)
    return {
        "run": run_summary(run),
        "failed_step": failed,
        "baseline": run_summary(baseline) if baseline is not None else None,
        "diff": diff,
        "highlights": highlights,
        "advice": _advice(run, baseline, failed, highlights),
    }


def _advice(
    run: dict[str, Any],
    baseline: dict[str, Any] | None,
    failed: dict[str, Any] | None,
    highlights: dict[str, Any] | None,
) -> list[str]:
    tips: list[str] = []
    if run.get("status") == "passed":
        return ["这次运行已通过，无需处理。"]
    if failed is None:
        tips.append("没有找到失败步骤记录，请检查 run.json 或运行是否被中断。")
    else:
        exit_code = failed.get("exit_code")
        if exit_code is not None:
            tips.append(
                f"先看步骤 {failed.get('id')} 的 stderr 尾部，退出码为 {exit_code}。"
            )
        if failed.get("missing_outputs"):
            tips.append("检查 missing_outputs 声明的输出是否已生成。")
        if run.get("logs_recorded") is False or failed.get("logs_recorded") is False:
            tips.append(
                "本次运行未保存日志（隐私模式），可查看退出码、命令和哈希对比。"
            )
    if baseline is None:
        tips.append("没有更早的成功运行可作为基线，本次只能按失败步骤单独排查。")
    else:
        if highlights and highlights.get("identical"):
            tips.append(
                "本次与上次成功运行语义一致但仍失败，建议先检查外部条件或运行环境。"
            )
        elif highlights:
            if highlights.get("changed_steps"):
                ids = ", ".join(
                    str(item.get("id")) for item in highlights["changed_steps"]
                )
                tips.append(f"优先对比上次成功运行中发生变化的步骤：{ids}。")
            if highlights.get("environment_changed"):
                tips.append(
                    "环境字段有变化："
                    + ", ".join(highlights["environment_changed"])
                    + "，可先排查环境差异。"
                )
    if failed and isinstance(failed.get("command"), str):
        run_id = run.get("run_id")
        if run_id:
            tips.append(
                f"修复后可从失败步骤重跑：retrace rerun {run_id} --from {failed.get('id')}。"
            )
    return tips


def failure_context(
    project_root: Path | str,
    run_id: str,
    *,
    max_log_chars: int = DEFAULT_CONTEXT_LOG_CHARS,
) -> dict[str, Any]:
    """Build a compact, redacted failure packet for CLI and MCP callers."""
    if (
        not isinstance(max_log_chars, int)
        or isinstance(max_log_chars, bool)
        or not 0 <= max_log_chars <= MAX_CONTEXT_LOG_CHARS
    ):
        raise RetraceError(
            f"max_log_chars must be between 0 and {MAX_CONTEXT_LOG_CHARS}"
        )
    root = Path(project_root).expanduser().resolve()
    context = last_good_context(root, run_id)
    run = load_run(root, run_id)
    failed = context.get("failed_step")
    log_tails: dict[str, str] = {}
    if isinstance(failed, dict) and failed.get("logs_recorded") is not False:
        step_id = str(failed.get("id") or "")
        for stream in ("stdout", "stderr"):
            path = _safe_log_path(root, run, step_id, stream)
            tail = _read_tail(path, max_log_chars)
            if tail:
                log_tails[stream] = tail
    context["log_tails"] = log_tails
    context["log_tail_chars"] = max_log_chars
    return context


def guard_status(
    project_root: Path | str,
    manifest_path: Path | str,
    *,
    max_age: str = "26h",
) -> dict[str, Any]:
    """Check whether the task has a fresh successful run (no daemon required)."""
    from .core import load_manifest

    root_input, manifest = load_manifest(Path(manifest_path).expanduser())
    root = Path(project_root).expanduser().resolve() if project_root else root_input
    threshold = parse_since(max_age)
    if threshold is None:
        raise RetraceError("max-age must be a duration such as 30m, 24h or 7d")
    manifest_name = str(manifest["name"])
    manifest_file = Path(manifest_path).name
    candidates = [
        run
        for run in list_runs(root)
        if run.get("status") == "passed"
        and str(run.get("project") or "") == manifest_name
        and str(run.get("manifest_path") or "") == manifest_file
    ]
    latest = candidates[0] if candidates else None
    now = datetime.now(timezone.utc)
    latest_at = _parse_timestamp(latest.get("started_at")) if latest else None
    age_seconds: int | None = None
    if latest_at is not None:
        age_seconds = max(0, int((now - latest_at).total_seconds()))
    fresh = latest_at is not None and latest_at >= threshold
    return {
        "ok": fresh,
        "status": "fresh" if fresh else "stale",
        "project": str(root),
        "task": manifest_name,
        "manifest": manifest_file,
        "max_age": max_age,
        "checked_at": now.isoformat().replace("+00:00", "Z"),
        "last_success_run_id": latest.get("run_id") if latest else None,
        "last_success_at": latest.get("started_at") if latest else None,
        "age_seconds": age_seconds,
    }


__all__ = [
    "DEFAULT_CONTEXT_LOG_CHARS",
    "MAX_CONTEXT_LOG_CHARS",
    "failure_context",
    "find_last_good_run",
    "guard_status",
    "last_good_context",
]
