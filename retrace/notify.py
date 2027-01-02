"""Best-effort, opt-in notifications on run failure or recovery.

Notifications only include redacted run metadata (project, status, failed
step, error). Logs are never sent. Network failures never change a run's
recorded status.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from .core import RetraceError

MAX_NOTIFY_TARGETS = 10
MAX_NOTIFY_URL_LENGTH = 2048
NOTIFY_TIMEOUT_SECONDS = 5.0


def normalize_notify_targets(value: Any, *, field: str = "notify") -> list[str]:
    """Validate manifest/CLI notification targets and return a deduped list."""
    if value is None:
        return []
    if isinstance(value, str):
        raw_items: list[Any] = [value]
    elif isinstance(value, (list, tuple)):
        raw_items = list(value)
    else:
        raise RetraceError(f"{field} must be a URL string or a list of URL strings")
    if len(raw_items) > MAX_NOTIFY_TARGETS:
        raise RetraceError(f"{field} may contain at most {MAX_NOTIFY_TARGETS} targets")
    result: list[str] = []
    for raw in raw_items:
        if not isinstance(raw, str) or not raw.strip():
            raise RetraceError(f"{field} entries must be non-empty URL strings")
        url = raw.strip()
        if (
            len(url) > MAX_NOTIFY_URL_LENGTH
            or any(ch.isspace() or ord(ch) < 32 for ch in url)
            or any(ch in "\"'<>`" for ch in url)
        ):
            raise RetraceError(f"{field} contains an invalid URL")
        parsed = urllib.parse.urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme == "ntfy":
            if not parsed.netloc or not parsed.path.strip("/"):
                raise RetraceError("ntfy target must look like ntfy://host/topic")
        elif scheme in ("http", "https"):
            if not parsed.netloc:
                raise RetraceError(f"{field} contains an invalid URL: {url}")
        else:
            raise RetraceError(
                f"{field} only supports http://, https:// or ntfy:// targets"
            )
        if url not in result:
            result.append(url)
    return result


def _format_text(event: str, summary: dict[str, Any]) -> str:
    project = str(summary.get("project") or "(未命名任务)")
    run_id = summary.get("run_id") or "-"
    if event == "failed":
        title = f"[Retrace] {project}: 运行失败"
        lines = [title, f"运行: {run_id}", f"状态: {summary.get('status') or 'failed'}"]
        if summary.get("failed_step"):
            lines.append(f"失败步骤: {summary['failed_step']}")
        if summary.get("error"):
            error = str(summary["error"]).replace("\r", " ").replace("\n", " ")
            if len(error) > 500:
                error = error[:500] + "…"
            lines.append(f"错误: {error}")
        lines.append("打开 Retrace 查看失败现场与日志尾部。")
        return "\n".join(lines)
    if event == "recovered":
        title = f"[Retrace] {project}: 运行已恢复"
        return (
            f"{title}\n运行: {run_id}\n状态: passed\n"
            "本次已通过；可用 `retrace diff` 对比上一次失败运行。"
        )
    if event == "stale":
        title = f"[Retrace] {project}: 任务可能未按时运行"
        lines = [
            title,
            f"最近成功运行: {run_id}",
            f"检查时间: {summary.get('checked_at') or '-'}",
            f"允许最大间隔: {summary.get('max_age') or '-'}",
        ]
        if summary.get("error"):
            lines.append(f"说明: {summary['error']}")
        return "\n".join(lines)
    title = f"[Retrace] {project}: {event}"
    return f"{title}\n运行: {run_id}"


def _redacted_target(target: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(target)
        host = parsed.netloc.rsplit("@", 1)[-1]
        return f"{parsed.scheme}://{host}/…"
    except ValueError:
        return "target"


def _request_parts(
    target: str, event: str, summary: dict[str, Any], text: str
) -> tuple[str, bytes, dict[str, str]]:
    parsed = urllib.parse.urlsplit(target)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "ntfy":
        url = urllib.parse.urlunsplit(
            ("https", parsed.netloc, parsed.path, parsed.query, "")
        )
        headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "Title": "Retrace",
            "Priority": "high" if event in ("failed", "stale") else "default",
            "Tags": "rotating_light"
            if event in ("failed", "stale")
            else "white_check_mark",
        }
        return url, text.encode("utf-8"), headers
    if host == "hooks.slack.com":
        return (
            target,
            json.dumps({"text": text}, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json; charset=utf-8"},
        )
    if host.endswith(("discord.com", "discordapp.com")):
        return (
            target,
            json.dumps({"content": text[:1900]}, ensure_ascii=False).encode("utf-8"),
            {"Content-Type": "application/json; charset=utf-8"},
        )
    payload = {"event": event, "text": text, "run": summary}
    return (
        target,
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        {"Content-Type": "application/json; charset=utf-8"},
    )


def dispatch_notifications(
    targets: list[str],
    event: str,
    summary: dict[str, Any],
    *,
    timeout: float = NOTIFY_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    """POST one notification to each target; return per-target outcomes.

    Callers must treat failures as best-effort. Output never includes full
    webhook URLs because many webhook providers embed secrets in the path.
    """
    results: list[dict[str, Any]] = []
    text = _format_text(event, summary)
    for target in normalize_notify_targets(targets):
        try:
            url, body, headers = _request_parts(target, event, summary, text)
            request = urllib.request.Request(
                url, data=body, headers=headers, method="POST"
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
            results.append(
                {
                    "target": _redacted_target(target),
                    "ok": 200 <= int(status) < 300,
                    "status": int(status),
                }
            )
        except Exception as exc:  # noqa: BLE001 - best effort notification boundary
            results.append(
                {
                    "target": _redacted_target(target),
                    "ok": False,
                    "error": str(exc)[:200],
                }
            )
    return results


__all__ = ["dispatch_notifications", "normalize_notify_targets"]
