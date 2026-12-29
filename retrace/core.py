"""Retrace core: local-first run recording and trace storage.

Execute a linear list of steps, persist a trace, hash declared inputs/outputs,
and keep everything under `.retrace/runs/`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA_VERSION = 1
RETRACE_VERSION = "0.10.0"
STATE_DIR = ".retrace"
RUNS_DIR = "runs"
RUN_FILE = "run.json"
MANIFEST_FILE = "retrace.json"

_STEP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_LABEL_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")


class RetraceError(Exception):
    """A user-facing Retrace error."""


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise RetraceError(f"cannot read file: {path} ({exc})") from exc
    return digest.hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def write_json(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(path)
    except OSError as exc:
        raise RetraceError(f"cannot write {path}: {exc}") from exc


def file_record(path: Path, project_root: Path) -> dict[str, Any]:
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(project_root.resolve())
    except ValueError as exc:
        raise RetraceError(f"file resolves outside project root: {path}") from exc
    try:
        stat = resolved.stat()
    except OSError as exc:
        raise RetraceError(f"cannot stat file: {path} ({exc})") from exc
    return {
        "path": relative.as_posix(),
        "size": stat.st_size,
        "sha256": sha256_file(resolved),
    }


def resolve_under(root: Path, relative: str) -> Path:
    """Resolve a declared path and refuse anything escaping the project root."""
    if not isinstance(relative, str) or not relative:
        raise RetraceError("path must be a non-empty string")
    root_resolved = root.resolve()
    candidate = (root_resolved / relative).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise RetraceError(f"path escapes project root: {relative}") from exc
    return candidate


def validate_output_pattern(pattern: str) -> None:
    if not isinstance(pattern, str) or not pattern:
        raise RetraceError("output pattern must be a non-empty string")
    path = Path(pattern)
    if path.is_absolute() or ".." in path.parts:
        raise RetraceError(f"output pattern must stay inside project root: {pattern}")


def normalize_labels(raw: Any) -> dict[str, str]:
    """Validate and normalize key=value labels used to annotate runs."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise RetraceError("labels must be an object of key/value strings")
    result: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not _LABEL_KEY_RE.match(key):
            raise RetraceError(
                f"invalid label key {key!r}: use letters, digits, '.', '_' or '-' "
                "(1-40 chars, starting with a letter or digit)"
            )
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise RetraceError(f"label {key!r} must have a string value")
        text = str(value)
        if not text or len(text) > 200 or "\n" in text or "\r" in text:
            raise RetraceError(
                f"label {key!r} value must be 1-200 characters on one line"
            )
        result[key] = text
    return dict(sorted(result.items()))


