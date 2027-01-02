"""Self-contained HTML report for one Retrace run, or a run comparison.

The report embeds the same read-only viewer UI plus the run document(s), diff
(optional) and stdout/stderr logs, so it can be opened from disk without a
server.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core import (
    RETRACE_VERSION,
    RetraceError,
    diff_runs,
    load_run,
    run_directory,
    run_summary,
    utc_now,
)
from .ui_server import INDEX_PATH, MAX_LOG_BYTES


def _static_log(run_dir: Path, step: dict[str, Any], stream: str) -> dict[str, Any]:
    relative = step.get(f"{stream}_path")
    if not isinstance(relative, str) or not relative:
        return {"text": "", "size": 0, "truncated": False}
    root = run_dir.resolve()
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return {
            "text": "",
            "size": 0,
            "truncated": False,
            "error": "log path escapes run directory",
        }
    if not path.is_file():
        return {"text": "", "size": 0, "truncated": False}
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            data = handle.read(MAX_LOG_BYTES + 1)
    except OSError as exc:
        return {
            "text": "",
            "size": 0,
            "truncated": False,
            "error": f"cannot read log: {exc}",
        }
    truncated = len(data) > MAX_LOG_BYTES
    if truncated:
        data = data[:MAX_LOG_BYTES]
    result = {
        "text": data.decode("utf-8", errors="replace"),
        "size": size,
        "truncated": truncated,
    }
    if truncated:
        try:
            with path.open("rb") as handle:
                handle.seek(size - MAX_LOG_BYTES)
                tail_data = handle.read(MAX_LOG_BYTES)
            result["tail_text"] = tail_data.decode("utf-8", errors="replace")
        except OSError as exc:
            result["error"] = f"cannot read log tail: {exc}"
    return result


def _script_json(payload: dict[str, Any]) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        text.replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _collect_logs(
    run: dict[str, Any],
    run_dir: Path,
    logs: dict[str, dict[str, dict[str, dict[str, Any]]]],
) -> None:
    for index, step in enumerate(run.get("steps", [])):
        if not isinstance(step, dict):
            continue
        logs.setdefault(run["run_id"], {})[str(index)] = {
            "stdout": _static_log(run_dir, step, "stdout"),
            "stderr": _static_log(run_dir, step, "stderr"),
        }


def render_report(
    project_root: Path | str,
    run_id: str,
    output: Path | str | None = None,
    *,
    compare_id: str | None = None,
) -> Path:
    """Write a single-file offline HTML report for a run or two-run diff."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    run_dir = run_directory(root, run)
    runs: list[dict[str, Any]] = [run]
    run_dirs: list[Path] = [run_dir]
    diff_payload: dict[str, Any] | None = None
    if compare_id is not None:
        if not isinstance(compare_id, str) or not compare_id.strip():
            raise RetraceError("compare run id must be a non-empty string")
        if compare_id == run_id:
            raise RetraceError("choose two different runs to compare")
        compare_run = load_run(root, compare_id)
        compare_dir = run_directory(root, compare_run)
        runs.append(compare_run)
        run_dirs.append(compare_dir)
        diff_payload = diff_runs(root, run_id, compare_id)

    try:
        template = INDEX_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RetraceError(f"cannot read UI template: {INDEX_PATH} ({exc})") from exc
    marker = "<!-- RETRACE_REPORT_DATA -->"
    if marker not in template:
        raise RetraceError("UI template is missing the report data marker")

    logs: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for item, directory in zip(runs, run_dirs):
        _collect_logs(item, directory, logs)

    payload: dict[str, Any] = {
        "generated_at": utc_now(),
        "health": {
            "status": "ok",
            "name": "retrace-report",
            "version": RETRACE_VERSION,
            "project_name": root.name,
            "read_only": True,
        },
        "runsPayload": {
            "project_name": root.name,
            "retrace_version": RETRACE_VERSION,
            "runs": [run_summary(item) for item in runs],
        },
        "runs": {item["run_id"]: item for item in runs},
        "logs": logs,
    }
    if diff_payload is not None:
        payload["diff"] = diff_payload
        payload["diffPair"] = [run_id, compare_id]
    injected = (
        "<script>window.__RETRACE_STATIC__ = " + _script_json(payload) + ";</script>\n"
    )
    html = template.replace(marker, injected, 1)
    html = html.replace("__RETRACE_NONCE__", "retrace-report")

    default_name = (
        f"retrace-compare-{run['run_id']}-{compare_id}.html"
        if compare_id is not None
        else f"retrace-{run['run_id']}.html"
    )
    target = (
        Path(output).expanduser() if output is not None else Path.cwd() / default_name
    )
    if target.is_dir():
        target = target / default_name
    target = target.resolve()
    for directory in run_dirs:
        try:
            target.relative_to(directory.resolve())
        except ValueError:
            continue
        raise RetraceError("report path must be outside the run directory")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
    except OSError as exc:
        raise RetraceError(f"cannot write report to {target}: {exc}") from exc
    return target


__all__ = ["render_report"]
