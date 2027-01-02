"""Read-only environment and project diagnostics for Retrace."""

from __future__ import annotations

import os
import platform
import socket
import stat
import sys
from pathlib import Path
from typing import Any

from .core import (
    MANIFEST_FILE,
    RETRACE_VERSION,
    RUNS_DIR,
    STATE_DIR,
    RetraceError,
    ensure_state_gitignore,
    list_runs,
    load_manifest,
)


def _check(
    name: str, status: str, message: str, hint: str | None = None
) -> dict[str, Any]:
    item: dict[str, Any] = {"name": name, "status": status, "message": message}
    if hint:
        item["hint"] = hint
    return item


def run_doctor(
    project_root: Path | str, *, port: int = 8765, fix: bool = False
) -> dict[str, Any]:
    """Check runtime, project, manifest, state and local viewer port.

    Read-only by default. With ``fix=True`` only safe state fixes are applied:
    create .retrace/.gitignore and tighten POSIX .retrace directory permissions
    to 0700; manifests, commands and project files are untouched.
    """
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise RetraceError("port must be between 1 and 65535")
    root = Path(project_root).expanduser().resolve()
    checks: list[dict[str, Any]] = []
    fixes: list[str] = []

    version = (
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    system = platform.system() or "unknown"
    machine = platform.machine() or ""
    checks.append(
        _check("python", "ok", f"Python {version} ({system} {machine})".rstrip())
    )

    if not root.exists():
        checks.append(
            _check(
                "project",
                "fail",
                f"project directory does not exist: {root}",
                "Check --project or create the directory first.",
            )
        )
    elif not root.is_dir():
        checks.append(
            _check(
                "project",
                "fail",
                f"project path is not a directory: {root}",
                "Pass a directory with --project.",
            )
        )
    elif not os.access(root, os.W_OK):
        checks.append(
            _check(
                "project",
                "fail",
                f"project directory is not writable: {root}",
                "Choose a writable folder or fix its permissions.",
            )
        )
    else:
        checks.append(_check("project", "ok", f"project directory is writable: {root}"))
        manifest_path = root / MANIFEST_FILE
        if manifest_path.is_file():
            try:
                _, manifest = load_manifest(manifest_path)
                checks.append(
                    _check(
                        "manifest",
                        "ok",
                        f"{MANIFEST_FILE} is valid ({len(manifest['steps'])} step(s))",
                    )
                )
            except RetraceError as exc:
                checks.append(
                    _check(
                        "manifest",
                        "fail",
                        f"{MANIFEST_FILE} is invalid: {exc}",
                        "Fix the JSON/fields, or run `retrace init` in a new folder.",
                    )
                )
        else:
            checks.append(
                _check(
                    "manifest",
                    "warn",
                    f"no {MANIFEST_FILE} found in this folder",
                    "Run `retrace init` to create a starter manifest, or `retrace desktop` to use the Chinese GUI.",
                )
            )

        state_dir = root / STATE_DIR
        ignore = state_dir / ".gitignore"
        if state_dir.is_symlink() or (state_dir.exists() and not state_dir.is_dir()):
            checks.append(
                _check(
                    "state",
                    "fail",
                    f"{STATE_DIR} is a symbolic link or not a directory",
                    "Remove the symbolic link or file and let Retrace create a normal state directory.",
                )
            )
        elif not state_dir.is_dir():
            if fix:
                ensure_state_gitignore(root)
                if ignore.is_file():
                    fixes.append("created .retrace/.gitignore")
                    checks.append(
                        _check(
                            "state",
                            "ok",
                            "0 recorded run(s); created .retrace/.gitignore",
                        )
                    )
                else:
                    checks.append(
                        _check(
                            "state",
                            "warn",
                            "no .retrace directory yet; could not create .retrace/.gitignore",
                            "Check project directory permissions, or run a task once.",
                        )
                    )
            else:
                checks.append(
                    _check(
                        "state",
                        "warn",
                        "no .retrace directory yet; no runs have been recorded here",
                        "Run a task with `retrace run retrace.json`, use the desktop app, or pass `--fix`.",
                    )
                )
        elif (state_dir / RUNS_DIR).is_symlink():
            checks.append(
                _check(
                    "state",
                    "fail",
                    f"{STATE_DIR}/{RUNS_DIR} is a symbolic link",
                    "Remove the symbolic link so runs are stored inside this project only.",
                )
            )
        elif ignore.is_symlink():
            checks.append(
                _check(
                    "state",
                    "warn",
                    f"{STATE_DIR}/.gitignore is a symbolic link; Retrace will not write through it",
                    "Remove the symbolic link if you want Retrace to manage .retrace/.gitignore.",
                )
            )
        else:
            try:
                run_count = len(list_runs(root))
            except RetraceError as exc:
                run_count = 0
                checks.append(
                    _check(
                        "state",
                        "warn",
                        f"could not read run state: {exc}",
                        "Check permissions on .retrace/runs.",
                    )
                )
            else:
                if not ignore.is_file() and fix:
                    ensure_state_gitignore(root)
                    if ignore.is_file():
                        fixes.append("created .retrace/.gitignore")
                if ignore.is_file():
                    checks.append(
                        _check(
                            "state",
                            "ok",
                            f"{run_count} recorded run(s); .retrace/.gitignore is present",
                        )
                    )
                else:
                    checks.append(
                        _check(
                            "state",
                            "warn",
                            f"{run_count} recorded run(s); .retrace/.gitignore is missing",
                            "Run `retrace init`, a new run, or `retrace doctor --fix`; keep .retrace out of Git.",
                        )
                    )

    state_dir = root / STATE_DIR
    if (
        os.name != "nt"
        and state_dir.is_dir()
        and not state_dir.is_symlink()
        and (state_dir / RUNS_DIR).is_dir()
        and not (state_dir / RUNS_DIR).is_symlink()
    ):
        loose: list[str] = []
        targets = [state_dir, state_dir / RUNS_DIR]
        for target in targets:
            try:
                mode = stat.S_IMODE(target.stat().st_mode)
            except OSError:
                continue
            if mode & 0o077:
                loose.append(str(target.relative_to(root)))
        if loose:
            if fix:
                for target in targets:
                    try:
                        os.chmod(target, 0o700)
                    except OSError:
                        pass
                fixes.append("tightened .retrace permissions to 0700")
                checks.append(
                    _check(
                        "state_permissions",
                        "ok",
                        "tightened .retrace and .retrace/runs permissions to 0700",
                    )
                )
            else:
                checks.append(
                    _check(
                        "state_permissions",
                        "warn",
                        f"state directories are accessible by other users: {', '.join(loose)}",
                        "Run `retrace doctor --fix` or `chmod 700 .retrace .retrace/runs` to keep run logs private.",
                    )
                )
        else:
            checks.append(
                _check(
                    "state_permissions",
                    "ok",
                    ".retrace and .retrace/runs permissions are private (0700)",
                )
            )

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError:
        checks.append(
            _check(
                "viewer_port",
                "warn",
                f"127.0.0.1:{port} is already in use",
                "If Retrace is already running, open its existing link; otherwise use `retrace ui --port <other>`.",
            )
        )
    else:
        checks.append(
            _check(
                "viewer_port", "ok", f"127.0.0.1:{port} is available for `retrace ui`"
            )
        )
    finally:
        probe.close()

    fails = sum(1 for item in checks if item["status"] == "fail")
    warnings = sum(1 for item in checks if item["status"] == "warn")
    return {
        "ok": fails == 0,
        "version": RETRACE_VERSION,
        "project": str(root),
        "fails": fails,
        "warnings": warnings,
        "fixes": fixes,
        "checks": checks,
    }


__all__ = ["run_doctor"]
