"""Redact secrets before saving commands, manifests and logs."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .core import RetraceError

REPLACEMENT = "[REDACTED]"
# Files at or below this size are redacted as one document so multiline custom
# patterns keep working; larger logs are streamed line by line to bound memory.
STREAM_REDACT_THRESHOLD = 8 * 1024 * 1024

# Each rule is (compiled regex, replacement callable). Replacement callables
# receive the match object and return the safe text.
_RawRule = tuple[re.Pattern[str], Any]

DEFAULT_RAW_RULES: list[tuple[str, Any]] = [
    (
        r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b",
        lambda match: REPLACEMENT,
    ),
    (r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", lambda match: REPLACEMENT),
    (r"\bsk-[A-Za-z0-9_-]{20,}\b", lambda match: REPLACEMENT),
    (r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b", lambda match: REPLACEMENT),
    (
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}",
        lambda match: "Bearer " + REPLACEMENT,
    ),
    (
        r"(?i)\b(https?://)([^/\s:@]+):([^/\s@]+)@",
        lambda match: f"{match.group(1)}{REPLACEMENT}@",
    ),
    (
        r"(?i)(['\"]?\b(?:password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key|client[_-]?secret)\b['\"]?)(\s*[:=]\s*)(['\"]?)(?!\[REDACTED\])([^\s'\"`;,]{6,})(['\"]?)",
        lambda match: (
            f"{match.group(1)}{match.group(2)}{match.group(3)}"
            f"{REPLACEMENT}{match.group(5)}"
        ),
    ),
]

DEFAULT_RULE_LABELS: tuple[str, ...] = (
    "GitHub 令牌",
    "AWS Access Key",
    "sk- 令牌",
    "Slack 令牌",
    "Bearer 令牌",
    "URL 账号密码",
    "密码/令牌赋值",
)
_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "token",
        "secret",
        "api_key",
        "apikey",
        "access_key",
        "client_secret",
        "authorization",
    }
)


def rule_labels(extra_count: int = 0) -> list[str]:
    """Return human labels aligned with rules from :func:`build_rules`."""
    return [*DEFAULT_RULE_LABELS, *(["自定义规则"] * max(0, int(extra_count)))]


def build_rules(
    extra_patterns: list[str] | tuple[str, ...] | None = None,
) -> list[_RawRule]:
    """Compile default rules plus user supplied regular expressions."""
    rules: list[_RawRule] = [
        (re.compile(pattern, re.MULTILINE), replacement)
        for pattern, replacement in DEFAULT_RAW_RULES
    ]
    for raw in extra_patterns or []:
        if not isinstance(raw, str) or not raw.strip():
            raise RetraceError("redact patterns must be non-empty strings")
        try:
            compiled = re.compile(raw, re.MULTILINE)
        except re.error as exc:
            raise RetraceError(f"invalid redact pattern {raw!r}: {exc}") from exc
        rules.append((compiled, lambda match: REPLACEMENT))
    return rules


def redact_text(text: str, rules: list[_RawRule] | None = None) -> str:
    active = rules if rules is not None else build_rules()
    result = text
    for pattern, replacement in active:
        result = pattern.sub(replacement, result)
    return result


def redact_file(path: Path, rules: list[_RawRule] | None = None) -> None:
    """Redact a text log in place, preserving line endings and raw bytes.

    ``surrogateescape`` keeps non-UTF-8 bytes (GBK output, binary logs) intact
    while still allowing ASCII/Unicode regex rules to match valid text. Files
    with no matches are left untouched. Large logs are streamed line by line so
    memory use stays bounded.
    """
    active = rules if rules is not None else build_rules()
    if not path.is_file():
        return
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise RetraceError(f"cannot stat {path.name}: {exc}") from exc
    temp = path.with_name(path.name + ".redact.tmp")
    if size <= STREAM_REDACT_THRESHOLD:
        try:
            with path.open(
                "r", encoding="utf-8", errors="surrogateescape", newline=""
            ) as source:
                original = source.read()
        except OSError as exc:
            raise RetraceError(f"cannot read {path.name}: {exc}") from exc
        cleaned = redact_text(original, active)
        if cleaned == original:
            return
        try:
            with temp.open(
                "w", encoding="utf-8", errors="surrogateescape", newline=""
            ) as target:
                target.write(cleaned)
            os.replace(temp, path)
        except OSError as exc:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise RetraceError(f"cannot redact {path.name}: {exc}") from exc
        return

    changed = False
    try:
        with (
            path.open(
                "r", encoding="utf-8", errors="surrogateescape", newline=""
            ) as source,
            temp.open(
                "w", encoding="utf-8", errors="surrogateescape", newline=""
            ) as target,
        ):
            for line in source:
                cleaned_line = redact_text(line, active)
                if cleaned_line != line:
                    changed = True
                target.write(cleaned_line)
        if not changed:
            temp.unlink(missing_ok=True)
            return
        os.replace(temp, path)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RetraceError(f"cannot redact {path.name}: {exc}") from exc


def redact_structure(
    value: Any,
    rules: list[_RawRule] | None = None,
    *,
    skip_keys: frozenset[str] = frozenset({"redact"}),
) -> Any:
    """Recursively redact strings inside JSON-like structures."""
    active = rules if rules is not None else build_rules()
    if isinstance(value, str):
        return redact_text(value, active)
    if isinstance(value, list):
        return [redact_structure(item, active, skip_keys=skip_keys) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in skip_keys:
                result[key] = item
            elif (
                isinstance(key, str)
                and key.strip().lower().replace("-", "_") in _SENSITIVE_KEYS
                and isinstance(item, str)
                and item
                and item != REPLACEMENT
            ):
                result[key] = REPLACEMENT
            else:
                result[key] = redact_structure(item, active, skip_keys=skip_keys)
        return result
    return value


def redact_manifest_file(
    path: Path,
    rules: list[_RawRule] | None = None,
    *,
    redact_patterns: list[str] | None = None,
) -> None:
    """Redact a saved manifest.json copy and persist effective custom patterns."""
    active = rules if rules is not None else build_rules()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RetraceError(f"cannot read saved manifest for redaction: {exc}") from exc
    cleaned = redact_structure(data, active)
    if redact_patterns and isinstance(cleaned, dict):
        cleaned["redact"] = list(redact_patterns)
    try:
        path.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise RetraceError(f"cannot write redacted manifest: {exc}") from exc


__all__ = [
    "DEFAULT_RAW_RULES",
    "DEFAULT_RULE_LABELS",
    "REPLACEMENT",
    "STREAM_REDACT_THRESHOLD",
    "build_rules",
    "redact_file",
    "redact_manifest_file",
    "redact_structure",
    "redact_text",
    "rule_labels",
]
