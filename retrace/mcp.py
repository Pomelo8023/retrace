"""Read-only Model Context Protocol server over stdio for Retrace."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

from .core import (
    RETRACE_VERSION,
    RetraceError,
    build_cli_command_prefix,
    diff_runs,
    list_runs,
    load_run,
    run_directory,
    run_summary,
)
from .search import search_runs
from .triage import (
    DEFAULT_CONTEXT_LOG_CHARS,
    MAX_CONTEXT_LOG_CHARS,
    failure_context,
)

DEFAULT_PROTOCOL_VERSION = "2025-06-18"
MAX_LIST_LIMIT = 100
MAX_LOG_CHARS = 200000
MAX_LOG_READ_BYTES = 2 * 1024 * 1024

TOOLS: list[dict[str, Any]] = [
    {
        "name": "retrace_list_runs",
        "description": "List recent local Retrace runs for a project, newest first, with status and duration summaries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {
                    "type": "string",
                    "description": "Project directory. Defaults to the project passed to `retrace mcp --project`.",
                },
                "status": {
                    "type": "string",
                    "enum": ["passed", "failed", "running"],
                    "description": "Only return runs with this status.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LIST_LIMIT,
                    "default": 20,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_get_run",
        "description": "Read one recorded Retrace run, including steps, hashes and log paths. Read-only: it never executes commands.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Recorded run id."},
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_diff_runs",
        "description": "Compare two recorded Retrace runs: run status, environment, commands and input/output hashes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "left": {"type": "string", "description": "Older / baseline run id."},
                "right": {"type": "string", "description": "Newer run id."},
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "required": ["left", "right"],
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_read_log",
        "description": "Read stdout or stderr text for one recorded step. Use tail=true for the end of long logs, or offset/max_chars to page. Read-only: it never executes commands.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Recorded run id."},
                "step": {
                    "type": ["string", "integer"],
                    "description": "Step id or 1-based step position.",
                },
                "stream": {
                    "type": "string",
                    "enum": ["stdout", "stderr"],
                    "default": "stdout",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Character offset used when tail is false.",
                },
                "max_chars": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_LOG_CHARS,
                    "default": 20000,
                },
                "tail": {
                    "type": "boolean",
                    "default": False,
                    "description": "Return the last max_chars characters of the log.",
                },
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "required": ["run_id", "step"],
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_search_runs",
        "description": "Search recorded Retrace runs across run ids, projects, commands, stdout and stderr. Returns matching snippets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Words to search for; all words must appear in the run.",
                },
                "status": {
                    "type": "string",
                    "enum": ["passed", "failed", "running"],
                    "description": "Optional status filter.",
                },
                "since": {
                    "type": "string",
                    "description": "Only runs newer than this duration (30m, 24h, 7d) or ISO date.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                },
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_failure_context",
        "description": "Failure-first triage for one run: failed step, error, redacted stderr/stdout tails, previous successful baseline, semantic diff highlights and next steps. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Recorded run id."},
                "max_log_chars": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": MAX_CONTEXT_LOG_CHARS,
                    "default": DEFAULT_CONTEXT_LOG_CHARS,
                    "description": "Maximum characters to return from each log tail.",
                },
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_verify_run",
        "description": "Verify the content seal, hashes and file integrity of one run or all runs. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {
                    "type": "string",
                    "description": "Optional recorded run id; omit to verify all runs.",
                },
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "retrace_stats",
        "description": "Return aggregate run counts, pass rate, failed steps and storage usage for a project. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {
                    "type": "string",
                    "description": "Project directory override.",
                },
            },
            "additionalProperties": False,
        },
    },
]

_TOOL_ARGS: dict[str, set[str]] = {
    tool["name"]: set(tool["inputSchema"].get("properties", {})) for tool in TOOLS
}


def _resolve_project(raw: Any, default: Path) -> Path:
    if raw is None:
        return default
    if not isinstance(raw, str) or not raw.strip():
        raise RetraceError("project must be a non-empty path string")
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    return root


def _validate_arguments(name: str, arguments: Any) -> dict[str, Any]:
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise RetraceError("arguments must be an object")
    unknown = set(arguments) - _TOOL_ARGS[name]
    if unknown:
        raise RetraceError(f"unknown argument(s): {', '.join(sorted(unknown))}")
    return arguments


def _limit(value: Any, default: int, maximum: int) -> int:
    if value is None:
        return default
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= maximum
    ):
        raise RetraceError(f"limit must be an integer between 1 and {maximum}")
    return value


def _integer(value: Any, default: int, minimum: int, maximum: int, field: str) -> int:
    if value is None:
        return default
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not minimum <= value <= maximum
    ):
        raise RetraceError(
            f"{field} must be an integer between {minimum} and {maximum}"
        )
    return value


def _find_step(steps: list[Any], ref: Any) -> dict[str, Any]:
    if isinstance(ref, bool) or not isinstance(ref, (str, int)):
        raise RetraceError("step must be a step id or 1-based step position")
    if isinstance(ref, int):
        position = ref
    else:
        text = ref.strip()
        if not text:
            raise RetraceError("step is required")
        matching = [
            step
            for step in steps
            if isinstance(step, dict) and str(step.get("id")) == text
        ]
        if matching:
            return matching[0]
        if not text.isdigit():
            raise RetraceError(f"step not found: {ref}")
        try:
            position = int(text)
        except ValueError as exc:
            raise RetraceError(f"step not found: {ref}") from exc
    if 1 <= position <= len(steps):
        step = steps[position - 1]
        if isinstance(step, dict):
            return step
    raise RetraceError(f"step not found: {ref}")


def _read_log(
    project: Path,
    args: dict[str, Any],
) -> dict[str, Any]:
    run_id = args.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise RetraceError("run_id is required")
    stream = args.get("stream", "stdout")
    if stream not in ("stdout", "stderr"):
        raise RetraceError("stream must be stdout or stderr")
    offset = _integer(args.get("offset"), 0, 0, 10**12, "offset")
    max_chars = _integer(args.get("max_chars"), 20000, 1, MAX_LOG_CHARS, "max_chars")
    tail = args.get("tail", False)
    if not isinstance(tail, bool):
        raise RetraceError("tail must be a boolean")

    run = load_run(project, run_id)
    step = _find_step(run.get("steps", []), args.get("step"))
    if run.get("logs_recorded") is False or step.get("logs_recorded") is False:
        raise RetraceError("logs were not recorded for this run (privacy mode)")
    relative = step.get(f"{stream}_path")
    if not isinstance(relative, str) or not relative:
        raise RetraceError(f"{stream} log not found for step {step.get('id')}")
    run_dir = run_directory(project, run).resolve()
    path = (run_dir / relative).resolve()
    try:
        path.relative_to(run_dir)
    except ValueError as exc:
        raise RetraceError("log path escapes run directory") from exc
    if not path.is_file():
        raise RetraceError(f"{stream} log file not found for step {step.get('id')}")

    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if tail and size > MAX_LOG_READ_BYTES:
                handle.seek(size - MAX_LOG_READ_BYTES)
            data = handle.read(MAX_LOG_READ_BYTES)
    except OSError as exc:
        raise RetraceError(f"cannot read {stream} log: {exc}") from exc
    text = data.decode("utf-8", errors="replace")
    bytes_truncated = size > len(data)
    if tail:
        start = max(0, len(text) - max_chars)
        chunk = text[start:]
    else:
        start = min(offset, len(text))
        chunk = text[start : start + max_chars]
    end = start + len(chunk)
    return {
        "run_id": run["run_id"],
        "step": step.get("id"),
        "stream": stream,
        "size": size,
        "offset": start,
        "text": chunk,
        "truncated": bytes_truncated or (start > 0 if tail else end < len(text)),
        "note": "offset is a character offset within the returned window"
        + (" (tail window)" if tail and bytes_truncated else ""),
    }


def _call_tool(name: str, args: dict[str, Any], default_project: Path) -> Any:
    project = _resolve_project(args.get("project"), default_project)
    if name == "retrace_list_runs":
        status = args.get("status")
        if status is not None and status not in ("passed", "failed", "running"):
            raise RetraceError(f"invalid status: {status}")
        limit = _limit(args.get("limit"), 20, MAX_LIST_LIMIT)
        matched = [
            run
            for run in list_runs(project)
            if status is None or run.get("status") == status
        ]
        return {
            "project": str(project),
            "total": len(matched),
            "runs": [run_summary(run) for run in matched[:limit]],
        }
    if name == "retrace_get_run":
        run_id = args.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            raise RetraceError("run_id is required")
        return load_run(project, run_id)
    if name == "retrace_diff_runs":
        left, right = args.get("left"), args.get("right")
        if (
            not isinstance(left, str)
            or not left.strip()
            or not isinstance(right, str)
            or not right.strip()
        ):
            raise RetraceError("left and right run ids are required")
        return diff_runs(project, left, right)
    if name == "retrace_read_log":
        return _read_log(project, args)
    if name == "retrace_search_runs":
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise RetraceError("query is required")
        return search_runs(
            project,
            query,
            status=args.get("status"),
            since=args.get("since"),
            limit=_limit(args.get("limit"), 10, 50),
            context=80,
        )
    if name == "retrace_failure_context":
        run_id = args.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            raise RetraceError("run_id is required")
        max_chars = _integer(
            args.get("max_log_chars"),
            DEFAULT_CONTEXT_LOG_CHARS,
            0,
            MAX_CONTEXT_LOG_CHARS,
            "max_log_chars",
        )
        return failure_context(project, run_id, max_log_chars=max_chars)
    if name == "retrace_verify_run":
        from .verify import verify_run, verify_runs

        run_id = args.get("run_id")
        if run_id is not None and (not isinstance(run_id, str) or not run_id.strip()):
            raise RetraceError("run_id must be a non-empty string")
        if run_id is not None:
            return verify_run(project, run_id)
        return verify_runs(project, None)
    if name == "retrace_stats":
        from .stats import compute_stats

        return compute_stats(project)
    raise RetraceError(f"unknown tool: {name}")


def _success(message_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": message_id,
        "error": {"code": code, "message": message},
    }


def handle_message(message: Any, default_project: Path) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message; notifications return None."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "Invalid Request")
    method = message.get("method")
    if not isinstance(method, str) or not method:
        return _error(message.get("id"), -32600, "Invalid Request")
    if "id" not in message:
        return None
    message_id = message.get("id")
    params = message.get("params")
    if not isinstance(params, dict):
        params = {}
    try:
        if method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str) or not version:
                version = DEFAULT_PROTOCOL_VERSION
            return _success(
                message_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "retrace", "version": RETRACE_VERSION},
                    "instructions": "Read-only access to local Retrace runs. Start with retrace_list_runs or retrace_search_runs, then use retrace_failure_context for failure triage, inspect with retrace_get_run/retrace_read_log/retrace_diff_runs, and check integrity with retrace_verify_run.",
                },
            )
        if method == "ping":
            return _success(message_id, {})
        if method == "tools/list":
            return _success(message_id, {"tools": TOOLS})
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in _TOOL_ARGS:
                return _error(message_id, -32602, f"Unknown tool: {name}")
            try:
                arguments = _validate_arguments(name, params.get("arguments"))
                result = _call_tool(name, arguments, default_project)
            except RetraceError as exc:
                return _success(
                    message_id,
                    {"content": [{"type": "text", "text": str(exc)}], "isError": True},
                )
            except Exception as exc:  # noqa: BLE001  # pragma: no cover - server boundary
                return _success(
                    message_id,
                    {
                        "content": [{"type": "text", "text": f"internal error: {exc}"}],
                        "isError": True,
                    },
                )
            return _success(
                message_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(result, ensure_ascii=False, indent=2),
                        }
                    ],
                    "isError": False,
                },
            )
        return _error(message_id, -32601, f"Method not found: {method}")
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - server boundary
        return _error(message_id, -32603, f"Internal error: {exc}")


def build_mcp_server_config(default_project: Path) -> dict[str, object]:
    """Return a project-local MCP client config entry for Retrace."""
    root = Path(default_project).expanduser().resolve()
    prefix = build_cli_command_prefix()
    return {
        "command": prefix[0],
        "args": [*prefix[1:], "mcp", "--project", str(root)],
    }


def install_mcp_config(default_project: Path, *, force: bool = False) -> Path:
    """Write/merge the project-level .mcp.json without touching other entries."""
    root = Path(default_project).expanduser().resolve()
    config_path = root / ".mcp.json"
    if config_path.is_symlink():
        raise RetraceError("refusing to write .mcp.json through a symbolic link")
    if config_path.exists() and not config_path.is_file():
        raise RetraceError(".mcp.json exists but is not a regular file")
    payload: dict[str, Any] = {}
    if config_path.exists():
        if not force:
            raise RetraceError(
                "project already has .mcp.json; pass --force to update the retrace entry"
            )
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise RetraceError(f"existing .mcp.json is not valid JSON: {exc}") from exc
        if not isinstance(existing, dict):
            raise RetraceError("existing .mcp.json must contain a JSON object")
        payload = existing
    servers = payload.get("mcpServers")
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        raise RetraceError("existing .mcp.json has a non-object mcpServers field")
    servers["retrace"] = build_mcp_server_config(root)
    payload["mcpServers"] = servers
    temp = config_path.with_name(".mcp.json.tmp")
    if temp.is_symlink():
        raise RetraceError(
            "refusing to write .mcp.json through a symbolic-link temp file"
        )
    try:
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp, config_path)
    except OSError as exc:
        raise RetraceError(f"cannot write {config_path}: {exc}") from exc
    return config_path


def serve(
    default_project: Path,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Serve newline-delimited JSON-RPC over stdio until stdin closes."""
    inp = stdin or sys.stdin
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    for raw_line in inp:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError as exc:
            response: dict[str, Any] | None = _error(
                None, -32700, f"Parse error: {exc}"
            )
        else:
            try:
                response = handle_message(message, default_project)
            except Exception as exc:  # noqa: BLE001  # pragma: no cover - server boundary
                response = _error(None, -32603, f"Internal error: {exc}")
        if response is None:
            continue
        try:
            out.write(
                json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            out.flush()
        except BrokenPipeError:
            err.write("retrace mcp: client closed the connection\n")
            return 1
    return 0
