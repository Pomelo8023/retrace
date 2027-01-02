"""Audit existing run records for secrets, without printing secret values."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core import (
    RetraceError,
    list_runs,
    load_run,
    refresh_run_integrity,
    run_directory,
)
from .redact import (
    DEFAULT_RULE_LABELS,
    STREAM_REDACT_THRESHOLD,
    build_rules,
    redact_file,
    rule_labels,
)


def _run_patterns(run_dir: Path) -> list[str]:
    manifest = run_dir / "manifest.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    raw = data.get("redact") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str) and item.strip()]


def _read_text(path: Path) -> str:
    try:
        with path.open(
            "r", encoding="utf-8", errors="surrogateescape", newline=""
        ) as handle:
            return handle.read()
    except OSError as exc:
        raise RetraceError(f"cannot read {path.name}: {exc}") from exc


def _scan_text(text: str, rules: list[Any]) -> tuple[int, list[str]]:
    labels = rule_labels(max(0, len(rules) - len(DEFAULT_RULE_LABELS)))
    total = 0
    hit_labels: list[str] = []
    for index, (pattern, _replacement) in enumerate(rules):
        count = sum(1 for _pattern in pattern.finditer(text))
        if count:
            total += count
            label = labels[index] if index < len(labels) else "自定义规则"
            if label not in hit_labels:
                hit_labels.append(label)
    return total, hit_labels


def _count_in_file(path: Path, rules: list[Any]) -> tuple[int, list[str]]:
    size = path.stat().st_size
    if size <= STREAM_REDACT_THRESHOLD:
        return _scan_text(_read_text(path), rules)
    total = 0
    hit_labels: list[str] = []
    try:
        with path.open(
            "r", encoding="utf-8", errors="surrogateescape", newline=""
        ) as handle:
            for line in handle:
                matches, labels = _scan_text(line, rules)
                total += matches
                for label in labels:
                    if label not in hit_labels:
                        hit_labels.append(label)
    except OSError as exc:
        raise RetraceError(f"cannot read {path.name}: {exc}") from exc
    return total, hit_labels


def scan_run(
    project_root: Path | str,
    run_id: str,
    *,
    fix: bool = False,
    extra_patterns: list[str] | None = None,
) -> dict[str, Any]:
    """Scan one recorded run for likely secrets; optionally redact in place.

    Finding entries never include the matched text, line content, or any
    other secret-bearing fragment.
    """
    root = Path(project_root).expanduser().resolve()
    run = load_run(root, run_id)
    run_dir = run_directory(root, run)
    patterns = [*_run_patterns(run_dir), *(extra_patterns or [])]
    try:
        rules = build_rules(patterns)
    except RetraceError as exc:
        raise RetraceError(f"cannot build redaction rules: {exc}") from exc

    findings: list[dict[str, Any]] = []
    total_matches = 0
    remaining_matches = 0
    fixed_files = 0
    root_resolved = run_dir.resolve()
    try:
        candidates = sorted(path for path in run_dir.rglob("*") if path.is_file())
    except OSError as exc:
        raise RetraceError(f"cannot list run files: {exc}") from exc

    for path in candidates:
        try:
            resolved = path.resolve()
            resolved.relative_to(root_resolved)
        except (OSError, ValueError):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        try:
            matches, labels = _count_in_file(path, rules)
        except OSError as exc:
            raise RetraceError(f"cannot scan {path.name}: {exc}") from exc
        if not matches:
            continue
        relative = path.relative_to(run_dir).as_posix()
        item: dict[str, Any] = {
            "file": relative,
            "matches": matches,
            "rules": labels,
            "fixed": False,
            "remaining": matches,
        }
        total_matches += matches
        if fix:
            try:
                redact_file(path, rules)
                after_matches, _after_labels = _count_in_file(path, rules)
            except RetraceError:
                raise
            except OSError as exc:
                raise RetraceError(f"cannot redact {relative}: {exc}") from exc
            item["remaining"] = after_matches
            item["fixed"] = after_matches == 0
            if item["fixed"]:
                fixed_files += 1
            remaining_matches += after_matches
        else:
            remaining_matches += matches
        findings.append(item)

    if fix and total_matches:
        try:
            # run.json itself may have been redacted; reload it before writing
            # it back so stale in-memory secrets are never reintroduced.
            updated_run = load_run(root, run["run_id"])
            refresh_run_integrity(run_dir, updated_run)
        except RetraceError as exc:
            raise RetraceError(
                f"cannot refresh run integrity after redaction: {exc}"
            ) from exc

    return {
        "run_id": run["run_id"],
        "project": str(root),
        "clean": total_matches == 0,
        "ok": remaining_matches == 0,
        "total_matches": total_matches,
        "remaining_matches": remaining_matches,
        "files_with_findings": len(findings),
        "fixed_files": fixed_files,
        "fixed": bool(fix),
        "findings": findings,
    }


def scan_runs(
    project_root: Path | str,
    run_id: str | None = None,
    *,
    fix: bool = False,
    extra_patterns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Scan one run (when ``run_id`` is given) or every recorded run."""
    root = Path(project_root).expanduser().resolve()
    if run_id:
        return [
            scan_run(
                root,
                run_id,
                fix=fix,
                extra_patterns=extra_patterns,
            )
        ]
    return [
        scan_run(root, run["run_id"], fix=fix, extra_patterns=extra_patterns)
        for run in list_runs(root)
    ]


__all__ = ["scan_run", "scan_runs"]