def validate_manifest(data: Any) -> None:
    if not isinstance(data, dict):
        raise RetraceError("manifest must be a JSON object")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise RetraceError("manifest.name must be a non-empty string")

    allowlist = data.get("env_allowlist", [])
    if not isinstance(allowlist, list) or not all(
        isinstance(item, str) for item in allowlist
    ):
        raise RetraceError("manifest.env_allowlist must be a list of strings")

    if "labels" in data:
        normalize_labels(data.get("labels"))

    redact_patterns = data.get("redact", [])
    if not isinstance(redact_patterns, list) or not all(
        isinstance(item, str) and item.strip() for item in redact_patterns
    ):
        raise RetraceError("manifest.redact must be a list of non-empty regex strings")

    record_logs = data.get("record_logs", True)
    if not isinstance(record_logs, bool):
        raise RetraceError("manifest.record_logs must be a boolean")

    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RetraceError("manifest.steps must be a non-empty list")

    seen: set[str] = set()
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise RetraceError(f"step {index} must be an object")

        step_id = step.get("id")
        if not isinstance(step_id, str) or not _STEP_ID_RE.match(step_id):
            raise RetraceError(
                f"step {index} needs an id made of letters, digits, '.', '_' or '-'"
            )
        if step_id in seen:
            raise RetraceError(f"duplicate step id: {step_id}")
        seen.add(step_id)

        command = step.get("run")
        if not isinstance(command, str) or not command.strip():
            raise RetraceError(f"step {step_id!r} needs a non-empty 'run' command")

        for field in ("inputs", "outputs"):
            values = step.get(field, [])
            if not isinstance(values, list) or not all(
                isinstance(item, str) for item in values
            ):
                raise RetraceError(
                    f"step {step_id!r}.{field} must be a list of strings"
                )

        for pattern in step.get("outputs", []):
            validate_output_pattern(pattern)

        cwd = step.get("cwd", ".")
        if not isinstance(cwd, str) or not cwd:
            raise RetraceError(f"step {step_id!r}.cwd must be a non-empty string")

        timeout = step.get("timeout_seconds")
        if timeout is not None and (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise RetraceError(
                f"step {step_id!r}.timeout_seconds must be a positive number"
            )


def load_manifest(manifest_path: Path) -> tuple[Path, dict[str, Any]]:
    manifest_path = manifest_path.resolve()
    if not manifest_path.is_file():
        raise RetraceError(f"manifest not found: {manifest_path}")
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RetraceError(f"cannot read manifest: {manifest_path} ({exc})") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RetraceError(f"manifest is not valid JSON: {exc}") from exc
    validate_manifest(data)
    return manifest_path.parent, data


def environment_summary(project_root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    allowlist_values: dict[str, Any] = {}
    for name in sorted(dict.fromkeys(manifest.get("env_allowlist", []))):
        value = os.environ.get(name)
        if value is None:
            allowlist_values[name] = {"present": False}
        else:
            allowlist_values[name] = {"present": True, "sha256": sha256_text(value)}

    # The command runner uses the platform shell (`/bin/sh` here, cmd.exe on Windows).
    shell = os.environ.get("COMSPEC", "cmd.exe") if os.name == "nt" else "/bin/sh"

    return {
        "platform": platform.platform(),
        "system": platform.system(),
        "python_version": platform.python_version(),
        "shell": shell,
        "env_allowlist": allowlist_values,
        "project_root_name": project_root.name,
    }


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(3)}"


def collect_inputs(
    project_root: Path, step: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    missing: list[str] = []
    for relative in step.get("inputs", []):
        path = resolve_under(project_root, relative)
        if path.is_file():
            records.append(file_record(path, project_root))
        else:
            missing.append(relative)
    return records, missing


def collect_outputs(
    project_root: Path, step: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    records: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    state_root = (project_root / STATE_DIR).resolve()

    for pattern in step.get("outputs", []):
        validate_output_pattern(pattern)
        matches = sorted(project_root.glob(pattern))
        files: list[Path] = []
        for path in matches:
            if not path.is_file():
                continue
            resolved = path.resolve()
            if resolved == state_root or state_root in resolved.parents:
                continue
            files.append(path)
        if not files:
            missing.append(pattern)
            continue
        for path in files:
            record = file_record(path, project_root)
            records[record["path"]] = record
    return list(records.values()), missing


def _terminate_process(proc: subprocess.Popen) -> None:
    if os.name != "nt":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    else:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _hidden_windows_flags() -> dict[str, Any]:
    """Avoid flashing console windows for child commands of the desktop app."""
    if os.name == "nt" and getattr(sys, "frozen", False):
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _redact_log_bytes(data: bytes, rules: list[Any]) -> bytes:
    from .redact import redact_text

    text = data.decode("utf-8", errors="surrogateescape")
    return redact_text(text, rules).encode("utf-8", errors="surrogateescape")


def _pump_redacted(pipe: Any, handle: Any, rules: list[Any]) -> None:
    """Stream child output into the log file, redacting complete lines first."""
    pending = b""
    chunk_size = 64 * 1024
    while True:
        chunk = (
            pipe.read1(chunk_size) if hasattr(pipe, "read1") else pipe.read(chunk_size)
        )
        if not chunk:
            break
        pending += chunk
        pieces: list[bytes] = []
        while True:
            newline = pending.find(b"\n")
            if newline < 0:
                break
            pieces.append(_redact_log_bytes(pending[: newline + 1], rules))
            pending = pending[newline + 1 :]
        if len(pending) > chunk_size:
            pieces.append(_redact_log_bytes(pending, rules))
            pending = b""
        if pieces:
            handle.write(b"".join(pieces))
            handle.flush()
    if pending:
        handle.write(_redact_log_bytes(pending, rules))
        handle.flush()


def _run_command(
    command: str,
    cwd: Path,
    stdout_path: Path,
    stderr_path: Path,
    timeout: float | None,
    *,
    capture_logs: bool = True,
    rules: list[Any] | None = None,
) -> tuple[int | None, str | None]:
    if not capture_logs:
        try:
            if timeout is None:
                completed = subprocess.run(
                    command,
                    shell=True,
                    cwd=str(cwd),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    **_hidden_windows_flags(),
                )
                return completed.returncode, None
            popen_kwargs: dict[str, Any] = {
                "shell": True,
                "cwd": str(cwd),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                **_hidden_windows_flags(),
            }
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(command, **popen_kwargs)
            try:
                return proc.wait(timeout=timeout), None
            except subprocess.TimeoutExpired:
                _terminate_process(proc)
                return None, f"timed out after {timeout} seconds"
            except BaseException:
                _terminate_process(proc)
                raise
        except OSError as exc:
            return None, f"failed to start command: {exc}"

    if rules is None:
        return _run_command_unredacted(command, cwd, stdout_path, stderr_path, timeout)

    try:
        stdout_handle = stdout_path.open("wb")
        stderr_handle = stderr_path.open("wb")
    except OSError as exc:
        return None, f"failed to start command: {exc}"

    proc: subprocess.Popen[bytes] | None = None
    threads: list[threading.Thread] = []
    thread_errors: list[BaseException] = []
    exit_code: int | None = None
    error: str | None = None
    try:
        popen_kwargs = {
            "shell": True,
            "cwd": str(cwd),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            **_hidden_windows_flags(),
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(command, **popen_kwargs)

        def pump(pipe: Any, handle: Any) -> None:
            try:
                _pump_redacted(pipe, handle, rules)
            except BaseException as exc:  # noqa: BLE001 - surfaced after wait
                thread_errors.append(exc)
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        threads = [
            threading.Thread(
                target=pump, args=(proc.stdout, stdout_handle), daemon=True
            ),
            threading.Thread(
                target=pump, args=(proc.stderr, stderr_handle), daemon=True
            ),
        ]
        for thread in threads:
            thread.start()
        try:
            if timeout is None:
                exit_code = proc.wait()
            else:
                try:
                    exit_code = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    _terminate_process(proc)
                    error = f"timed out after {timeout} seconds"
        except BaseException:
            _terminate_process(proc)
            raise
    except OSError as exc:
        if proc is not None:
            _terminate_process(proc)
        error = error or f"failed to start command: {exc}"
    finally:
        for thread in threads:
            thread.join(timeout=10)
        if any(thread.is_alive() for thread in threads):
            for pipe in (
                proc.stdout if proc is not None else None,
                proc.stderr if proc is not None else None,
            ):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            for thread in threads:
                thread.join(timeout=2)
        if not any(thread.is_alive() for thread in threads):
            try:
                stdout_handle.close()
            except OSError:
                pass
            try:
                stderr_handle.close()
            except OSError:
                pass

    if thread_errors:
        message = f"failed to redact log stream: {thread_errors[0]}"
        error = f"{error}; {message}" if error else message
    return exit_code, error


def _run_command_unredacted(
    command: str,
    cwd: Path,
    stdout_path: Path,
    stderr_path: Path,
    timeout: float | None,
) -> tuple[int | None, str | None]:
    try:
        with (
            stdout_path.open("wb") as stdout_handle,
            stderr_path.open("wb") as stderr_handle,
        ):
            if timeout is None:
                completed = subprocess.run(
                    command,
                    shell=True,
                    cwd=str(cwd),
                    stdin=subprocess.DEVNULL,
                    stdout=stdout_handle,
                    stderr=stderr_handle,
                    check=False,
                    **_hidden_windows_flags(),
                )
                return completed.returncode, None

            popen_kwargs: dict[str, Any] = {
                "shell": True,
                "cwd": str(cwd),
                "stdin": subprocess.DEVNULL,
                "stdout": stdout_handle,
                "stderr": stderr_handle,
                **_hidden_windows_flags(),
            }
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True

            proc = subprocess.Popen(command, **popen_kwargs)
            try:
                exit_code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _terminate_process(proc)
                return None, f"timed out after {timeout} seconds"
            except BaseException:
                _terminate_process(proc)
                raise
            return exit_code, None
    except OSError as exc:
        return None, f"failed to start command: {exc}"


def ensure_state_gitignore(project_root: Path | str) -> None:
    """Keep local run logs out of Git by default; best effort and never overwrites."""
    state_dir = Path(project_root) / STATE_DIR
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        ignore = state_dir / ".gitignore"
        if not ignore.exists():
            ignore.write_text(
                "# Retrace run logs can contain sensitive output; keep them local.\n*\n!.gitignore\n",
                encoding="utf-8",
            )
    except OSError:
        pass


def run_manifest(
    manifest_path: Path | str,
    *,
    project_root: Path | str | None = None,
    start_at: int = 0,
    parent_run_id: str | None = None,
    rerun_from: str | None = None,
    branch_reason: str | None = None,
    labels: dict[str, str] | None = None,
    redact_patterns: list[str] | None = None,
    record_logs: bool | None = None,
) -> dict[str, Any]:
    """Run a manifest and return the persisted run document.

    State always lives under the project's `.retrace/runs/<run-id>/`.
    A failing step stops the run. `start_at` skips earlier manifest steps
    without executing them; `rerun_from` uses the saved manifest copy of an
    earlier run while keeping the original project root.
    """
    manifest_path = Path(manifest_path).expanduser()
    if project_root is None:
        root, manifest = load_manifest(manifest_path)
    else:
        root = Path(project_root).expanduser().resolve()
        if not root.is_dir():
            raise RetraceError(f"project directory not found: {root}")
        _, manifest = load_manifest(manifest_path)
    project_root = root

    if not isinstance(start_at, int) or isinstance(start_at, bool) or start_at < 0:
        raise RetraceError("start_at must be a non-negative integer")
    if start_at >= len(manifest["steps"]):
        raise RetraceError(f"start step index out of range: {start_at}")
    if record_logs is not None and not isinstance(record_logs, bool):
        raise RetraceError("record_logs must be a boolean")
    capture_logs = (
        manifest.get("record_logs", True) if record_logs is None else record_logs
    )

    from .redact import (
        build_rules,
        redact_file,
        redact_manifest_file,
        redact_structure,
        redact_text,
    )

    manifest_labels = (
        manifest.get("labels") if isinstance(manifest.get("labels"), dict) else {}
    )
    merged_labels = normalize_labels({**manifest_labels, **(labels or {})})
    reason_text: str | None = None
    if branch_reason is not None:
        if not isinstance(branch_reason, str) or not branch_reason.strip():
            raise RetraceError("branch reason must be a non-empty string")
        reason_text = branch_reason.strip()
        if len(reason_text) > 500:
            raise RetraceError("branch reason must be at most 500 characters")
    patterns = list(manifest.get("redact") or []) + list(redact_patterns or [])
    rules = build_rules(patterns)
    stored_labels = {
        key: redact_text(value, rules) for key, value in merged_labels.items()
    }
    if reason_text is not None:
        reason_text = redact_text(reason_text, rules)

    ensure_state_gitignore(project_root)
    runs_root = project_root / STATE_DIR / RUNS_DIR
    try:
        runs_root.mkdir(parents=True, exist_ok=True)

        run_id = new_run_id()
        while (runs_root / run_id).exists():
            run_id = new_run_id()
        run_dir = runs_root / run_id
        steps_dir = run_dir / "steps"
        steps_dir.mkdir(parents=True)

        shutil.copyfile(manifest_path.resolve(), run_dir / "manifest.json")
        redact_manifest_file(
            run_dir / "manifest.json", rules, redact_patterns=patterns or None
        )
    except OSError as exc:
        raise RetraceError(f"cannot prepare run directory: {exc}") from exc

    run: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "retrace_version": RETRACE_VERSION,
        "project": redact_text(manifest["name"], rules),
        "manifest_path": redact_text(manifest_path.name, rules),
        "started_at": utc_now(),
        "ended_at": None,
        "status": "running",
        "failed_step": None,
        "environment": redact_structure(
            environment_summary(project_root, manifest), rules
        ),
        "steps": [],
    }
    if stored_labels:
        run["labels"] = stored_labels
    if parent_run_id is not None:
        run["parent_run_id"] = parent_run_id
        run["rerun_of"] = parent_run_id
        run["rerun_from_index"] = start_at
    if rerun_from is not None:
        run["rerun_from"] = rerun_from
    if reason_text is not None:
        run["branch_reason"] = reason_text
    if not capture_logs:
        run["logs_recorded"] = False
    run_path = run_dir / RUN_FILE
    write_json(run_path, run)

    for index, step in enumerate(manifest["steps"]):
        if index < start_at:
            continue
        step_id = step["id"]
        step_dir = steps_dir / f"{index:02d}-{step_id}"
        stdout_path = step_dir / "stdout.log"
        stderr_path = step_dir / "stderr.log"
        try:
            step_dir.mkdir(parents=True, exist_ok=True)
            stdout_path.touch()
            stderr_path.touch()
        except OSError as exc:
            raise RetraceError(f"cannot prepare step {step_id!r}: {exc}") from exc

        started_at = utc_now()
        started_clock = time.monotonic()
        exit_code: int | None = None
        error: str | None = None
        status = "failed"
        input_records: list[dict[str, Any]] = []
        output_records: list[dict[str, Any]] = []
        missing_outputs: list[str] = []

        try:
            input_records, missing_inputs = collect_inputs(project_root, step)
            if missing_inputs:
                error = "input not found: " + ", ".join(missing_inputs)
                if capture_logs:
                    stderr_path.write_text(
                        redact_text(error + "\n", rules), encoding="utf-8"
                    )
            else:
                cwd = resolve_under(project_root, step.get("cwd", "."))
                if not cwd.is_dir():
                    error = f"working directory not found: {step.get('cwd', '.')}"
                    if capture_logs:
                        stderr_path.write_text(
                            redact_text(error + "\n", rules), encoding="utf-8"
                        )
                else:
                    timeout = step.get("timeout_seconds")
                    exit_code, error = _run_command(
                        step["run"],
                        cwd,
                        stdout_path,
                        stderr_path,
                        timeout,
                        capture_logs=capture_logs,
                        rules=rules,
                    )
                    if error is None and exit_code != 0:
                        error = f"command exited with code {exit_code}"

                output_records, missing_outputs = collect_outputs(project_root, step)
                if error is None:
                    status = "passed"
        except RetraceError as exc:
            error = f"{error}; {exc}" if error else str(exc)
            if capture_logs and stderr_path.stat().st_size == 0:
                stderr_path.write_text(
                    redact_text(error + "\n", rules), encoding="utf-8"
                )
            status = "failed"

        if capture_logs:
            try:
                redact_file(stdout_path, rules)
                redact_file(stderr_path, rules)
            except RetraceError as exc:
                error = f"{error}; {exc}" if error else str(exc)
                status = "failed"
        duration_ms = int((time.monotonic() - started_clock) * 1000)
        if error is not None:
            error = redact_text(error, rules)
        step_record: dict[str, Any] = {
            "id": step_id,
            "index": index,
            "command": redact_text(step["run"], rules),
            "cwd": redact_text(str(step.get("cwd", ".")), rules),
            "started_at": started_at,
            "ended_at": utc_now(),
            "duration_ms": duration_ms,
            "status": status,
            "exit_code": exit_code,
            "error": error,
            "stdout_path": stdout_path.relative_to(run_dir).as_posix(),
            "stderr_path": stderr_path.relative_to(run_dir).as_posix(),
            "inputs": redact_structure(input_records, rules),
            "outputs": redact_structure(output_records, rules),
            "missing_outputs": [
                redact_text(str(item), rules) for item in missing_outputs
            ],
        }
        if not capture_logs:
            step_record["logs_recorded"] = False
        write_json(step_dir / "meta.json", step_record)
        run["steps"].append(step_record)
        if status == "failed":
            run["failed_step"] = step_id
            run["status"] = "failed"
        write_json(run_path, run)

        if status == "failed":
            break

    run["ended_at"] = utc_now()
    if run["status"] != "failed":
        run["status"] = "passed"
    write_json(run_path, run)
    return run


def runs_root(project_root: Path | str) -> Path:
    return Path(project_root).resolve() / STATE_DIR / RUNS_DIR


def validate_run(data: Any, expected_run_id: str | None = None) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise RetraceError("run record must be a JSON object")

    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise RetraceError("run record has an invalid run_id")
    if expected_run_id is not None and run_id != expected_run_id:
        raise RetraceError(
            f"run id mismatch: requested {expected_run_id}, found {run_id}"
        )

    if not isinstance(data.get("project"), str) or not data["project"]:
        raise RetraceError("run record has an invalid project")
    if data.get("status") not in ("running", "passed", "failed"):
        raise RetraceError("run record has an invalid status")

    steps = data.get("steps")
    if not isinstance(steps, list):
        raise RetraceError("run record has an invalid steps list")
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise RetraceError(f"run record step {index} must be an object")
        if not isinstance(step.get("id"), str) or not step["id"]:
            raise RetraceError(f"run record step {index} has no id")
        if not isinstance(step.get("status"), str) or not step["status"]:
            raise RetraceError(f"run record step {index} has no status")

    return data


def load_run(project_root: Path | str, run_id: str) -> dict[str, Any]:
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise RetraceError(f"invalid run id: {run_id}")
    path = runs_root(project_root) / run_id / RUN_FILE
    if not path.is_file():
        raise RetraceError(f"run not found: {run_id}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RetraceError(f"cannot read run record: {path} ({exc})") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RetraceError(f"run file is invalid JSON: {path}") from exc
    return validate_run(data, expected_run_id=run_id)


def list_runs(project_root: Path | str) -> list[dict[str, Any]]:
    root = runs_root(project_root)
    if not root.is_dir():
        return []
    runs: list[dict[str, Any]] = []
    for run_path in sorted(root.glob(f"*/{RUN_FILE}")):
        try:
            text = run_path.read_text(encoding="utf-8")
            runs.append(validate_run(json.loads(text)))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RetraceError):
            continue
    runs.sort(
        key=lambda item: (item.get("started_at") or "", item.get("run_id") or ""),
        reverse=True,
    )
    return runs


def export_run(
    project_root: Path | str, run_id: str, output: Path | str | None = None
) -> Path:
    run = load_run(project_root, run_id)
    source = runs_root(project_root) / run["run_id"]
    if not source.is_dir():
        raise RetraceError(f"run directory not found: {source}")

    if output is None:
        target = Path.cwd() / f"retrace-{run['run_id']}.zip"
    else:
        target = Path(output).expanduser()
        if target.is_dir():
            target = target / f"retrace-{run['run_id']}.zip"

    target = target.resolve()
    try:
        target.relative_to(source.resolve())
    except ValueError:
        pass
    else:
        raise RetraceError("export path must be outside the run directory")

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.rglob("*")):
                if path.is_file():
                    arcname = (
                        Path(run["run_id"]) / path.relative_to(source)
                    ).as_posix()
                    archive.write(path, arcname)
    except OSError as exc:
        raise RetraceError(f"cannot export run to {target}: {exc}") from exc
    return target


MAX_IMPORT_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_IMPORT_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
MAX_IMPORT_ENTRIES = 2000


def _validate_import_log_paths(run: dict[str, Any], run_dir: Path) -> None:
    root = run_dir.resolve()
    for step in run.get("steps", []):
        if not isinstance(step, dict):
            continue
        for field in ("stdout_path", "stderr_path"):
            relative = step.get(field)
            if not isinstance(relative, str) or not relative:
                continue
            candidate = (root / relative).resolve()
            try:
                candidate.relative_to(root)
            except ValueError as exc:
                raise RetraceError(
                    f"imported run has a {field} outside the run directory: {relative}"
                ) from exc


def import_run(
    project_root: Path | str,
    archive: Path | str,
    *,
    replace: bool = False,
) -> dict[str, Any]:
    """Safely import a run zip produced by :func:`export_run`.

    The archive must contain a single top-level directory named after the
    run id with a valid ``run.json``. Extraction rejects absolute paths,
    traversal, symlinks, encrypted entries and oversized archives.
    """
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    source = Path(archive).expanduser()
    if not source.is_file():
        raise RetraceError(f"archive not found: {source}")
    try:
        archive_size = source.stat().st_size
    except OSError as exc:
        raise RetraceError(f"cannot stat archive: {exc}") from exc
    if archive_size > MAX_IMPORT_ARCHIVE_BYTES:
        raise RetraceError("archive is too large (limit 64 MiB)")

    try:
        archive_file = zipfile.ZipFile(source)
    except (OSError, zipfile.BadZipFile) as exc:
        raise RetraceError(f"not a valid zip archive: {exc}") from exc

    with archive_file:
        infos = archive_file.infolist()
        if not infos:
            raise RetraceError("archive is empty")
        if len(infos) > MAX_IMPORT_ENTRIES:
            raise RetraceError("archive contains too many files (limit 2000)")
        total_size = 0
        tops: set[str] = set()
        files: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
        seen_paths: set[str] = set()
        for info in infos:
            name = info.filename
            if not name or "\x00" in name or "\\" in name:
                raise RetraceError("archive contains an unsafe path")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise RetraceError("archive contains an absolute path")
            if info.flag_bits & 0x1:
                raise RetraceError("encrypted zip entries are not supported")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise RetraceError("archive contains a symbolic link")
            pure = PurePosixPath(name)
            if ".." in pure.parts:
                raise RetraceError("archive contains a path traversal entry")
            parts = [part for part in pure.parts if part not in ("", ".")]
            if not parts:
                continue
            tops.add(parts[0])
            if len(tops) > 1:
                raise RetraceError(
                    "archive must contain a single top-level run directory"
                )
            if info.is_dir():
                continue
            if len(parts) < 2:
                raise RetraceError("archive contains a file outside the run directory")
            relative_key = "/".join(parts[1:])
            if relative_key in seen_paths:
                raise RetraceError("archive contains duplicate file entries")
            seen_paths.add(relative_key)
            total_size += max(0, int(info.file_size))
            if total_size > MAX_IMPORT_UNCOMPRESSED_BYTES:
                raise RetraceError("archive expands beyond the 256 MiB limit")
            files.append((info, PurePosixPath(*parts[1:])))

        if len(tops) != 1:
            raise RetraceError("archive is missing a run directory")
        run_id = next(iter(tops))
        if not _RUN_ID_RE.match(run_id):
            raise RetraceError(f"archive has an invalid run id: {run_id}")
        if not any(rel.as_posix() == RUN_FILE for _, rel in files):
            raise RetraceError("archive is missing run.json")

        state_dir = root / STATE_DIR
        runs_dir = state_dir / RUNS_DIR
        try:
            runs_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RetraceError(f"cannot prepare runs directory: {exc}") from exc
        target = runs_dir / run_id
        if target.exists() and not replace:
            raise RetraceError(
                f"run already exists: {run_id} (use --replace to overwrite)"
            )

        try:
            temp_context = tempfile.TemporaryDirectory(
                prefix=".retrace-import-", dir=state_dir
            )
        except OSError as exc:
            raise RetraceError(f"cannot create import workspace: {exc}") from exc
        with temp_context as temp_root:
            run_dir = Path(temp_root) / "run"
            run_dir.mkdir()
            extracted = 0
            for info, relative in files:
                destination = (run_dir / relative).resolve()
                try:
                    destination.relative_to(run_dir.resolve())
                except ValueError as exc:
                    raise RetraceError(
                        "archive contains a path traversal entry"
                    ) from exc
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with (
                        archive_file.open(info) as source_handle,
                        destination.open("wb") as target_handle,
                    ):
                        while True:
                            chunk = source_handle.read(1024 * 1024)
                            if not chunk:
                                break
                            extracted += len(chunk)
                            if extracted > MAX_IMPORT_UNCOMPRESSED_BYTES:
                                raise RetraceError(
                                    "archive expands beyond the 256 MiB limit"
                                )
                            target_handle.write(chunk)
                except RetraceError:
                    raise
                except (OSError, zipfile.BadZipFile) as exc:
                    raise RetraceError(f"cannot extract archive: {exc}") from exc

            run_path = run_dir / RUN_FILE
            try:
                data = json.loads(run_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RetraceError(f"archive run.json is invalid: {exc}") from exc
            run = validate_run(data, expected_run_id=run_id)
            _validate_import_log_paths(run, run_dir)
            ensure_state_gitignore(root)

            backup: Path | None = None
            if target.exists():
                backup = runs_dir / f".{run_id}.backup-{secrets.token_hex(4)}"
                try:
                    os.replace(target, backup)
                except OSError as exc:
                    raise RetraceError(f"cannot replace existing run: {exc}") from exc
            try:
                os.replace(run_dir, target)
            except OSError as exc:
                if backup is not None and backup.exists():
                    try:
                        os.replace(backup, target)
                    except OSError:
                        pass
                raise RetraceError(f"cannot install imported run: {exc}") from exc
            if backup is not None:
                shutil.rmtree(backup, ignore_errors=True)
            return run


def run_summary(run: dict[str, Any]) -> dict[str, Any]:
    """Return the compact summary shape used by the UI and report embedding."""
    steps = run.get("steps", [])
    return {
        "run_id": run.get("run_id"),
        "project": run.get("project"),
        "status": run.get("status"),
        "started_at": run.get("started_at"),
        "ended_at": run.get("ended_at"),
        "failed_step": run.get("failed_step"),
        "labels": run.get("labels") or {},
        "step_count": len(steps),
        "duration_ms": sum(int(step.get("duration_ms", 0) or 0) for step in steps),
    }


def _log_digest(run_dir: Path, step: dict[str, Any], stream: str) -> dict[str, Any]:
    relative = step.get(f"{stream}_path")
    if not isinstance(relative, str) or not relative:
        return {"exists": False, "size": 0, "sha256": None}
    root = run_dir.resolve()
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return {
            "exists": False,
            "size": 0,
            "sha256": None,
            "error": "path escapes run directory",
        }
    if not path.is_file():
        return {"exists": False, "size": 0, "sha256": None}
    try:
        return {
            "exists": True,
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
        }
    except (OSError, RetraceError):
        return {"exists": False, "size": 0, "sha256": None}


def _artifact_map(records: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(records, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in records:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            result[item["path"]] = item
    return result


def _artifact_changes(field: str, left: Any, right: Any) -> list[dict[str, Any]]:
    left_map = _artifact_map(left)
    right_map = _artifact_map(right)
    changes: list[dict[str, Any]] = []
    for path in sorted(set(left_map) | set(right_map)):
        left_item = left_map.get(path)
        right_item = right_map.get(path)
        if left_item is None:
            changes.append(
                {
                    "field": field,
                    "path": path,
                    "kind": "added",
                    "left": None,
                    "right": right_item,
                }
            )
        elif right_item is None:
            changes.append(
                {
                    "field": field,
                    "path": path,
                    "kind": "removed",
                    "left": left_item,
                    "right": None,
                }
            )
        elif (left_item.get("sha256"), left_item.get("size")) != (
            right_item.get("sha256"),
            right_item.get("size"),
        ):
            changes.append(
                {
                    "field": field,
                    "path": path,
                    "kind": "changed",
                    "left": left_item,
                    "right": right_item,
                }
            )
    return changes


def _environment_changes(
    left: dict[str, Any], right: dict[str, Any]
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for field in ("platform", "system", "python_version", "shell"):
        if left.get(field) != right.get(field):
            changes.append(
                {"field": field, "left": left.get(field), "right": right.get(field)}
            )
    left_vars = left.get("env_allowlist") or {}
    right_vars = right.get("env_allowlist") or {}
    if not isinstance(left_vars, dict):
        left_vars = {}
    if not isinstance(right_vars, dict):
        right_vars = {}
    for name in sorted(set(left_vars) | set(right_vars)):
        if left_vars.get(name) != right_vars.get(name):
            changes.append(
                {
                    "field": f"env:{name}",
                    "left": left_vars.get(name),
                    "right": right_vars.get(name),
                }
            )
    return changes


def diff_runs(
    project_root: Path | str, left_run_id: str, right_run_id: str
) -> dict[str, Any]:
    """Compare two persisted runs semantically.

    Timing-only differences are reported separately and do not make runs
    non-identical; commands, status, exit codes, logs, artifacts and the
    recorded environment do.
    """
    root = Path(project_root).expanduser().resolve()
    left = load_run(root, left_run_id)
    right = load_run(root, right_run_id)
    left_dir = run_directory(root, left)
    right_dir = run_directory(root, right)

    def summary(run: dict[str, Any]) -> dict[str, Any]:
        return {
            "run_id": run.get("run_id"),
            "project": run.get("project"),
            "status": run.get("status"),
            "retrace_version": run.get("retrace_version"),
            "started_at": run.get("started_at"),
            "labels": run.get("labels") or {},
            "step_count": len(run.get("steps", [])),
        }

    run_changes: list[dict[str, Any]] = []
    for field in ("project", "status", "retrace_version"):
        if left.get(field) != right.get(field):
            run_changes.append(
                {"field": field, "left": left.get(field), "right": right.get(field)}
            )
    environment_changes = _environment_changes(
        left.get("environment") or {}, right.get("environment") or {}
    )
    left_labels = left.get("labels") if isinstance(left.get("labels"), dict) else {}
    right_labels = right.get("labels") if isinstance(right.get("labels"), dict) else {}
    label_changes: list[dict[str, Any]] = []
    for key in sorted(set(left_labels) | set(right_labels)):
        if left_labels.get(key) != right_labels.get(key):
            label_changes.append(
                {
                    "key": key,
                    "left": left_labels.get(key),
                    "right": right_labels.get(key),
                }
            )

    left_list = [
        step
        for step in left.get("steps", [])
        if isinstance(step, dict) and isinstance(step.get("id"), str)
    ]
    right_list = [
        step
        for step in right.get("steps", [])
        if isinstance(step, dict) and isinstance(step.get("id"), str)
    ]
    left_steps = {step["id"]: step for step in left_list}
    right_steps = {step["id"]: step for step in right_list}
    left_ids = [step["id"] for step in left_list]
    right_ids = [step["id"] for step in right_list]

    added = [step_id for step_id in right_ids if step_id not in left_steps]
    removed = [step_id for step_id in left_ids if step_id not in right_steps]
    changed: list[dict[str, Any]] = []
    unchanged: list[str] = []
    timing: list[dict[str, Any]] = []

    for step_id in left_ids:
        if step_id not in right_steps:
            continue
        left_step = left_steps[step_id]
        right_step = right_steps[step_id]
        changes: list[dict[str, Any]] = []
        for field in ("status", "command", "cwd", "exit_code", "error"):
            if left_step.get(field) != right_step.get(field):
                changes.append(
                    {
                        "field": field,
                        "left": left_step.get(field),
                        "right": right_step.get(field),
                    }
                )
        for stream in ("stdout", "stderr"):
            left_log = _log_digest(left_dir, left_step, stream)
            right_log = _log_digest(right_dir, right_step, stream)
            if left_log != right_log:
                changes.append({"field": stream, "left": left_log, "right": right_log})
        changes.extend(
            _artifact_changes(
                "input", left_step.get("inputs"), right_step.get("inputs")
            )
        )
        changes.extend(
            _artifact_changes(
                "output", left_step.get("outputs"), right_step.get("outputs")
            )
        )
        left_missing = sorted(
            str(item) for item in (left_step.get("missing_outputs") or [])
        )
        right_missing = sorted(
            str(item) for item in (right_step.get("missing_outputs") or [])
        )
        if left_missing != right_missing:
            changes.append(
                {
                    "field": "missing_outputs",
                    "left": left_missing,
                    "right": right_missing,
                }
            )

        left_ms = int(left_step.get("duration_ms", 0) or 0)
        right_ms = int(right_step.get("duration_ms", 0) or 0)
        if left_ms != right_ms:
            timing.append(
                {
                    "id": step_id,
                    "left_ms": left_ms,
                    "right_ms": right_ms,
                    "delta_ms": right_ms - left_ms,
                }
            )
        if changes:
            changed.append(
                {
                    "id": step_id,
                    "left_index": left_step.get("index"),
                    "right_index": right_step.get("index"),
                    "changes": changes,
                }
            )
        else:
            unchanged.append(step_id)

    identical = not (run_changes or environment_changes or added or removed or changed)
    return {
        "left": summary(left),
        "right": summary(right),
        "identical": identical,
        "run_changes": run_changes,
        "label_changes": label_changes,
        "environment_changes": environment_changes,
        "steps": {
            "added": added,
            "removed": removed,
            "changed": changed,
            "unchanged": unchanged,
            "timing": timing,
        },
    }


def rerun_from(
    project_root: Path | str,
    run_id: str,
    from_step: str | int,
    *,
    reason: str | None = None,
    labels: dict[str, str] | None = None,
    redact_patterns: list[str] | None = None,
    record_logs: bool | None = None,
) -> dict[str, Any]:
    """Re-execute a run's manifest from a recorded step, using its saved manifest."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    steps = [
        step
        for step in run.get("steps", [])
        if isinstance(step, dict) and isinstance(step.get("id"), str)
    ]
    if not steps:
        raise RetraceError(f"run has no recorded steps: {run_id}")

    target_index: int | None = None
    if isinstance(from_step, int) and not isinstance(from_step, bool):
        candidate = from_step - 1
        if 0 <= candidate < len(steps):
            target_index = candidate
    elif isinstance(from_step, str):
        text = from_step.strip()
        matching = [i for i, step in enumerate(steps) if step.get("id") == text]
        if matching:
            target_index = matching[0]
        elif text.isdigit():
            candidate = int(text) - 1
            if 0 <= candidate < len(steps):
                target_index = candidate
    if target_index is None:
        available = ", ".join(str(step.get("id")) for step in steps)
        raise RetraceError(
            f"step not found in run {run_id}: {from_step!r} (available: {available})"
        )

    step = steps[target_index]
    manifest_index = step.get("index")
    if not isinstance(manifest_index, int) or isinstance(manifest_index, bool):
        manifest_index = target_index
    manifest_path = run_directory(root, run) / "manifest.json"
    if not manifest_path.is_file():
        raise RetraceError(f"manifest copy not found for run {run_id}: {manifest_path}")
    parent_labels = run.get("labels") if isinstance(run.get("labels"), dict) else {}
    return run_manifest(
        manifest_path,
        project_root=root,
        start_at=manifest_index,
        parent_run_id=run_id,
        rerun_from=str(step.get("id")),
        branch_reason=reason,
        labels={**parent_labels, **(labels or {})},
        redact_patterns=redact_patterns,
        record_logs=record_logs,
    )


def branch_from(
    project_root: Path | str,
    run_id: str,
    *,
    reason: str | None = None,
    labels: dict[str, str] | None = None,
    redact_patterns: list[str] | None = None,
    record_logs: bool | None = None,
) -> dict[str, Any]:
    """Start a fresh attempt using a recorded run's saved manifest and labels."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    parent = load_run(root, run_id)
    manifest_path = run_directory(root, parent) / "manifest.json"
    if not manifest_path.is_file():
        raise RetraceError(f"manifest copy not found for run {run_id}: {manifest_path}")
    parent_labels = (
        parent.get("labels") if isinstance(parent.get("labels"), dict) else {}
    )
    return run_manifest(
        manifest_path,
        project_root=root,
        start_at=0,
        parent_run_id=run_id,
        branch_reason=reason,
        labels={**parent_labels, **(labels or {})},
        redact_patterns=redact_patterns,
        record_logs=record_logs,
    )


def init_project(directory: Path | str = ".") -> Path:
    root = Path(directory).expanduser().resolve()
    try:
        root.mkdir(parents=True, exist_ok=True)
        manifest_path = root / MANIFEST_FILE
        if manifest_path.exists():
            raise RetraceError(f"manifest already exists: {manifest_path}")

        template = {
            "name": root.name or "my-task",
            "env_allowlist": ["LANG"],
            "steps": [
                {
                    "id": "say-hello",
                    "run": "echo hello from retrace > output.txt",
                    "outputs": ["output.txt"],
                }
            ],
        }
        manifest_path.write_text(
            json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise RetraceError(f"cannot initialize project at {root}: {exc}") from exc
    ensure_state_gitignore(root)
    return manifest_path


def prune_runs(
    project_root: Path | str, *, keep: int = 20, dry_run: bool = False
) -> dict[str, Any]:
    """Delete all but the newest ``keep`` recorded runs for a project."""
    if not isinstance(keep, int) or isinstance(keep, bool) or keep < 0:
        raise RetraceError("keep must be a non-negative integer")
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    runs_root_path = runs_root(root)
    if not runs_root_path.is_dir():
        return {"dry_run": dry_run, "kept": [], "removed": []}
    runs = list_runs(root)
    kept = [str(run["run_id"]) for run in runs[:keep]]
    to_remove = [str(run["run_id"]) for run in runs[keep:]]
    root_resolved = runs_root_path.resolve()
    removed: list[str] = []
    for run_id in to_remove:
        target = (root_resolved / run_id).resolve()
        if target.parent != root_resolved:
            continue
        try:
            if not dry_run:
                shutil.rmtree(target)
        except OSError as exc:
            raise RetraceError(f"cannot remove run {run_id}: {exc}") from exc
        removed.append(run_id)
    return {"dry_run": dry_run, "kept": kept, "removed": removed}


def run_directory(project_root: Path | str, run: dict[str, Any]) -> Path:
    return runs_root(project_root) / run["run_id"]


__all__ = [
    "RETRACE_VERSION",
    "RetraceError",
    "branch_from",
    "diff_runs",
    "ensure_state_gitignore",
    "environment_summary",
    "export_run",
    "init_project",
    "list_runs",
    "load_manifest",
    "load_run",
    "normalize_labels",
    "prune_runs",
    "rerun_from",
    "run_directory",
    "run_manifest",
    "run_summary",
    "runs_root",
    "validate_run",
]
