"""Generate copy-paste cron and Windows Task Scheduler entries for a manifest."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any

from .core import RetraceError, build_cli_command_prefix, load_manifest
from .notify import normalize_notify_targets


def parse_schedule_time(value: str) -> tuple[int, int, str]:
    """Parse a 24-hour HH:MM time into (hour, minute, normalized)."""
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(value))
    if not match:
        raise RetraceError("time must use 24-hour HH:MM format, e.g. 03:15")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise RetraceError("time must be between 00:00 and 23:59")
    return hour, minute, f"{hour:02d}:{minute:02d}"


def _posix_retrace_command(args: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in args)


def _windows_retrace_command(args: list[str]) -> str:
    def quote(part: str) -> str:
        if part and not any(ch in part for ch in ' \t"'):
            return part
        return '"' + part.replace('"', '\\"') + '"'

    return " ".join(quote(part) for part in args)


def build_schedule(
    manifest_path: Path | str,
    *,
    at: str = "03:00",
    notify: list[str] | None = None,
) -> dict[str, Any]:
    """Validate a manifest and build cron/schtasks commands plus metadata."""
    path = Path(manifest_path).expanduser().resolve()
    project_root, manifest = load_manifest(path)
    project_root = project_root.resolve()
    hour, minute, normalized_at = parse_schedule_time(at)
    notify_targets = normalize_notify_targets(notify, field="--notify")
    base = build_cli_command_prefix()
    run_args = [*base, "run", str(path)]
    guard_args = [*base, "guard", str(path), "--max-age", "26h"]
    for target in notify_targets:
        run_args.extend(["--notify", target])
        guard_args.extend(["--notify", target])
    guard_hour = (hour + 2) % 24
    guard_at = f"{guard_hour:02d}:{minute:02d}"
    task = str(manifest.get("name") or "retrace")
    safe_task = re.sub(r"[^A-Za-z0-9_.-]+", "-", task).strip("-") or "retrace"
    manifest_ref = path.name
    try:
        manifest_ref = path.relative_to(project_root).as_posix()
    except ValueError:
        pass
    posix_project = shlex.quote(str(project_root))
    cron_run = f"{minute} {hour} * * * cd {posix_project} && {_posix_retrace_command(run_args)}"
    cron_guard = f"{minute} {guard_hour} * * * cd {posix_project} && {_posix_retrace_command(guard_args)}"
    win_run_cmd = f'cmd /c cd /d "{project_root}" && ' + _windows_retrace_command(
        run_args
    )
    win_guard_cmd = f'cmd /c cd /d "{project_root}" && ' + _windows_retrace_command(
        guard_args
    )
    win_run_tr = win_run_cmd.replace('"', '\\"')
    win_guard_tr = win_guard_cmd.replace('"', '\\"')
    win_run = (
        f'schtasks /Create /F /TN "Retrace\\{safe_task}-run" '
        f'/SC DAILY /ST {normalized_at} /TR "{win_run_tr}"'
    )
    win_guard = (
        f'schtasks /Create /F /TN "Retrace\\{safe_task}-guard" '
        f'/SC DAILY /ST {guard_at} /TR "{win_guard_tr}"'
    )
    return {
        "task": task,
        "project": str(project_root),
        "manifest": manifest_ref,
        "at": normalized_at,
        "guard_at": guard_at,
        "notify": len(notify_targets),
        "crontab": [cron_run, cron_guard],
        "windows_schtasks": [win_run, win_guard],
    }


def format_schedule_text(payload: dict[str, Any]) -> str:
    """Render schedule payload as copy-paste friendly Chinese instructions."""
    task = payload.get("task") or "retrace"
    at = payload.get("at") or "03:00"
    guard_at = payload.get("guard_at") or ""
    lines = [
        f"# Retrace 定时任务：{task}（每天 {at} 运行，{guard_at} 检查是否成功）",
        "# Linux / macOS：crontab -e 后粘贴以下两行",
        *[str(line) for line in payload.get("crontab") or []],
        "",
        "# Windows：管理员 PowerShell 或 CMD 中执行以下两行",
        *[str(line) for line in payload.get("windows_schtasks") or []],
        "",
        "# 提示：guard 在 26 小时内没有成功运行时返回 1；加 --notify URL 可推送告警。",
    ]
    return "\n".join(lines)


__all__ = ["build_schedule", "format_schedule_text", "parse_schedule_time"]
