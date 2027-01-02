"""Redact secrets before saving commands, manifests and logs."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

try:  # Python 3.11+
    from re import _parser as _re_parser
except ImportError:  # pragma: no cover - Python 3.9/3.10
    try:
        import sre_parse as _re_parser  # type: ignore[no-redef]
    except ImportError:  # pragma: no cover - unusual Python build
        _re_parser = None  # type: ignore[assignment]

from .core import RetraceError

REPLACEMENT = "[REDACTED]"
MAX_CUSTOM_PATTERN_LENGTH = 512
MAX_CUSTOM_REPEAT = 256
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


def _parser_op(name: str) -> Any:
    if _re_parser is None:
        return None
    return getattr(_re_parser, name, None)


def _op_set(*names: str) -> set[Any]:
    if _re_parser is None:
        return set()
    return {getattr(_re_parser, name) for name in names if hasattr(_re_parser, name)}


_REPEAT_OPS = _op_set("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT")
_SUBPATTERN_OP = _parser_op("SUBPATTERN")
_BRANCH_OP = _parser_op("BRANCH")
_ASSERT_OPS = _op_set("ASSERT", "ASSERT_NOT")
_ATOMIC_OPS = _op_set("ATOMIC_GROUP")
_MAXREPEAT = _parser_op("MAXREPEAT")
_CATEGORY_CHARS: dict[Any, set[int]] = {}
if _re_parser is not None:
    # A representative character domain lets us compare categories such as
    # \w vs \s or \S vs \s without treating every category as a wildcard.
    _representative = set(range(0x20, 0x7F)) | {
        9,
        10,
        11,
        12,
        13,
        0x100000,
    }
    _digits = set(range(ord("0"), ord("9") + 1))
    _spaces = {9, 10, 11, 12, 13, 32}
    _word = (
        _digits
        | set(range(ord("A"), ord("Z") + 1))
        | set(range(ord("a"), ord("z") + 1))
        | {ord("_")}
    )
    _linebreaks = {10, 13, 11, 12, 0x2028, 0x2029}
    for _name, _chars in (
        ("CATEGORY_DIGIT", _digits),
        ("CATEGORY_SPACE", _spaces),
        ("CATEGORY_WORD", _word),
        ("CATEGORY_NOT_DIGIT", _representative - _digits),
        ("CATEGORY_NOT_SPACE", _representative - _spaces),
        ("CATEGORY_NOT_WORD", _representative - _word),
        ("CATEGORY_LINEBREAK", _linebreaks),
        ("CATEGORY_NOT_LINEBREAK", _representative - _linebreaks),
    ):
        _cat = _parser_op(_name)
        if _cat is not None:
            _CATEGORY_CHARS[_cat] = _chars


# Signature: (possible first characters, may match empty). None means "any".
_Signature = tuple[Optional[set[int]], bool]


def _start_signature(subpattern: Any, depth: int = 0) -> _Signature:
    """Best-effort set of characters a subpattern can start with."""
    if depth > 40:
        return None, True
    chars: set[int] = set()
    unknown = False
    consumed = False
    for op, value in subpattern:
        if op in _ASSERT_OPS or op in _op_set("AT", "AT_BEGINNING", "AT_END"):
            continue
        consumed = True
        item_chars, item_nullable = _item_signature(op, value, depth + 1)
        if item_chars is None:
            unknown = True
        else:
            chars.update(item_chars)
        if not item_nullable:
            return (None if unknown else chars), False
    if not consumed:
        return set(), True
    return (None if unknown else chars), True


def _item_signature(op: Any, value: Any, depth: int = 0) -> _Signature:
    if depth > 40:
        return None, True
    if op == _parser_op("LITERAL"):
        return {int(value)}, False
    if op == _parser_op("NOT_LITERAL"):
        return None, False
    if op == _parser_op("IN"):
        chars: set[int] = set()
        for sub_op, sub_value in value:
            if sub_op == _parser_op("NEGATE"):
                return None, False
            if sub_op == _parser_op("LITERAL"):
                chars.add(int(sub_value))
            elif sub_op == _parser_op("RANGE"):
                start, end = sub_value
                if end - start > 512:
                    return None, False
                chars.update(range(start, end + 1))
            elif sub_op == _parser_op("CATEGORY"):
                known = _CATEGORY_CHARS.get(sub_value)
                if known is None:
                    return None, False
                chars.update(known)
            else:
                return None, False
        return chars, False
    if op == _parser_op("CATEGORY"):
        known = _CATEGORY_CHARS.get(value)
        return (set(known), False) if known is not None else (None, False)
    if op == _parser_op("ANY"):
        return None, False
    if op == _SUBPATTERN_OP:
        return _start_signature(value[3], depth + 1)
    if op == _BRANCH_OP:
        chars = set()
        unknown = False
        nullable = False
        for branch in value[1]:
            branch_chars, branch_nullable = _start_signature(branch, depth + 1)
            nullable = nullable or branch_nullable
            if branch_chars is None:
                unknown = True
            else:
                chars.update(branch_chars)
        return (None if unknown else chars), nullable
    if op in _REPEAT_OPS:
        minimum, _maximum, child = value
        chars, nullable = _start_signature(child, depth + 1)
        return chars, bool(minimum == 0 or nullable)
    if op in _ATOMIC_OPS:
        return _start_signature(value, depth + 1)
    return None, False


def _chars_may_overlap(left: _Signature, right: _Signature) -> bool:
    left_chars, _left_nullable = left
    right_chars, _right_nullable = right
    if left_chars is None or right_chars is None:
        return True
    return bool(left_chars & right_chars)


def _branches_overlap(branches: list[Any]) -> bool:
    signatures = [_start_signature(branch) for branch in branches]
    # A repeated group with a branch that can match empty can loop/backtrack.
    if any(nullable for _chars, nullable in signatures):
        return True
    for index, left in enumerate(signatures):
        for right in signatures[index + 1 :]:
            if _chars_may_overlap(left, right):
                return True
    return False


def _repeat_is_variable(minimum: Any, maximum: Any) -> bool:
    if _MAXREPEAT is not None and maximum == _MAXREPEAT:
        return True
    return minimum != maximum


def _repeat_is_too_large(minimum: Any, maximum: Any) -> bool:
    del minimum
    if _MAXREPEAT is not None and maximum == _MAXREPEAT:
        return False
    return isinstance(maximum, int) and maximum > MAX_CUSTOM_REPEAT


def _has_risky_pattern(
    subpattern: Any, inside_repeat: bool = False, depth: int = 0
) -> bool:
    """Reject patterns likely to trigger catastrophic regex backtracking.

    This is intentionally conservative for custom redaction rules: nested or
    adjacent variable repeats that can match the same characters, ambiguous
    alternations inside repeats, and overly large counted repeats are refused.
    """
    if _re_parser is None:
        return False
    if depth > 60:
        return True
    prev_repeat_sig: _Signature | None = None
    for op, value in subpattern:
        if op in _REPEAT_OPS:
            minimum, maximum, child = value
            if _repeat_is_too_large(minimum, maximum):
                return True
            variable = _repeat_is_variable(minimum, maximum)
            if inside_repeat and variable:
                return True
            if _has_risky_pattern(child, inside_repeat or variable, depth + 1):
                return True
            sig = _item_signature(op, value, depth + 1)
            if (
                variable
                and prev_repeat_sig is not None
                and _chars_may_overlap(prev_repeat_sig, sig)
            ):
                return True
            prev_repeat_sig = sig if variable else None
            continue
        if op == _SUBPATTERN_OP:
            if _has_risky_pattern(value[3], inside_repeat, depth + 1):
                return True
            prev_repeat_sig = None
            continue
        if op == _BRANCH_OP:
            if inside_repeat and _branches_overlap(value[1]):
                return True
            for branch in value[1]:
                if _has_risky_pattern(branch, inside_repeat, depth + 1):
                    return True
            prev_repeat_sig = None
            continue
        if op in _ASSERT_OPS:
            if _has_risky_pattern(value[1], inside_repeat, depth + 1):
                return True
            continue
        if op in _ATOMIC_OPS:
            if _has_risky_pattern(value, inside_repeat, depth + 1):
                return True
            prev_repeat_sig = None
            continue
        if op in _op_set("AT", "AT_BEGINNING", "AT_END"):
            continue
        prev_repeat_sig = None
    return False


def _validate_custom_pattern(raw: str) -> None:
    if len(raw) > MAX_CUSTOM_PATTERN_LENGTH:
        raise RetraceError(
            f"redact pattern is too long (limit {MAX_CUSTOM_PATTERN_LENGTH} characters)"
        )
    if _re_parser is None:
        return
    try:
        parsed = _re_parser.parse(raw)
    except Exception:  # noqa: BLE001 - compiled above; parser is best effort
        return
    if _has_risky_pattern(parsed):
        raise RetraceError(
            "redact pattern is too risky for backtracking (nested/overlapping "
            "repeats, ambiguous alternation inside a repeat, or a repeat count "
            f"larger than {MAX_CUSTOM_REPEAT}); simplify the pattern"
        )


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
        _validate_custom_pattern(raw)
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
    except (OSError, ValueError) as exc:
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
