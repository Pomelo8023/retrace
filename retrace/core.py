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
RETRACE_VERSION = "0.12.0"
STATE_DIR = ".retrace"
RUNS_DIR = "runs"
RUN_FILE = "run.json"
MANIFEST_FILE = "retrace.json"
SEAL_FILE = ".seal.json"
MAX_RUN_STEPS = 10_000
MAX_ARTIFACT_RECORDS = 10_000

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


def build_cli_command_prefix() -> list[str]:
    """Return an argv prefix that can launch this Retrace CLI again.

    Frozen executables (PyInstaller builds) cannot be relaunched with
    ``-m retrace``; prefer the sibling console build when present so scheduled
    tasks and MCP configs never point at the windowed desktop exe.
    """
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if os.name == "nt":
            sibling = exe.with_name("retrace-cli.exe")
            if sibling.is_file():
                return [str(sibling)]
        return [str(exe)]
    return [sys.executable, "-m", "retrace"]


def write_json(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        if tmp.is_symlink():
            raise RetraceError(f"refusing to write through a symbolic link: {tmp}")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _secure_mode(tmp, 0o600)
        tmp.replace(path)
        _secure_mode(path, 0o600)
    except OSError as exc:
        raise RetraceError(f"cannot write {path}: {exc}") from exc


def _secure_mode(path: Path, mode: int) -> None:
    """Best-effort POSIX permission hardening for state files and directories."""
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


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

    if "notify" in data:
        from .notify import normalize_notify_targets

        normalize_notify_targets(data.get("notify"), field="manifest.notify")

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
    except ValueError as exc:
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
        # ``cmd.exe`` does not forward termination to its children. Killing
        # only the shell leaves timed-out commands running in the background,
        # so ask Windows to terminate the whole process tree first.
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
                **_hidden_windows_flags(),
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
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
    except OSError as exc:
        return None, f"failed to start command: {exc}"
    try:
        stderr_handle = stderr_path.open("wb")
    except OSError as exc:
        try:
            stdout_handle.close()
        except OSError:
            pass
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
        # Always release our file handles. If a pump thread is still blocked
        # on a broken pipe, closing the handle makes that thread fail fast
        # instead of leaking descriptors (which matters on Windows).
        for handle in (stdout_handle, stderr_handle):
            try:
                handle.close()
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
    if state_dir.is_symlink() or (state_dir.exists() and not state_dir.is_dir()):
        return
    ignore = state_dir / ".gitignore"
    if ignore.is_symlink():
        return
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        _secure_mode(state_dir, 0o700)
        if not ignore.exists():
            ignore.write_text(
                "# Retrace run logs can contain sensitive output; keep them local.\n*\n!.gitignore\n",
                encoding="utf-8",
            )
            _secure_mode(ignore, 0o600)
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
    notify: list[str] | None = None,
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
    from .notify import dispatch_notifications, normalize_notify_targets

    notify_targets = list(
        dict.fromkeys(
            [
                *normalize_notify_targets(
                    manifest.get("notify"), field="manifest.notify"
                ),
                *normalize_notify_targets(notify, field="--notify"),
            ]
        )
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

    run_root_path = runs_root(project_root)
    ensure_state_gitignore(project_root)
    try:
        run_root_path.mkdir(parents=True, exist_ok=True)
        _secure_mode(run_root_path, 0o700)

        run_id = new_run_id()
        while (run_root_path / run_id).exists():
            run_id = new_run_id()
        run_dir = run_root_path / run_id
        steps_dir = run_dir / "steps"
        steps_dir.mkdir(parents=True)
        _secure_mode(run_dir, 0o700)
        _secure_mode(steps_dir, 0o700)

        shutil.copyfile(manifest_path.resolve(), run_dir / "manifest.json")
        redact_manifest_file(
            run_dir / "manifest.json", rules, redact_patterns=patterns or None
        )
        _secure_mode(run_dir / "manifest.json", 0o600)
        manifest_sha256 = sha256_file(run_dir / "manifest.json")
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
        "manifest_sha256": manifest_sha256,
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

    try:
        for index, step in enumerate(manifest["steps"]):
            if index < start_at:
                continue
            step_id = step["id"]
            step_dir = steps_dir / f"{index:02d}-{step_id}"
            stdout_path = step_dir / "stdout.log"
            stderr_path = step_dir / "stderr.log"
            try:
                step_dir.mkdir(parents=True, exist_ok=True)
                _secure_mode(step_dir, 0o700)
                stdout_path.touch()
                stderr_path.touch()
                _secure_mode(stdout_path, 0o600)
                _secure_mode(stderr_path, 0o600)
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

                    output_records, missing_outputs = collect_outputs(
                        project_root, step
                    )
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
                    _secure_mode(stdout_path, 0o600)
                    _secure_mode(stderr_path, 0o600)
                except RetraceError as exc:
                    error = f"{error}; {exc}" if error else str(exc)
                    status = "failed"
            log_meta: dict[str, Any] = {}
            for stream, log_path in (
                ("stdout", stdout_path),
                ("stderr", stderr_path),
            ):
                try:
                    log_meta[f"{stream}_size"] = log_path.stat().st_size
                    log_meta[f"{stream}_sha256"] = sha256_file(log_path)
                except (OSError, RetraceError) as exc:
                    detail = f"cannot hash {stream} log: {exc}"
                    error = f"{error}; {detail}" if error else detail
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
                **log_meta,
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
    except BaseException as exc:
        run["status"] = "failed"
        run["ended_at"] = utc_now()
        run["error"] = f"run aborted: {exc}"
        try:
            write_json(run_path, run)
        except RetraceError:
            pass
        if isinstance(exc, RetraceError):
            raise
        if isinstance(exc, Exception):
            raise RetraceError(f"run failed: {exc}") from exc
        raise
    try:
        write_run_seal(run_dir)
    except RetraceError:
        pass
    if notify_targets:
        event: str | None = None
        if run.get("status") == "failed":
            event = "failed"
        elif run.get("status") == "passed":
            key = (str(run.get("project") or ""), str(run.get("manifest_path") or ""))
            for previous in list_runs(project_root):
                if previous.get("run_id") == run_id:
                    continue
                prev_key = (
                    str(previous.get("project") or ""),
                    str(previous.get("manifest_path") or ""),
                )
                if prev_key != key:
                    continue
                if str(previous.get("started_at") or "") > str(
                    run.get("started_at") or ""
                ):
                    continue
                if previous.get("status") == "failed":
                    event = "recovered"
                break
        if event is not None:
            summary_payload = run_summary(run)
            failed_step_id = run.get("failed_step")
            if isinstance(failed_step_id, str):
                for step in run.get("steps", []):
                    if isinstance(step, dict) and step.get("id") == failed_step_id:
                        if step.get("error"):
                            summary_payload["error"] = step["error"]
                        break
            dispatch_notifications(notify_targets, event, summary_payload)
    return run


def runs_root(project_root: Path | str) -> Path:
    root = Path(project_root).resolve()
    state_dir = root / STATE_DIR
    run_root_path = state_dir / RUNS_DIR
    if state_dir.is_symlink():
        raise RetraceError(
            f"project state directory must not be a symbolic link: {state_dir}"
        )
    if run_root_path.is_symlink():
        raise RetraceError(
            f"project runs directory must not be a symbolic link: {run_root_path}"
        )
    return run_root_path


def _safe_run_relative(run_dir: Path, relative: Any) -> Path | None:
    if not isinstance(relative, str) or not relative:
        return None
    root = run_dir.resolve()
    try:
        candidate = (root / relative).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError):
        return None
    if candidate.is_symlink() or not candidate.is_file():
        return None
    return candidate


def write_run_seal(run_dir: Path) -> Path:
    """Write a content seal for every file in a run directory.

    The seal is an internal consistency record, not a cryptographic
    signature: someone who can rewrite both files and the seal can forge it.
    It still catches accidental edits, partial copies and mixed archives.
    """
    root = Path(run_dir).resolve()
    seal_path = root / SEAL_FILE
    seal_tmp = seal_path.with_suffix(seal_path.suffix + ".tmp")
    try:
        seal_tmp.unlink(missing_ok=True)
    except OSError:
        pass
    files: dict[str, dict[str, Any]] = {}
    for path in sorted(root.rglob("*")):
        if path == seal_path:
            continue
        if path.is_symlink():
            raise RetraceError(
                f"run contains a symbolic link; refusing to seal: {path.name}"
            )
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise RetraceError(f"cannot stat {relative}: {exc}") from exc
        files[relative] = {"size": size, "sha256": sha256_file(path)}
    payload = {
        "schema_version": 1,
        "algorithm": "sha256",
        "generated_at": utc_now(),
        "files": files,
    }
    write_json(seal_path, payload)
    return seal_path


def refresh_run_integrity(run_dir: Path, run: dict[str, Any]) -> None:
    """Recompute recorded log/manifest hashes after an intentional edit."""
    root = Path(run_dir).resolve()
    manifest = root / "manifest.json"
    if manifest.is_file() and not manifest.is_symlink():
        run["manifest_sha256"] = sha256_file(manifest)
    steps = run.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            for stream in ("stdout", "stderr"):
                path = _safe_run_relative(root, step.get(f"{stream}_path"))
                if path is None:
                    continue
                try:
                    step[f"{stream}_size"] = path.stat().st_size
                    step[f"{stream}_sha256"] = sha256_file(path)
                except (OSError, RetraceError):
                    continue
    write_json(root / RUN_FILE, run)
    write_run_seal(root)


def _validate_optional_text(
    container: dict[str, Any], field: str, *, max_length: int = 100_000
) -> None:
    value = container.get(field)
    if value is not None and (not isinstance(value, str) or len(value) > max_length):
        raise RetraceError(f"invalid {field} in run record")


def _validate_artifact_records(
    step: dict[str, Any], field: str, step_index: int
) -> None:
    records = step.get(field, [])
    if not isinstance(records, list) or len(records) > MAX_ARTIFACT_RECORDS:
        raise RetraceError(f"run record step {step_index} has an invalid {field} list")
    for item in records:
        if not isinstance(item, dict):
            raise RetraceError(
                f"run record step {step_index} has an invalid {field} entry"
            )
        path = item.get("path")
        if not isinstance(path, str) or not path or len(path) > 4096:
            raise RetraceError(
                f"run record step {step_index} has an invalid {field} path"
            )
        size = item.get("size")
        if size is not None and (
            not isinstance(size, int) or isinstance(size, bool) or size < 0
        ):
            raise RetraceError(
                f"run record step {step_index} has an invalid {field} size"
            )
        digest = item.get("sha256")
        if digest is not None and not isinstance(digest, str):
            raise RetraceError(
                f"run record step {step_index} has an invalid {field} digest"
            )


def validate_run(data: Any, expected_run_id: str | None = None) -> dict[str, Any]:
    """Validate the persisted run schema.

    Imported run bundles are untrusted input. Every field consumed by the
    viewer, CLI, search, reports or verification must be type-checked here so
    a malformed archive is rejected at import time instead of breaking the
    desktop home or run list on every request.
    """
    if not isinstance(data, dict):
        raise RetraceError("run record must be a JSON object")

    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise RetraceError("run record has an invalid run_id")
    if expected_run_id is not None and run_id != expected_run_id:
        raise RetraceError(
            f"run id mismatch: requested {expected_run_id}, found {run_id}"
        )

    project = data.get("project")
    if not isinstance(project, str) or not project or len(project) > 4096:
        raise RetraceError("run record has an invalid project")
    if data.get("status") not in ("running", "passed", "failed"):
        raise RetraceError("run record has an invalid status")

    for field in (
        "manifest_path",
        "retrace_version",
        "started_at",
        "ended_at",
        "failed_step",
        "parent_run_id",
        "rerun_of",
        "rerun_from",
        "branch_reason",
    ):
        _validate_optional_text(
            data,
            field,
            max_length=100_000 if field == "branch_reason" else 4096,
        )

    if "schema_version" in data and (
        not isinstance(data["schema_version"], int)
        or isinstance(data["schema_version"], bool)
        or data["schema_version"] < 1
    ):
        raise RetraceError("run record has an invalid schema_version")
    if "logs_recorded" in data and not isinstance(data["logs_recorded"], bool):
        raise RetraceError("run record has an invalid logs_recorded flag")
    if "rerun_from_index" in data and (
        not isinstance(data["rerun_from_index"], int)
        or isinstance(data["rerun_from_index"], bool)
        or data["rerun_from_index"] < 0
    ):
        raise RetraceError("run record has an invalid rerun_from_index")
    if "manifest_sha256" in data and (
        not isinstance(data["manifest_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", data["manifest_sha256"])
    ):
        raise RetraceError("run record has an invalid manifest_sha256")
    if "environment" in data and not isinstance(data["environment"], dict):
        raise RetraceError("run record has an invalid environment")
    if "labels" in data:
        labels = data.get("labels")
        if not isinstance(labels, dict) or len(labels) > 256:
            raise RetraceError("run record has invalid labels")
        for key, value in labels.items():
            if (
                not isinstance(key, str)
                or not key
                or len(key) > 200
                or isinstance(value, (dict, list))
                or value is None
            ):
                raise RetraceError("run record has invalid labels")

    steps = data.get("steps")
    if not isinstance(steps, list) or len(steps) > MAX_RUN_STEPS:
        raise RetraceError("run record has an invalid steps list")
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise RetraceError(f"run record step {index} must be an object")
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id or len(step_id) > 200:
            raise RetraceError(f"run record step {index} has no id")
        status = step.get("status")
        if not isinstance(status, str) or not status or len(status) > 64:
            raise RetraceError(f"run record step {index} has no status")
        if "index" in step and (
            not isinstance(step["index"], int)
            or isinstance(step["index"], bool)
            or step["index"] < 0
        ):
            raise RetraceError(f"run record step {index} has an invalid index")
        if "duration_ms" in step:
            duration = step["duration_ms"]
            if (
                not isinstance(duration, (int, float))
                or isinstance(duration, bool)
                or not math.isfinite(duration)
                or duration < 0
            ):
                raise RetraceError(
                    f"run record step {index} has an invalid duration_ms"
                )
        exit_code = step.get("exit_code")
        if exit_code is not None and (
            not isinstance(exit_code, int) or isinstance(exit_code, bool)
        ):
            raise RetraceError(f"run record step {index} has an invalid exit_code")
        for field in ("command", "cwd", "error", "started_at", "ended_at"):
            _validate_optional_text(step, field)
        for field in ("stdout_path", "stderr_path"):
            _validate_optional_text(step, field, max_length=4096)
        if "logs_recorded" in step and not isinstance(step["logs_recorded"], bool):
            raise RetraceError(
                f"run record step {index} has an invalid logs_recorded flag"
            )
        for stream in ("stdout", "stderr"):
            digest_field = f"{stream}_sha256"
            if digest_field in step and (
                not isinstance(step[digest_field], str)
                or not re.fullmatch(r"[0-9a-f]{64}", step[digest_field])
            ):
                raise RetraceError(
                    f"run record step {index} has an invalid {digest_field}"
                )
            size_field = f"{stream}_size"
            if size_field in step and (
                not isinstance(step[size_field], int)
                or isinstance(step[size_field], bool)
                or step[size_field] < 0
            ):
                raise RetraceError(
                    f"run record step {index} has an invalid {size_field}"
                )
        _validate_artifact_records(step, "inputs", index)
        _validate_artifact_records(step, "outputs", index)
        missing = step.get("missing_outputs", [])
        if not isinstance(missing, list) or not all(
            isinstance(item, str) for item in missing
        ):
            raise RetraceError(f"run record step {index} has invalid missing_outputs")

    return data


def load_run(project_root: Path | str, run_id: str) -> dict[str, Any]:
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise RetraceError(f"invalid run id: {run_id}")
    root = runs_root(project_root)
    run_dir = root / run_id
    if run_dir.is_symlink():
        raise RetraceError(f"run not found: {run_id} (symbolic-link run directory)")
    path = run_dir / RUN_FILE
    if path.is_symlink() or not path.is_file():
        raise RetraceError(f"run not found: {run_id}")
    try:
        run_dir.resolve().relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        raise RetraceError(f"run not found: {run_id}") from exc
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RetraceError(f"cannot read run record: {path} ({exc})") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RetraceError(f"run file is invalid JSON: {path}") from exc
    return validate_run(data, expected_run_id=run_id)


def list_runs(project_root: Path | str) -> list[dict[str, Any]]:
    root = runs_root(project_root)
    if not root.is_dir():
        return []
    resolved_root = root.resolve()
    runs: list[dict[str, Any]] = []
    for run_path in sorted(root.glob(f"*/{RUN_FILE}")):
        if run_path.is_symlink() or run_path.parent.is_symlink():
            continue
        try:
            run_path.resolve().relative_to(resolved_root)
            text = run_path.read_text(encoding="utf-8")
            runs.append(validate_run(json.loads(text)))
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            RetraceError,
            ValueError,
        ):
            continue
    runs.sort(
        key=lambda item: (
            item["started_at"] if isinstance(item.get("started_at"), str) else "",
            str(item.get("run_id") or ""),
        ),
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
        if source.is_symlink():
            raise RetraceError("refusing to export a symbolic-link run directory")
        files: list[Path] = []
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise RetraceError(
                    f"run contains a symbolic link; refusing to export: {path.name}"
                )
            if path.is_file():
                files.append(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                arcname = (Path(run["run_id"]) / path.relative_to(source)).as_posix()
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
            try:
                candidate = (root / relative).resolve()
                candidate.relative_to(root)
            except (OSError, ValueError) as exc:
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
        runs_dir = runs_root(root)
        try:
            runs_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RetraceError(f"cannot prepare runs directory: {exc}") from exc
        target = runs_dir / run_id
        if target.is_symlink():
            raise RetraceError("refusing to import onto a symbolic-link run directory")
        if target.exists() and not target.is_dir():
            raise RetraceError(f"run path exists but is not a directory: {run_id}")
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
            except (OSError, UnicodeDecodeError, ValueError) as exc:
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
    """Return the compact summary shape used by the UI and report embedding.

    This helper is also used while rendering already-persisted or imported
    data, so it tolerates malformed optional fields instead of raising.
    """
    steps = run.get("steps", [])
    if not isinstance(steps, list):
        steps = []
    duration_ms = 0
    for step in steps:
        if not isinstance(step, dict):
            continue
        value = step.get("duration_ms", 0)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value > 0
        ):
            duration_ms += int(value)
    labels = run.get("labels")
    failed_step = run.get("failed_step")
    started_at = run.get("started_at")
    ended_at = run.get("ended_at")
    return {
        "run_id": run.get("run_id"),
        "project": run.get("project"),
        "status": run.get("status"),
        "started_at": started_at if isinstance(started_at, str) else None,
        "ended_at": ended_at if isinstance(ended_at, str) else None,
        "failed_step": failed_step if isinstance(failed_step, str) else None,
        "labels": labels if isinstance(labels, dict) else {},
        "step_count": len(steps),
        "duration_ms": duration_ms,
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

    Timing-only differences and label-only annotations are reported separately
    and do not make runs non-identical; commands, status, exit codes, logs,
    artifacts and the recorded environment do. ``labels_differ`` tells callers
    when annotations changed even though ``identical`` remains true.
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
        "labels_differ": bool(label_changes),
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


def _saved_manifest_path(project_root: Path | str, run: dict[str, Any]) -> Path:
    """Return a run's saved manifest copy, refusing symlinks or escapes."""
    run_dir = run_directory(project_root, run).resolve()
    manifest_path = run_dir / "manifest.json"
    if manifest_path.is_symlink():
        raise RetraceError(
            f"refusing to follow symlinked manifest copy for run {run.get('run_id')}"
        )
    if not manifest_path.is_file():
        raise RetraceError(
            f"manifest copy not found for run {run.get('run_id')}: {manifest_path}"
        )
    try:
        manifest_path.resolve().relative_to(run_dir)
    except (OSError, ValueError) as exc:
        raise RetraceError(
            f"manifest copy escapes run directory for run {run.get('run_id')}"
        ) from exc
    return manifest_path


def rerun_from(
    project_root: Path | str,
    run_id: str,
    from_step: str | int,
    *,
    reason: str | None = None,
    labels: dict[str, str] | None = None,
    redact_patterns: list[str] | None = None,
    record_logs: bool | None = None,
    notify: list[str] | None = None,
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
            try:
                candidate = int(text) - 1
            except ValueError:
                candidate = -1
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
    manifest_path = _saved_manifest_path(root, run)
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
        notify=notify,
    )


def branch_from(
    project_root: Path | str,
    run_id: str,
    *,
    reason: str | None = None,
    labels: dict[str, str] | None = None,
    redact_patterns: list[str] | None = None,
    record_logs: bool | None = None,
    notify: list[str] | None = None,
) -> dict[str, Any]:
    """Start a fresh attempt using a recorded run's saved manifest and labels."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    parent = load_run(root, run_id)
    manifest_path = _saved_manifest_path(root, parent)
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
        notify=notify,
    )


def init_project(directory: Path | str = ".") -> Path:
    root = Path(directory).expanduser().resolve()
    try:
        root.mkdir(parents=True, exist_ok=True)
        manifest_path = root / MANIFEST_FILE
        if manifest_path.is_symlink():
            raise RetraceError(
                f"refusing to write manifest through a symbolic link: {manifest_path}"
            )
        state_dir = root / STATE_DIR
        if state_dir.is_symlink() or (state_dir.exists() and not state_dir.is_dir()):
            raise RetraceError(
                f"project state directory is not a normal directory: {state_dir}"
            )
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


def _tree_bytes(root: Path) -> int:
    total = 0
    if root.is_symlink():
        return 0
    try:
        for path in root.rglob("*"):
            if path.is_symlink():
                continue
            try:
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def prune_runs(
    project_root: Path | str,
    *,
    keep: int = 20,
    max_size_bytes: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Delete old recorded runs by count and/or total state size.

    The newest run is always preserved when ``max_size_bytes`` is used, even
    if that single run exceeds the limit.
    """
    if not isinstance(keep, int) or isinstance(keep, bool) or keep < 0:
        raise RetraceError("keep must be a non-negative integer")
    if max_size_bytes is not None and (
        not isinstance(max_size_bytes, int)
        or isinstance(max_size_bytes, bool)
        or max_size_bytes <= 0
    ):
        raise RetraceError("max_size_bytes must be a positive integer")
    if max_size_bytes is not None and keep < 1:
        raise RetraceError("keep must be at least 1 when max_size_bytes is used")
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    runs_root_path = runs_root(root)
    if not runs_root_path.is_dir():
        return {
            "dry_run": dry_run,
            "kept": [],
            "removed": [],
            "cleaned_invalid": [],
            "cleaned_backups": [],
            "max_size_bytes": max_size_bytes,
            "bytes_before": 0,
            "bytes_after": 0,
            "freed_bytes": 0,
        }
    runs = list_runs(root)
    kept_runs = [str(run["run_id"]) for run in runs[:keep]]
    to_remove = {str(run["run_id"]) for run in runs[keep:]}
    root_resolved = runs_root_path.resolve()
    bytes_before = _tree_bytes(runs_root_path)

    if max_size_bytes is not None and kept_runs:
        sizes: dict[str, int] = {}
        for run_id in kept_runs:
            candidate = root_resolved / run_id
            sizes[run_id] = (
                _tree_bytes(candidate)
                if candidate.is_dir() and not candidate.is_symlink()
                else 0
            )
        kept_bytes = sum(sizes.values())
        while len(kept_runs) > 1 and kept_bytes > max_size_bytes:
            oldest = kept_runs.pop()
            kept_bytes -= sizes.get(oldest, 0)
            to_remove.add(oldest)
    kept = set(kept_runs)

    removable: list[tuple[str, str]] = []
    try:
        entries = sorted(runs_root_path.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise RetraceError(f"cannot list runs directory: {exc}") from exc
    for path in entries:
        if path.is_symlink() or not path.is_dir():
            continue
        name = path.name
        if name in kept:
            continue
        if name in to_remove:
            category = "run"
        elif _RUN_ID_RE.match(name):
            # A run-shaped directory that failed to parse (corrupt run.json,
            # missing manifest, schema error) should not leak forever.
            category = "invalid"
        elif name.startswith(".") and ".backup-" in name:
            category = "backup"
        else:
            continue
        try:
            target = path.resolve()
            if target.parent != root_resolved:
                continue
        except OSError:
            continue
        removable.append((category, name))

    removed: list[str] = []
    cleaned_invalid: list[str] = []
    cleaned_backups: list[str] = []
    freed_bytes = 0
    for category, name in removable:
        target = root_resolved / name
        target_bytes = _tree_bytes(target)
        try:
            if not dry_run:
                shutil.rmtree(target)
        except OSError as exc:
            raise RetraceError(f"cannot remove run {name}: {exc}") from exc
        freed_bytes += target_bytes
        removed.append(name)
        if category == "invalid":
            cleaned_invalid.append(name)
        elif category == "backup":
            cleaned_backups.append(name)
    return {
        "dry_run": dry_run,
        "kept": kept_runs,
        "removed": removed,
        "cleaned_invalid": cleaned_invalid,
        "cleaned_backups": cleaned_backups,
        "max_size_bytes": max_size_bytes,
        "bytes_before": bytes_before,
        "bytes_after": max(0, bytes_before - freed_bytes),
        "freed_bytes": freed_bytes,
    }


def run_directory(project_root: Path | str, run: dict[str, Any]) -> Path:
    return runs_root(project_root) / run["run_id"]


__all__ = [
    "RETRACE_VERSION",
    "RetraceError",
    "branch_from",
    "build_cli_command_prefix",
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
    "refresh_run_integrity",
    "rerun_from",
    "run_directory",
    "run_manifest",
    "run_summary",
    "runs_root",
    "validate_run",
    "write_run_seal",
]
