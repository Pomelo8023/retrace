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


def _markdown_fence(text: str, lang: str = "") -> str:
    fence = "~~~"
    while fence in text:
        fence += "~"
    return f"{fence}{lang}\n{text.rstrip()}\n{fence}"


def _artifact_lines(records: Any) -> list[str]:
    if not isinstance(records, list):
        return []
    lines: list[str] = []
    for item in records:
        if not isinstance(item, dict):
            continue
        path = item.get("path") or "-"
        digest = str(item.get("sha256") or "")[:16]
        size = item.get("size")
        suffix = f" ({size} B, sha256 {digest}…)" if digest else ""
        lines.append(f"  - `{path}`{suffix}")
    return lines


def render_markdown_report(
    project_root: Path | str,
    run_id: str,
    output: Path | str | None = None,
    *,
    compare_id: str | None = None,
) -> Path:
    """Write a compact, issue-ready Markdown incident report for one run."""
    from .triage import failure_context

    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    run_dir = run_directory(root, run)
    compare_run: dict[str, Any] | None = None
    baseline_dir: Path | None = None
    diff_payload: dict[str, Any] | None = None
    if compare_id is not None:
        if not isinstance(compare_id, str) or not compare_id.strip():
            raise RetraceError("compare run id must be a non-empty string")
        if compare_id == run_id:
            raise RetraceError("choose two different runs to compare")
        compare_run = load_run(root, compare_id)
        baseline_dir = run_directory(root, compare_run)
        diff_payload = diff_runs(root, compare_id, run_id)

    context = failure_context(root, run_id, max_log_chars=4000)
    summary = context["run"]
    failed = context.get("failed_step")
    lines: list[str] = [
        f"# Retrace 运行报告：{run.get('project') or '未命名任务'} · `{run_id}`",
        "",
        f"- 状态：`{run.get('status')}`",
        f"- 开始：{run.get('started_at') or '-'}",
        f"- 结束：{run.get('ended_at') or '-'}",
        f"- 步骤数：{summary.get('step_count', len(run.get('steps', [])))}",
        f"- 失败步骤：`{run.get('failed_step') or '无'}`",
        f"- 清单：`{run.get('manifest_path') or 'retrace.json'}`",
    ]
    if run.get("labels"):
        lines.append(
            "- 标签："
            + "，".join(f"`{key}={value}`" for key, value in run["labels"].items())
        )
    lines.extend(
        ["", "## 失败现场" if run.get("status") == "failed" else "## 运行摘要"]
    )
    if isinstance(failed, dict):
        lines.extend(
            [
                f"- 步骤：`{failed.get('id')}`",
                f"- 退出码：`{failed.get('exit_code') if failed.get('exit_code') is not None else '-'}`",
                f"- 耗时：`{failed.get('duration_ms', 0)} ms`",
                f"- 工作目录：`{failed.get('cwd') or '.'}`",
            ]
        )
        if failed.get("error"):
            lines.append(f"- 错误：{failed['error']}")
        if failed.get("command"):
            lines.extend(["", "命令：", _markdown_fence(str(failed["command"]), "sh")])
        if failed.get("missing_outputs"):
            lines.append(
                "- 缺失输出："
                + "，".join(f"`{item}`" for item in failed["missing_outputs"])
            )
        input_lines = _artifact_lines(failed.get("inputs"))
        if input_lines:
            lines.extend(["", "输入文件：", *input_lines])
        output_lines = _artifact_lines(failed.get("outputs"))
        if output_lines:
            lines.extend(["", "输出文件：", *output_lines])
        for stream in ("stderr", "stdout"):
            tail = (context.get("log_tails") or {}).get(stream)
            if tail:
                lines.extend(
                    [
                        "",
                        f"### {stream} 尾部",
                        _markdown_fence(tail, "text"),
                    ]
                )
    else:
        lines.append("没有失败步骤记录；运行可能处于通过或中断状态。")

    if compare_id is not None and diff_payload is not None and compare_run is not None:
        lines.extend(
            [
                "",
                "## 与基线运行对比",
                f"- 基线运行：`{compare_id}`（{compare_run.get('started_at') or '-'}，状态 `{compare_run.get('status')}`）",
                f"- 语义一致：`{'是' if diff_payload.get('identical') else '否'}`",
            ]
        )
        steps = diff_payload.get("steps") or {}
        added = steps.get("added") or []
        removed = steps.get("removed") or []
        if added:
            lines.append("- 新增步骤：" + "，".join(f"`{item}`" for item in added))
        if removed:
            lines.append("- 删除步骤：" + "，".join(f"`{item}`" for item in removed))
        for item in steps.get("changed") or []:
            if not isinstance(item, dict):
                continue
            fields = [
                str(change.get("field"))
                for change in item.get("changes") or []
                if isinstance(change, dict) and change.get("field")
            ]
            lines.append(
                f"- 变化步骤 `{item.get('id')}`：{', '.join(fields) or '有差异'}"
            )
        env_changes = diff_payload.get("environment_changes") or []
        if env_changes:
            lines.append(
                "- 环境变化："
                + "，".join(
                    f"`{item.get('field')}`"
                    for item in env_changes
                    if isinstance(item, dict)
                )
            )
        if diff_payload.get("run_changes"):
            lines.append(
                "- 运行信息变化："
                + "，".join(
                    f"`{item.get('field')}`"
                    for item in diff_payload["run_changes"]
                    if isinstance(item, dict)
                )
            )

    lines.extend(["", "## 建议", ""])
    for tip in context.get("advice") or []:
        lines.append(f"- {tip}")
    lines.extend(
        [
            "",
            "---",
            "由 Retrace 生成；日志按当前运行记录导出，分享前请确认不含敏感信息。",
            "",
        ]
    )

    default_name = (
        f"retrace-compare-{run_id}-{compare_id}.md"
        if compare_id is not None
        else f"retrace-{run_id}.md"
    )
    target = (
        Path(output).expanduser() if output is not None else Path.cwd() / default_name
    )
    if target.is_dir():
        target = target / default_name
    target = target.resolve()
    for directory in [run_dir] + ([baseline_dir] if baseline_dir is not None else []):
        try:
            target.relative_to(directory.resolve())
        except ValueError:
            continue
        raise RetraceError("report path must be outside the run directory")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines), encoding="utf-8")
    except OSError as exc:
        raise RetraceError(f"cannot write report to {target}: {exc}") from exc
    return target


__all__ = ["render_markdown_report", "render_report"]
