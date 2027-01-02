"""Integrity verification for recorded Retrace runs."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .core import (
    SEAL_FILE,
    RetraceError,
    list_runs,
    load_run,
    resolve_under,
    run_directory,
    sha256_file,
)


def _seal_issues(run_dir: Path) -> tuple[bool, list[dict[str, Any]]]:
    """Check the per-run content seal, if present.

    The seal is an internal consistency record rather than a signature: it
    detects accidental edits, partial copies and mixed archives. An attacker
    who can rewrite every file in the run can also rewrite the seal.
    """
    seal_path = run_dir / SEAL_FILE
    issues: list[dict[str, Any]] = []
    if seal_path.is_symlink():
        return False, [{"kind": "seal", "path": SEAL_FILE, "reason": "unsafe_path"}]
    if not seal_path.is_file():
        return False, issues
    try:
        payload = json.loads(seal_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return True, [
            {
                "kind": "seal",
                "path": SEAL_FILE,
                "reason": "invalid_seal",
                "detail": str(exc),
            }
        ]
    if (
        not isinstance(payload, dict)
        or payload.get("algorithm") != "sha256"
        or not isinstance(payload.get("files"), dict)
    ):
        return True, [
            {
                "kind": "seal",
                "path": SEAL_FILE,
                "reason": "invalid_seal",
                "detail": "unsupported seal format",
            }
        ]

    expected_files = payload["files"]
    expected_paths: set[str] = set()
    for relative, expected in expected_files.items():
        if (
            not isinstance(relative, str)
            or not relative
            or relative == SEAL_FILE
            or not isinstance(expected, dict)
        ):
            issues.append(
                {
                    "kind": "seal",
                    "path": str(relative),
                    "reason": "invalid_seal",
                }
            )
            continue
        expected_paths.add(relative)
        raw_path = run_dir / relative
        if raw_path.is_symlink():
            issues.append(
                {"kind": "seal", "path": relative, "reason": "seal_unsafe_path"}
            )
            continue
        try:
            path = raw_path.resolve()
            path.relative_to(run_dir)
        except (OSError, ValueError):
            issues.append(
                {"kind": "seal", "path": relative, "reason": "seal_unsafe_path"}
            )
            continue
        if not path.is_file():
            issues.append(
                {"kind": "seal", "path": relative, "reason": "seal_missing_file"}
            )
            continue
        try:
            size = path.stat().st_size
            actual_sha = sha256_file(path)
        except (OSError, RetraceError) as exc:
            issues.append(
                {
                    "kind": "seal",
                    "path": relative,
                    "reason": "seal_unreadable",
                    "detail": str(exc),
                }
            )
            continue
        expected_sha = expected.get("sha256")
        expected_size = expected.get("size")
        if (
            not isinstance(expected_sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha)
            or expected_sha != actual_sha
            or not isinstance(expected_size, int)
            or isinstance(expected_size, bool)
            or expected_size != size
        ):
            issues.append(
                {
                    "kind": "seal",
                    "path": relative,
                    "reason": "seal_mismatch",
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "expected_size": expected_size,
                    "actual_size": size,
                }
            )

    for path in sorted(run_dir.rglob("*")):
        if path == seal_path:
            continue
        if path.is_symlink():
            relative = path.relative_to(run_dir).as_posix()
            if relative not in expected_paths:
                issues.append(
                    {"kind": "seal", "path": relative, "reason": "seal_unexpected_file"}
                )
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(run_dir).as_posix()
        if relative not in expected_paths:
            issues.append(
                {"kind": "seal", "path": relative, "reason": "seal_unexpected_file"}
            )
    return True, issues


def verify_run(project_root: Path | str, run_id: str) -> dict[str, Any]:
    """Verify recorded input/output hashes, logs, manifest and content seal."""
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    run_dir = run_directory(root, run).resolve()
    issues: list[dict[str, Any]] = []
    files_checked = 0
    logs_checked = 0
    logs_hashed = 0

    manifest_path = run_dir / "manifest.json"
    expected_manifest_sha = run.get("manifest_sha256")
    if isinstance(expected_manifest_sha, str):
        if manifest_path.is_symlink():
            issues.append(
                {"kind": "manifest", "path": "manifest.json", "reason": "unsafe_path"}
            )
        elif not manifest_path.is_file():
            issues.append(
                {"kind": "manifest", "path": "manifest.json", "reason": "missing"}
            )
        else:
            try:
                actual_manifest_sha = sha256_file(manifest_path)
            except RetraceError as exc:
                issues.append(
                    {
                        "kind": "manifest",
                        "path": "manifest.json",
                        "reason": "unreadable",
                        "detail": str(exc),
                    }
                )
            else:
                if actual_manifest_sha != expected_manifest_sha:
                    issues.append(
                        {
                            "kind": "manifest",
                            "path": "manifest.json",
                            "reason": "manifest_changed",
                            "expected_sha256": expected_manifest_sha,
                            "actual_sha256": actual_manifest_sha,
                        }
                    )

    sealed, seal_problems = _seal_issues(run_dir)
    issues.extend(seal_problems)

    for step in run.get("steps", []):
        if not isinstance(step, dict):
            continue
        step_id = step.get("id")
        for kind in ("inputs", "outputs"):
            items = step.get(kind) or []
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                relative = item.get("path")
                files_checked += 1
                try:
                    path = resolve_under(root, relative)
                except RetraceError:
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "unsafe_path",
                        }
                    )
                    continue
                if not path.is_file():
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "missing",
                        }
                    )
                    continue
                try:
                    size = path.stat().st_size
                    actual_sha = sha256_file(path)
                except (OSError, RetraceError) as exc:
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "unreadable",
                            "detail": str(exc),
                        }
                    )
                    continue
                expected_sha = item.get("sha256")
                expected_size = item.get("size")
                if (expected_sha and actual_sha != expected_sha) or (
                    isinstance(expected_size, int) and size != expected_size
                ):
                    issues.append(
                        {
                            "step": step_id,
                            "kind": kind,
                            "path": str(relative),
                            "reason": "changed",
                            "expected_sha256": expected_sha,
                            "actual_sha256": actual_sha,
                            "expected_size": expected_size,
                            "actual_size": size,
                        }
                    )

        for stream in ("stdout", "stderr"):
            relative = step.get(f"{stream}_path")
            if not isinstance(relative, str) or not relative:
                continue
            logs_checked += 1
            raw_path = run_dir / relative
            if raw_path.is_symlink():
                issues.append(
                    {
                        "step": step_id,
                        "kind": "log",
                        "path": relative,
                        "reason": "unsafe_path",
                    }
                )
                continue
            path = raw_path.resolve()
            try:
                path.relative_to(run_dir)
            except ValueError:
                issues.append(
                    {
                        "step": step_id,
                        "kind": "log",
                        "path": relative,
                        "reason": "unsafe_path",
                    }
                )
                continue
            if not path.is_file():
                issues.append(
                    {
                        "step": step_id,
                        "kind": "log",
                        "path": relative,
                        "reason": "missing",
                    }
                )
                continue
            expected_sha = step.get(f"{stream}_sha256")
            expected_size = step.get(f"{stream}_size")
            if isinstance(expected_sha, str):
                logs_hashed += 1
                try:
                    size = path.stat().st_size
                    actual_sha = sha256_file(path)
                except (OSError, RetraceError) as exc:
                    issues.append(
                        {
                            "step": step_id,
                            "kind": "log",
                            "path": relative,
                            "reason": "unreadable",
                            "detail": str(exc),
                        }
                    )
                    continue
                if actual_sha != expected_sha or (
                    isinstance(expected_size, int) and size != expected_size
                ):
                    issues.append(
                        {
                            "step": step_id,
                            "kind": "log",
                            "path": relative,
                            "reason": "log_changed",
                            "expected_sha256": expected_sha,
                            "actual_sha256": actual_sha,
                            "expected_size": expected_size,
                            "actual_size": size,
                        }
                    )

    return {
        "run_id": run_id,
        "status": run.get("status"),
        "ok": not issues,
        "files_checked": files_checked,
        "logs_checked": logs_checked,
        "logs_hashed": logs_hashed,
        "sealed": sealed,
        "issues": issues,
    }


def verify_runs(
    project_root: Path | str, run_id: str | None = None
) -> list[dict[str, Any]]:
    """Verify one run, or every parseable run in the project."""
    if run_id is not None:
        return [verify_run(project_root, run_id)]
    results: list[dict[str, Any]] = []
    for summary in list_runs(project_root):
        candidate = str(summary.get("run_id") or "")
        try:
            results.append(verify_run(project_root, candidate))
        except RetraceError as exc:
            results.append(
                {
                    "run_id": candidate,
                    "status": summary.get("status"),
                    "ok": False,
                    "files_checked": 0,
                    "logs_checked": 0,
                    "logs_hashed": 0,
                    "sealed": False,
                    "issues": [{"reason": "invalid_record", "detail": str(exc)}],
                }
            )
    return results


__all__ = ["verify_run", "verify_runs"]
