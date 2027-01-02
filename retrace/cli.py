"""Command line interface for Retrace."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .audit import scan_run, scan_runs
from .completions import completion_script
from .core import (
    RETRACE_VERSION,
    RetraceError,
    branch_from,
    diff_runs,
    export_run,
    import_run,
    init_project,
    list_runs,
    load_manifest,
    load_run,
    normalize_labels,
    prune_runs,
    rerun_from,
    run_directory,
    run_manifest,
    run_summary,
)
from .doctor import run_doctor
from .notify import dispatch_notifications, normalize_notify_targets
from .redact import build_rules
from .report import render_markdown_report, render_report
from .schedule import build_schedule, format_schedule_text
from .search import search_runs
from .stats import compute_stats
from .triage import find_last_good_run, guard_status, last_good_context
from .ui_server import serve_ui
from .verify import verify_runs
from .watch import watch_manifest, watched_files

_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([kmgt]?i?b?)?\s*$", re.IGNORECASE)


def _parse_size_bytes(raw: str | None) -> int | None:
    if raw is None:
        return None
    match = _SIZE_RE.match(str(raw))
    if not match:
        raise RetraceError(f"invalid size: {raw!r} (use e.g. 500MB, 1GB)")
    try:
        amount = float(match.group(1))
    except ValueError as exc:
        raise RetraceError(f"invalid size: {raw!r}") from exc
    unit = (match.group(2) or "b").lower()
    multipliers = {
        "b": 1,
        "k": 1024,
        "kb": 1024,
        "kib": 1024,
        "m": 1024**2,
        "mb": 1024**2,
        "mib": 1024**2,
        "g": 1024**3,
        "gb": 1024**3,
        "gib": 1024**3,
        "t": 1024**4,
        "tb": 1024**4,
        "tib": 1024**4,
    }
    value = int(amount * multipliers.get(unit, 0))
    if value <= 0:
        raise RetraceError("size must be greater than zero")
    return value


def _fmt_status(status: str) -> str:
    return {"passed": "passed", "failed": "failed", "running": "running"}.get(
        status, status
    )


def _format_duration_ms(value: float) -> str:
    milliseconds = max(0, int(value))
    if milliseconds < 1000:
        return f"{milliseconds}ms"
    seconds = milliseconds / 1000
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, remainder = divmod(int(seconds), 60)
    return f"{minutes}m {remainder}s"


def _format_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GiB"


def _project_dir(raw: str) -> Path:
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    return root


def _parse_label_args(items: Sequence[str] | None) -> dict[str, str]:
    raw: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise RetraceError(f"label must be KEY=VALUE: {item!r}")
        key, value = item.split("=", 1)
        raw[key.strip()] = value.strip()
    return normalize_labels(raw)


def print_run_summary(run: dict[str, Any]) -> None:
    steps = run.get("steps", [])
    total = len(steps)
    print(f"Run {run.get('run_id', '-')}: {_fmt_status(str(run.get('status', '-')))}")
    print(f"Project: {run.get('project', '-')}")
    for index, step in enumerate(steps, start=1):
        detail_parts = [f"{step.get('duration_ms', 0)}ms"]
        if step.get("exit_code") is not None:
            detail_parts.append(f"exit {step['exit_code']}")
        if step.get("error"):
            detail_parts.append(str(step["error"]))
        detail = ", ".join(detail_parts)
        print(
            f"  [{index}/{total}] {step.get('id', '?')}: {step.get('status', '?')} ({detail})"
        )
        for pattern in step.get("missing_outputs", []):
            print(f"      warning: declared output matched nothing: {pattern}")
    if run.get("failed_step"):
        print(f"Failed step: {run['failed_step']}")
    if run.get("logs_recorded") is False:
        print("Logs: omitted (privacy mode)")


def print_run_detail(run: dict[str, Any], project_root: Path) -> None:
    run_dir = run_directory(project_root, run)
    print(f"Run: {run.get('run_id', '-')}")
    print(f"Project: {run.get('project', '-')}")
    print(f"Status: {run.get('status', '-')}")
    print(f"Started: {run.get('started_at')}")
    print(f"Ended: {run.get('ended_at')}")
    print(f"Retrace: {run.get('retrace_version')}")
    if run.get("logs_recorded") is False:
        print("Logs: omitted (privacy mode)")
    print(f"Run directory: {run_dir}")
    if isinstance(run.get("labels"), dict) and run["labels"]:
        print(
            "Labels: "
            + ", ".join(f"{key}={value}" for key, value in run["labels"].items())
        )
    if run.get("parent_run_id"):
        print(f"Parent run: {run['parent_run_id']}")
    if run.get("branch_reason"):
        print(f"Branch reason: {run['branch_reason']}")
    if run.get("failed_step"):
        print(f"Failed step: {run['failed_step']}")
    print()

    for number, step in enumerate(run.get("steps", []), start=1):
        print(f"[{number}] {step.get('id', '?')} — {step.get('status', '?')}")
        print(f"    command: {step.get('command', '-')}")
        print(f"    cwd: {step.get('cwd', '-')}")
        print(f"    duration: {step.get('duration_ms', 0)} ms")
        print(f"    exit code: {step.get('exit_code')}")
        if step.get("error"):
            print(f"    error: {step['error']}")
        print(f"    stdout: {step.get('stdout_path', '-')}")
        print(f"    stderr: {step.get('stderr_path', '-')}")

        if step.get("inputs"):
            print("    inputs:")
            for item in step["inputs"]:
                print(
                    f"      - {item.get('path', '-')} ({item.get('size', '?')} B, "
                    f"sha256 {item.get('sha256', '-')})"
                )
        if step.get("outputs"):
            print("    outputs:")
            for item in step["outputs"]:
                print(
                    f"      - {item.get('path', '-')} ({item.get('size', '?')} B, "
                    f"sha256 {item.get('sha256', '-')})"
                )
        for pattern in step.get("missing_outputs", []):
            print(f"    warning: declared output matched nothing: {pattern}")
        print()


def _short(value: Any, limit: int = 120) -> str:
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _artifact_text(record: dict[str, Any] | None) -> str:
    if not isinstance(record, dict):
        return "—"
    size = record.get("size", "?")
    digest = str(record.get("sha256") or "-")
    return f"{size} B, sha256 {digest[:16]}{'…' if len(digest) > 16 else ''}"


def _log_text(record: dict[str, Any] | None) -> str:
    if not isinstance(record, dict):
        return "—"
    if not record.get("exists"):
        error = record.get("error")
        return f"missing ({error})" if error else "missing"
    return f"{_artifact_text(record)}"


def print_diff(diff: dict[str, Any]) -> None:
    left = diff["left"]
    right = diff["right"]
    print(f"Diff {left['run_id']} -> {right['run_id']}")
    print(f"Identical: {'yes' if diff['identical'] else 'no'}")
    for change in diff["run_changes"]:
        print(
            f"  run.{change['field']}: {_short(change['left'])} -> {_short(change['right'])}"
        )
    for change in diff.get("label_changes", []):
        print(
            f"  label.{change['key']}: {_short(change['left'])} -> {_short(change['right'])}"
        )
    for change in diff["environment_changes"]:
        print(
            f"  environment.{change['field']}: {_short(change['left'])} -> {_short(change['right'])}"
        )
    steps = diff["steps"]
    for step_id in steps["added"]:
        print(f"  + step {step_id}")
    for step_id in steps["removed"]:
        print(f"  - step {step_id}")
    for step in steps["changed"]:
        print(f"  ~ step {step['id']}")
        for change in step["changes"]:
            field = change["field"]
            if field in ("input", "output"):
                path = change["path"]
                kind = change["kind"]
                if kind == "added":
                    print(f"      + {field} {path}: {_artifact_text(change['right'])}")
                elif kind == "removed":
                    print(f"      - {field} {path}: {_artifact_text(change['left'])}")
                else:
                    print(
                        f"      ~ {field} {path}: {_artifact_text(change['left'])} -> {_artifact_text(change['right'])}"
                    )
            elif field in ("stdout", "stderr"):
                print(
                    f"      ~ {field}: {_log_text(change['left'])} -> {_log_text(change['right'])}"
                )
            else:
                print(
                    f"      ~ {field}: {_short(change['left'])} -> {_short(change['right'])}"
                )
    for item in steps["timing"]:
        delta = item["delta_ms"]
        sign = "+" if delta >= 0 else ""
        print(
            f"  timing {item['id']}: {item['left_ms']}ms -> {item['right_ms']}ms ({sign}{delta}ms)"
        )
    if diff["identical"]:
        print("No semantic differences. (Timing-only changes may appear above.)")


def cmd_init(args: argparse.Namespace) -> int:
    try:
        manifest_path = init_project(args.path)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Created {manifest_path}")
    print("Next: retrace run retrace.json")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    """Run one shell command directly and record it without a manifest file."""
    try:
        project_root = _project_dir(args.project)
        labels = _parse_label_args(args.labels)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    parts = list(args.command or [])
    if parts and parts[0] == "--":
        parts = parts[1:]
    if not parts:
        print(
            "error: provide a command after --, for example: retrace record -- echo hello",
            file=sys.stderr,
        )
        return 2
    command_text = (
        subprocess_list2cmdline(parts) if sys.platform == "win32" else shlex.join(parts)
    )
    name = (args.name or "命令记录").strip()
    if not name:
        name = "命令记录"
    if len(name) > 60:
        print("error: --name must be at most 60 characters", file=sys.stderr)
        return 2
    manifest_data: dict[str, Any] = {
        "name": name,
        "steps": [{"id": "command", "run": command_text}],
    }
    if args.no_logs:
        manifest_data["record_logs"] = False
    notify_targets = normalize_notify_targets(args.notify, field="--notify")
    if notify_targets:
        manifest_data["notify"] = notify_targets
    if args.dry_run:
        print(
            f"Plan: {name} (1 step) — dry run, no command executed and no run record written."
        )
        print(f"Project: {project_root}")
        print(f"  [1/1] command: {command_text}")
        if notify_targets:
            print(f"  Notifications: {len(notify_targets)} target(s)")
        return 0
    try:
        with tempfile.TemporaryDirectory(prefix="retrace-record-") as temp_dir:
            manifest_path = Path(temp_dir) / "retrace.json"
            manifest_path.write_text(
                json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            run = run_manifest(
                manifest_path,
                project_root=project_root,
                labels=labels,
                redact_patterns=args.redact or None,
                record_logs=False if args.no_logs else None,
            )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_run_summary(run)
    print(f"Run directory: {run_directory(project_root, run)}")
    return 0 if run["status"] == "passed" else 1


def subprocess_list2cmdline(parts: list[str]) -> str:
    import subprocess

    return subprocess.list2cmdline(parts)


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        results = verify_runs(project_root, args.run_id)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        payload: Any = results[0] if args.run_id else results
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if all(item.get("ok") for item in results) else 1
    if not results:
        print("No runs to verify.")
        return 0
    all_ok = True
    for result in results:
        run_id = result.get("run_id", "-")
        if result.get("ok"):
            print(
                f"OK {run_id}: {result.get('files_checked', 0)} file(s), "
                f"{result.get('logs_checked', 0)} log(s) verified"
            )
            continue
        all_ok = False
        issues = result.get("issues") or []
        print(f"FAILED {run_id}: {len(issues)} issue(s)")
        for issue in issues:
            reason = issue.get("reason", "issue")
            path = issue.get("path", "-")
            step = issue.get("step")
            prefix = f"[{step}] " if step else ""
            print(f"  - {prefix}{reason}: {path}")
    return 0 if all_ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    if args.dry_run:
        try:
            project_root, manifest = load_manifest(manifest_path)
            labels = _parse_label_args(args.labels)
            notify_targets = normalize_notify_targets(args.notify, field="--notify")
            build_rules(list(manifest.get("redact") or []) + list(args.redact or []))
        except RetraceError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        steps = manifest.get("steps", [])
        print(
            f"Plan: {manifest.get('name', '-')} ({len(steps)} steps) — dry run, "
            "no commands executed and no run record written."
        )
        print(f"Project: {project_root}")
        merged_labels = {
            **(
                manifest.get("labels")
                if isinstance(manifest.get("labels"), dict)
                else {}
            ),
            **labels,
        }
        if merged_labels:
            print(
                "Labels: "
                + ", ".join(
                    f"{key}={value}"
                    for key, value in normalize_labels(merged_labels).items()
                )
            )
        if args.no_logs or manifest.get("record_logs") is False:
            print(
                "Logs: omitted (privacy mode; exit codes, timing and hashes are kept)"
            )
        if notify_targets or manifest.get("notify"):
            print("Notifications: enabled on failure/recovery")
        for index, step in enumerate(steps, start=1):
            print(
                f"  [{index}/{len(steps)}] {step.get('id', '?')}: {step.get('run', '-')}"
            )
            details = []
            if step.get("cwd"):
                details.append(f"cwd={step['cwd']}")
            if step.get("timeout_seconds") is not None:
                details.append(f"timeout={step['timeout_seconds']}s")
            if step.get("inputs"):
                details.append("inputs=" + ", ".join(str(x) for x in step["inputs"]))
            if step.get("outputs"):
                details.append("outputs=" + ", ".join(str(x) for x in step["outputs"]))
            if details:
                print("      " + "  ".join(details))
        return 0
    try:
        labels = _parse_label_args(args.labels)
        run = run_manifest(
            manifest_path,
            labels=labels,
            redact_patterns=args.redact or None,
            record_logs=False if args.no_logs else None,
            notify=args.notify or None,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    project_root = manifest_path.resolve().parent
    print_run_summary(run)
    print(f"Run directory: {run_directory(project_root, run)}")
    return 0 if run["status"] == "passed" else 1


def cmd_list(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.limit is not None and args.limit < 1:
        print("error: --limit must be at least 1", file=sys.stderr)
        return 2
    runs = list_runs(project_root)
    if args.status:
        runs = [run for run in runs if run.get("status") == args.status]
    try:
        label_filter = _parse_label_args(args.labels)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if label_filter:
        runs = [
            run
            for run in runs
            if all(
                (run.get("labels") or {}).get(key) == value
                for key, value in label_filter.items()
            )
        ]
    if args.limit is not None:
        runs = runs[: args.limit]
    if args.json:
        print(
            json.dumps([run_summary(run) for run in runs], ensure_ascii=False, indent=2)
        )
        return 0
    if not runs:
        print("No runs yet. Run `retrace run retrace.json` first.")
        return 0

    print(f"{'RUN ID':<28} {'STATUS':<8} {'STARTED':<22} {'PROJECT'}")
    for run in runs:
        print(
            f"{run.get('run_id', '-'):<28} {run.get('status', '-'):<8} "
            f"{run.get('started_at', '-')!s:<22} {run.get('project', '-')}"
        )
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        result = search_runs(
            project_root,
            args.query,
            status=args.status,
            since=args.since,
            labels=_parse_label_args(args.labels),
            limit=args.limit,
            context=args.context,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["results"] else 1
    if not result["results"]:
        print(f"No runs matched {args.query!r}.")
        return 1
    print(
        f"Found {result['total']} matching run(s) for {args.query!r} "
        f"(showing {result['returned']}):"
    )
    for item in result["results"]:
        print(
            f"{item.get('run_id', '-'):<28} {item.get('status', '-'):<8} "
            f"{item.get('started_at', '-')!s:<22} {item.get('project', '-')}"
        )
        for snippet in item.get("matches", []):
            print(f"    {snippet['field']}: {snippet['snippet']}")
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        max_size_bytes = _parse_size_bytes(args.max_size)
        if not args.dry_run and not args.yes:
            preview = prune_runs(
                project_root,
                keep=args.keep,
                max_size_bytes=max_size_bytes,
                dry_run=True,
            )
            count = len(preview["removed"])
            if count:
                is_tty = bool(getattr(sys.stdin, "isatty", lambda: False)())
                if not is_tty:
                    print(
                        f"error: would remove {count} run(s); re-run with --yes to confirm.",
                        file=sys.stderr,
                    )
                    return 2
                limit_note = (
                    f", keeping under {_format_bytes(max_size_bytes)}"
                    if max_size_bytes is not None
                    else ""
                )
                print(
                    f"This will permanently remove {count} run(s); keeping the newest "
                    f"{len(preview['kept'])} (keep={args.keep}{limit_note})."
                )
                answer = input("Type yes to continue: ").strip().lower()
                if answer not in ("y", "yes"):
                    print("Cancelled; nothing was removed.")
                    return 1
        result = prune_runs(
            project_root,
            keep=args.keep,
            max_size_bytes=max_size_bytes,
            dry_run=args.dry_run,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    verb = "Would remove" if result["dry_run"] else "Removed"
    size_note = ""
    if result.get("freed_bytes"):
        size_note = f", freeing {_format_bytes(result['freed_bytes'])}"
    print(
        f"{verb} {len(result['removed'])} run(s); keeping {len(result['kept'])} newest "
        f"(keep={args.keep}{size_note})."
    )
    for run_id in result["removed"]:
        print(f"  - {run_id}")
    cleaned_invalid = result.get("cleaned_invalid") or []
    cleaned_backups = result.get("cleaned_backups") or []
    if cleaned_invalid or cleaned_backups:
        print(
            f"Also cleaned {len(cleaned_invalid)} corrupt run folder(s) and "
            f"{len(cleaned_backups)} backup folder(s)."
        )
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp import install_mcp_config, serve

    try:
        project_root = _project_dir(args.project)
        if args.install:
            path = install_mcp_config(project_root, force=args.force)
            print(f"已写入 MCP 配置：{path}")
            print(
                "支持项目级 .mcp.json 的 MCP 客户端（如 Claude Code）重启后即可读取这个项目的运行记录；"
                "Cursor / Codex 等可复制 mcpServers.retrace 配置使用。"
            )
            return 0
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return serve(project_root)


def cmd_show(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        run = load_run(project_root, args.run_id)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(run, ensure_ascii=False, indent=2))
    else:
        print_run_detail(run, project_root)
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        diff = diff_runs(project_root, args.left, args.right)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(diff, ensure_ascii=False, indent=2))
    else:
        print_diff(diff)
    return 0 if diff["identical"] else 1


def cmd_last_good(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        context = last_good_context(project_root, args.run_id)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(context, ensure_ascii=False, indent=2))
        return 0
    run = context["run"]
    baseline = context.get("baseline")
    print(f"Run {run.get('run_id')} ({run.get('status')})")
    if baseline is None:
        print("No earlier passed run for the same task was found.")
        return 0
    print(
        f"Last good: {baseline.get('run_id')} "
        f"({baseline.get('started_at')}, {baseline.get('step_count')} step(s))"
    )
    diff = context.get("diff")
    if isinstance(diff, dict):
        print_diff(diff)
    for tip in context.get("advice") or []:
        print(f"- {tip}")
    return 0


def cmd_guard(args: argparse.Namespace) -> int:
    try:
        manifest_path = Path(args.manifest).expanduser().resolve()
        _, manifest = load_manifest(manifest_path)
        project_root = (
            Path(args.project).expanduser().resolve()
            if args.project
            else manifest_path.parent
        )
        result = guard_status(project_root, manifest_path, max_age=args.max_age)
        targets = normalize_notify_targets(args.notify, field="--notify")
        manifest_targets = normalize_notify_targets(
            manifest.get("notify"), field="manifest.notify"
        )
        if not result["ok"] and (targets or manifest_targets):
            summary_payload = {
                "run_id": result.get("last_success_run_id") or "-",
                "project": result.get("task"),
                "status": "stale",
                "checked_at": result.get("checked_at"),
                "max_age": result.get("max_age"),
                "error": (
                    "最近一次成功运行已超过允许间隔"
                    if result.get("last_success_run_id")
                    else "还没有成功运行记录"
                ),
            }
            result["notifications"] = dispatch_notifications(
                [*manifest_targets, *targets], "stale", summary_payload
            )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["ok"]:
        print(
            f"OK {result['task']}: last passed run {result['last_success_run_id']} "
            f"at {result['last_success_at']} (max age {result['max_age']})"
        )
    else:
        print(
            f"STALE {result['task']}: no fresh passed run within {result['max_age']} "
            f"(last success: {result.get('last_success_at') or 'never'})"
        )
        for item in result.get("notifications") or []:
            if not item.get("ok"):
                print(
                    f"warning: notification to {item.get('target')} failed: "
                    f"{item.get('error', item.get('status'))}",
                    file=sys.stderr,
                )
    return 0 if result["ok"] else 1


def cmd_schedule(args: argparse.Namespace) -> int:
    try:
        payload = build_schedule(
            Path(args.manifest), at=args.at, notify=list(args.notify or [])
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(format_schedule_text(payload))
    return 0


def cmd_rerun(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        labels = _parse_label_args(args.labels)
        run = rerun_from(
            project_root,
            args.run_id,
            args.from_step,
            reason=args.reason,
            labels=labels,
            redact_patterns=args.redact or None,
            record_logs=False if args.no_logs else None,
            notify=args.notify or None,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_run_summary(run)
    print(
        f"Rerun of: {run.get('rerun_of')} (from {run.get('rerun_from') or args.from_step})"
    )
    if run.get("branch_reason"):
        print(f"Branch reason: {run['branch_reason']}")
    print(f"Run directory: {run_directory(project_root, run)}")
    return 0 if run["status"] == "passed" else 1


def cmd_branch(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        labels = _parse_label_args(args.labels)
        run = branch_from(
            project_root,
            args.run_id,
            reason=args.reason,
            labels=labels,
            redact_patterns=args.redact or None,
            record_logs=False if args.no_logs else None,
            notify=args.notify or None,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_run_summary(run)
    print(f"Branched from: {run.get('parent_run_id')}")
    if run.get("branch_reason"):
        print(f"Branch reason: {run['branch_reason']}")
    print(f"Run directory: {run_directory(project_root, run)}")
    return 0 if run["status"] == "passed" else 1


def cmd_watch(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest)
    try:
        project_root, paths = watched_files(manifest_path, args.path)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"Watching {len(paths)} file(s) in {project_root} (Ctrl+C to stop)…",
        flush=True,
    )

    def on_run(run: dict[str, Any], changed: list[str]) -> None:
        if changed:
            names = ", ".join(Path(item).name for item in changed[:5])
            if len(changed) > 5:
                names += f" 等 {len(changed)} 个文件"
            print(f"\n[change] {names}", flush=True)
        else:
            print("\n[initial]", flush=True)
        print_run_summary(run)
        print(f"Run directory: {run_directory(project_root, run)}", flush=True)

    def on_error(message: str) -> None:
        print(
            f"\n[error] {message} — still watching for the next change.",
            file=sys.stderr,
            flush=True,
        )

    try:
        watch_manifest(
            manifest_path,
            extra_paths=args.path,
            interval=args.interval,
            run_immediately=args.run_immediately,
            max_runs=args.max_runs,
            on_run=on_run,
            on_error=on_error,
        )
    except KeyboardInterrupt:
        print("\nStopped watching.")
        return 0
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_completion(args: argparse.Namespace) -> int:
    try:
        script = completion_script(args.shell)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(script, end="")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        stats = compute_stats(project_root)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    by_status = stats["by_status"]
    print(f"Project: {stats['project']}")
    print(
        "Runs: "
        f"{stats['total_runs']} "
        f"(passed {by_status.get('passed', 0)}, "
        f"failed {by_status.get('failed', 0)}, "
        f"running {by_status.get('running', 0)})"
    )
    print(f"Pass rate: {stats['pass_rate']:.1f}%")
    print(
        f"Steps: {stats['total_steps']} total, "
        f"{_format_duration_ms(stats['total_step_time_ms'])} recorded step time"
    )
    print(f"State size: {_format_bytes(stats['storage_bytes'])}")
    if stats["failed_steps"]:
        print("Top failed steps:")
        for item in stats["failed_steps"]:
            print(f"  {item['step']}: {item['count']}")
    latest = stats.get("latest_run")
    if isinstance(latest, dict):
        print(
            "Latest run: "
            f"{latest.get('run_id')} ({latest.get('status')}, "
            f"{latest.get('step_count', 0)} step(s), "
            f"{_format_duration_ms(latest.get('duration_ms', 0))})"
        )
    else:
        print("Latest run: none")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        report = run_doctor(args.project, port=args.port, fix=args.fix)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    print(f"Retrace doctor {report['version']}")
    print(f"Project: {report['project']}")
    for fix in report.get("fixes", []):
        print(f"[FIX] {fix}")
    marks = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}
    for item in report["checks"]:
        print(
            f"[{marks.get(item['status'], 'INFO')}] {item['name']}: {item['message']}"
        )
        if item.get("hint"):
            print(f"       hint: {item['hint']}")
    print(f"Result: {report['fails']} failure(s), {report['warnings']} warning(s)")
    return 0 if report["ok"] else 1


def cmd_report(args: argparse.Namespace) -> int:
    if args.compare and args.last_good:
        print(
            "error: --compare and --last-good cannot be used together", file=sys.stderr
        )
        return 2
    if args.compare and not args.run_id:
        print(
            "error: --compare requires a base run id: retrace report RUN_A --compare RUN_B",
            file=sys.stderr,
        )
        return 2
    if not args.run_id:
        print("error: report requires a run id", file=sys.stderr)
        return 2
    try:
        project_root = _project_dir(args.project)
        compare_id = args.compare
        if args.last_good:
            baseline = find_last_good_run(project_root, args.run_id)
            if baseline is None:
                raise RetraceError("no earlier passed run found for this task")
            compare_id = str(baseline["run_id"])
        if args.format == "md":
            path = render_markdown_report(
                project_root, args.run_id, args.output, compare_id=compare_id
            )
        else:
            path = render_report(
                project_root, args.run_id, args.output, compare_id=compare_id
            )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if compare_id:
        print(f"Compare report {args.run_id} vs {compare_id} -> {path}")
    else:
        print(f"Report {args.run_id} -> {path}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        return serve_ui(
            project_root,
            host=args.host,
            port=args.port,
            open_browser=not args.no_open,
            quiet=not args.verbose,
        )
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def cmd_export(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        report = scan_run(project_root, args.run_id)
        path = export_run(project_root, args.run_id, args.output)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if report["total_matches"]:
        print(
            f"warning: {report['total_matches']} possible secret match(es) found in "
            f"{report['files_with_findings']} file(s). Run `retrace scan {args.run_id} "
            "--fix` before sharing this archive.",
            file=sys.stderr,
        )
    print(f"Exported {args.run_id} -> {path}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        run = import_run(project_root, args.archive, replace=args.replace)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_run_summary(run)
    print(f"Imported {run['run_id']} -> {run_directory(project_root, run)}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    try:
        project_root = _project_dir(args.project)
        reports = scan_runs(project_root, args.run_id, fix=args.fix)
    except RetraceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
        return 0 if all(item["ok"] for item in reports) else 1
    if not reports:
        print("No runs to scan.")
        return 0
    for report in reports:
        if report["clean"]:
            print(f"OK {report['run_id']}: no likely secrets found.")
            continue
        if report["fixed"] and report["ok"]:
            state = "fixed"
        elif report["fixed"]:
            state = "partially fixed"
        else:
            state = "needs attention"
        print(
            f"{report['run_id']}: {report['total_matches']} possible secret "
            f"match(es) in {report['files_with_findings']} file(s) — {state}"
        )
        for finding in report["findings"]:
            rules = ", ".join(finding.get("rules") or [])
            detail = f"  - {finding['file']}: {finding['matches']} match(es)"
            if rules:
                detail += f" [{rules}]"
            if report["fixed"]:
                detail += (
                    " -> redacted"
                    if finding["fixed"]
                    else f" ({finding['remaining']} remaining)"
                )
            print(detail)
    if any(item["total_matches"] for item in reports) and not args.fix:
        print(
            "No secret values were printed. Run `retrace scan --fix` to redact "
            "these files in place."
        )
    return 0 if all(item["ok"] for item in reports) else 1


def cmd_desktop(args: argparse.Namespace) -> int:
    from .desktop import main as desktop_main

    desktop_argv: list[str] = []
    if args.no_open:
        desktop_argv.append("--no-open")
    if args.port:
        desktop_argv.extend(["--port", str(args.port)])
    if args.workspace:
        desktop_argv.extend(["--workspace", args.workspace])
    if args.self_test:
        desktop_argv.append("--self-test")
    return desktop_main(desktop_argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="retrace",
        description="Local-first run recorder: commands, traces, hashes, and replayable evidence.",
    )
    parser.add_argument(
        "--version", action="version", version=f"retrace {RETRACE_VERSION}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="create a starter retrace.json")
    init_parser.add_argument("path", nargs="?", default=".", help="project directory")
    init_parser.set_defaults(func=cmd_init)

    run_parser = sub.add_parser("run", help="run a manifest and record a trace")
    run_parser.add_argument(
        "manifest", nargs="?", default="retrace.json", help="path to retrace.json"
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan without executing commands or writing a run",
    )
    run_parser.add_argument(
        "--label",
        "--tag",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="attach a label/tag to this run (repeatable)",
    )
    run_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="REGEX",
        help="extra regex to redact from commands, manifests and logs (repeatable)",
    )
    run_parser.add_argument(
        "--no-logs",
        action="store_true",
        help="privacy mode: do not save stdout/stderr; exit codes, timing and hashes are kept",
    )
    run_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="notify on failure/recovery via webhook, Slack or ntfy target (repeatable)",
    )
    run_parser.set_defaults(func=cmd_run)

    record_parser = sub.add_parser(
        "record", help="record one shell command without writing a manifest"
    )
    record_parser.add_argument("--project", default=".", help="project directory")
    record_parser.add_argument("--name", help="task name (default: 命令记录)")
    record_parser.add_argument(
        "--label",
        "--tag",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="attach a label/tag to this run (repeatable)",
    )
    record_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="REGEX",
        help="extra regex to redact from commands and logs (repeatable)",
    )
    record_parser.add_argument(
        "--no-logs", action="store_true", help="privacy mode: do not save stdout/stderr"
    )
    record_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the command without executing it",
    )
    record_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="notify on failure/recovery via webhook, Slack or ntfy target (repeatable)",
    )
    record_parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="command to run (use -- before it, e.g. retrace record -- echo hello)",
    )
    record_parser.set_defaults(func=cmd_record)

    list_parser = sub.add_parser("list", help="list recorded runs")
    list_parser.add_argument("--project", default=".", help="project directory")
    list_parser.add_argument(
        "--status", choices=("passed", "failed", "running"), help="filter by status"
    )
    list_parser.add_argument("--limit", type=int, help="maximum number of runs")
    list_parser.add_argument(
        "--label",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="only show runs with this label (repeatable)",
    )
    list_parser.add_argument("--json", action="store_true", help="print JSON summaries")
    list_parser.set_defaults(func=cmd_list)

    search_parser = sub.add_parser(
        "search", help="search run ids, commands, stdout and stderr"
    )
    search_parser.add_argument("query", help="words to search for")
    search_parser.add_argument("--project", default=".", help="project directory")
    search_parser.add_argument(
        "--status", choices=("passed", "failed", "running"), help="filter by status"
    )
    search_parser.add_argument(
        "--since", help="only runs newer than 30m / 24h / 7d or an ISO date"
    )
    search_parser.add_argument(
        "--label",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="only search runs with this label (repeatable)",
    )
    search_parser.add_argument("--limit", type=int, default=20, help="maximum results")
    search_parser.add_argument(
        "--context", type=int, default=80, help="context characters around a match"
    )
    search_parser.add_argument("--json", action="store_true", help="print JSON")
    search_parser.set_defaults(func=cmd_search)

    stats_parser = sub.add_parser(
        "stats", help="show aggregate run statistics for a project"
    )
    stats_parser.add_argument("--project", default=".", help="project directory")
    stats_parser.add_argument("--json", action="store_true", help="print JSON")
    stats_parser.set_defaults(func=cmd_stats)

    doctor_parser = sub.add_parser(
        "doctor", help="check project, manifest, state and local viewer port"
    )
    doctor_parser.add_argument("--project", default=".", help="project directory")
    doctor_parser.add_argument(
        "--port", type=int, default=8765, help="viewer port to check (default 8765)"
    )
    doctor_parser.add_argument("--json", action="store_true", help="print JSON")
    doctor_parser.add_argument(
        "--fix",
        action="store_true",
        help="create only the safe .retrace/.gitignore state file when missing",
    )
    doctor_parser.set_defaults(func=cmd_doctor)

    prune_parser = sub.add_parser("prune", help="remove old recorded runs")
    prune_parser.add_argument("--project", default=".", help="project directory")
    prune_parser.add_argument(
        "--keep", type=int, default=20, help="number of newest runs to keep"
    )
    prune_parser.add_argument(
        "--max-size",
        help="also remove the oldest runs until state is under this size (e.g. 500MB, 2GB)",
    )
    prune_parser.add_argument(
        "--dry-run", action="store_true", help="show what would be removed"
    )
    prune_parser.add_argument("--json", action="store_true", help="print JSON")
    prune_parser.add_argument(
        "--yes",
        action="store_true",
        help="confirm removal without an interactive prompt",
    )
    prune_parser.set_defaults(func=cmd_prune)

    mcp_parser = sub.add_parser(
        "mcp", help="serve read-only tools to AI coding agents over MCP stdio"
    )
    mcp_parser.add_argument("--project", default=".", help="default project directory")
    mcp_parser.add_argument(
        "--install",
        action="store_true",
        help="write/merge a project-level .mcp.json for MCP clients and exit",
    )
    mcp_parser.add_argument(
        "--force",
        action="store_true",
        help="with --install, update the retrace entry in an existing .mcp.json",
    )
    mcp_parser.set_defaults(func=cmd_mcp)

    show_parser = sub.add_parser("show", help="show one recorded run")
    show_parser.add_argument("run_id")
    show_parser.add_argument("--project", default=".", help="project directory")
    show_parser.add_argument(
        "--json", action="store_true", help="print the raw run.json"
    )
    show_parser.set_defaults(func=cmd_show)

    export_parser = sub.add_parser("export", help="zip one run directory for sharing")
    export_parser.add_argument("run_id")
    export_parser.add_argument("-o", "--output", help="output zip path or directory")
    export_parser.add_argument("--project", default=".", help="project directory")
    export_parser.set_defaults(func=cmd_export)

    import_parser = sub.add_parser(
        "import", help="import a run zip exported by retrace export"
    )
    import_parser.add_argument("archive", help="run zip path")
    import_parser.add_argument("--project", default=".", help="project directory")
    import_parser.add_argument(
        "--replace",
        action="store_true",
        help="overwrite an existing run with the same id",
    )
    import_parser.set_defaults(func=cmd_import)

    verify_parser = sub.add_parser(
        "verify", help="verify recorded input/output hashes and log files"
    )
    verify_parser.add_argument("run_id", nargs="?")
    verify_parser.add_argument("--project", default=".", help="project directory")
    verify_parser.add_argument("--json", action="store_true", help="print JSON")
    verify_parser.set_defaults(func=cmd_verify)

    scan_parser = sub.add_parser("scan", help="scan recorded runs for possible secrets")
    scan_parser.add_argument("run_id", nargs="?", help="scan only this run id")
    scan_parser.add_argument("--project", default=".", help="project directory")
    scan_parser.add_argument(
        "--fix", action="store_true", help="redact findings in place"
    )
    scan_parser.add_argument("--json", action="store_true", help="print JSON")
    scan_parser.set_defaults(func=cmd_scan)

    ui_parser = sub.add_parser("ui", help="start the local read-only trace viewer")
    ui_parser.add_argument("--project", default=".", help="project directory")
    ui_parser.add_argument("--host", default="127.0.0.1", help="bind address")
    ui_parser.add_argument(
        "--port", type=int, default=8765, help="bind port (0 = random)"
    )
    ui_parser.add_argument(
        "--no-open", action="store_true", help="do not open the browser automatically"
    )
    ui_parser.add_argument(
        "--verbose", action="store_true", help="print HTTP request logs"
    )
    ui_parser.set_defaults(func=cmd_ui)

    desktop_parser = sub.add_parser(
        "desktop", help="open the Chinese desktop home page (demo + task runner)"
    )
    desktop_parser.add_argument(
        "--workspace", default=None, help="override workspace folder"
    )
    desktop_parser.add_argument(
        "--port", type=int, default=0, help="hub port (0 = random)"
    )
    desktop_parser.add_argument(
        "--no-open", action="store_true", help="do not open the browser automatically"
    )
    desktop_parser.add_argument(
        "--self-test", action="store_true", help="verify local services then exit"
    )
    desktop_parser.set_defaults(func=cmd_desktop)

    diff_parser = sub.add_parser("diff", help="compare two recorded runs")
    diff_parser.add_argument("left", help="left (older) run id")
    diff_parser.add_argument("right", help="right (newer) run id")
    diff_parser.add_argument("--project", default=".", help="project directory")
    diff_parser.add_argument(
        "--json", action="store_true", help="print the structured diff as JSON"
    )
    diff_parser.set_defaults(func=cmd_diff)

    last_good_parser = sub.add_parser(
        "last-good", help="compare a run with the previous passed run of the same task"
    )
    last_good_parser.add_argument("run_id", help="run id to inspect")
    last_good_parser.add_argument("--project", default=".", help="project directory")
    last_good_parser.add_argument("--json", action="store_true", help="print JSON")
    last_good_parser.set_defaults(func=cmd_last_good)

    guard_parser = sub.add_parser(
        "guard", help="check whether a task has a fresh successful run (stale watchdog)"
    )
    guard_parser.add_argument(
        "manifest", nargs="?", default="retrace.json", help="path to retrace.json"
    )
    guard_parser.add_argument("--project", help="project directory override")
    guard_parser.add_argument(
        "--max-age",
        default="26h",
        help="maximum allowed age of the latest passed run (default: 26h)",
    )
    guard_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="send a stale alert to this URL (repeatable)",
    )
    guard_parser.add_argument("--json", action="store_true", help="print JSON")
    guard_parser.set_defaults(func=cmd_guard)

    rerun_parser = sub.add_parser("rerun", help="rerun a recorded manifest from a step")
    rerun_parser.add_argument("run_id", help="recorded run id to rerun from")
    rerun_parser.add_argument(
        "--from",
        dest="from_step",
        required=True,
        help="step id, or 1-based step number within the recorded run",
    )
    rerun_parser.add_argument("--project", default=".", help="project directory")
    rerun_parser.add_argument("--reason", help="reason for this new attempt")
    rerun_parser.add_argument(
        "--label",
        "--tag",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="add or override a label on the new attempt",
    )
    rerun_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="REGEX",
        help="extra regex to redact from saved data",
    )
    rerun_parser.add_argument(
        "--no-logs",
        action="store_true",
        help="privacy mode: do not save stdout/stderr for this attempt",
    )
    rerun_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="notify on failure/recovery via webhook, Slack or ntfy target (repeatable)",
    )
    rerun_parser.set_defaults(func=cmd_rerun)

    branch_parser = sub.add_parser(
        "branch", help="start a fresh attempt from a recorded run's manifest"
    )
    branch_parser.add_argument("run_id", help="recorded run id to branch from")
    branch_parser.add_argument("--project", default=".", help="project directory")
    branch_parser.add_argument("--reason", help="reason for this new attempt")
    branch_parser.add_argument(
        "--label",
        "--tag",
        dest="labels",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="add or override a label on the new attempt",
    )
    branch_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="REGEX",
        help="extra regex to redact from saved data",
    )
    branch_parser.add_argument(
        "--no-logs",
        action="store_true",
        help="privacy mode: do not save stdout/stderr for this attempt",
    )
    branch_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="notify on failure/recovery via webhook, Slack or ntfy target (repeatable)",
    )
    branch_parser.set_defaults(func=cmd_branch)

    watch_parser = sub.add_parser(
        "watch", help="rerun a manifest when watched files change"
    )
    watch_parser.add_argument(
        "manifest", nargs="?", default="retrace.json", help="path to retrace.json"
    )
    watch_parser.add_argument(
        "--path",
        action="append",
        default=[],
        metavar="PATH",
        help="extra file, directory or glob to watch (repeatable)",
    )
    watch_parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="polling interval in seconds (default: 1.0)",
    )
    watch_parser.add_argument(
        "--run-immediately",
        action="store_true",
        help="run once before waiting for changes",
    )
    watch_parser.add_argument(
        "--max-runs",
        type=int,
        default=None,
        help="exit after N runs (useful for automation and tests)",
    )
    watch_parser.set_defaults(func=cmd_watch)

    completion_parser = sub.add_parser(
        "completion", help="print shell completion script"
    )
    completion_parser.add_argument(
        "shell", choices=("bash", "zsh", "fish", "powershell")
    )
    completion_parser.set_defaults(func=cmd_completion)

    schedule_parser = sub.add_parser(
        "schedule", help="print cron and Windows Task Scheduler entries for a task"
    )
    schedule_parser.add_argument(
        "manifest", nargs="?", default="retrace.json", help="path to retrace.json"
    )
    schedule_parser.add_argument(
        "--at",
        default="03:00",
        help="daily run time in 24-hour HH:MM (default: 03:00)",
    )
    schedule_parser.add_argument(
        "--notify",
        action="append",
        default=[],
        metavar="URL",
        help="include this notification target in generated commands (repeatable)",
    )
    schedule_parser.add_argument("--json", action="store_true", help="print JSON")
    schedule_parser.set_defaults(func=cmd_schedule)

    report_parser = sub.add_parser(
        "report", help="write a single-file offline HTML report"
    )
    report_parser.add_argument("run_id", nargs="?")
    report_parser.add_argument(
        "--compare",
        metavar="RUN_ID",
        help="include a two-run comparison with this second run id",
    )
    report_parser.add_argument(
        "--last-good",
        action="store_true",
        help="automatically compare with the previous passed run of the same task",
    )
    report_parser.add_argument(
        "--format",
        choices=("html", "md"),
        default="html",
        help="report format (default: html)",
    )
    report_parser.add_argument("-o", "--output", help="output path or directory")
    report_parser.add_argument("--project", default=".", help="project directory")
    report_parser.set_defaults(func=cmd_report)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
