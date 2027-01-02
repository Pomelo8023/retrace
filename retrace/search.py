"""Local full-text search across recorded runs, commands and logs."""

from __future__ import annotations

import codecs
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .core import RetraceError, list_runs, run_directory, run_summary

# Kept for backwards compatibility with callers that import the old constant.
MAX_LOG_BYTES = 256 * 1024
SEARCH_CHUNK_BYTES = 1024 * 1024
MAX_LIMIT = 500
MAX_QUERY_CHARS = 4096
_WHITESPACE_RE = re.compile(r"\s+")
_SINCE_RE = re.compile(r"^(\d+)([mhd])$", re.IGNORECASE)


def parse_since(raw: str | None) -> datetime | None:
    """Parse ``7d`` / ``24h`` / ``30m`` or an ISO date into an aware datetime."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    match = _SINCE_RE.match(text)
    if match:
        try:
            amount = int(match.group(1))
            unit = match.group(2).lower()
            delta = {
                "m": timedelta(minutes=amount),
                "h": timedelta(hours=amount),
                "d": timedelta(days=amount),
            }[unit]
            return datetime.now(timezone.utc) - delta
        except (ValueError, OverflowError) as exc:
            raise RetraceError(
                f"invalid --since value: {raw!r} (use 30m, 24h, 7d or YYYY-MM-DD)"
            ) from exc
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RetraceError(
            f"invalid --since value: {raw!r} (use 30m, 24h, 7d or YYYY-MM-DD)"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _started_at(run: dict[str, Any]) -> datetime | None:
    raw = run.get("started_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _read_log(path: Path, limit: int = MAX_LOG_BYTES) -> str:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return ""
    if len(data) > limit:
        data = data[:limit]
    return data.decode("utf-8", errors="replace")


def _log_path(run_dir: Path, step: dict[str, Any], stream: str) -> Path | None:
    relative = step.get(f"{stream}_path")
    if not isinstance(relative, str) or not relative:
        return None
    root = run_dir.resolve()
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _snippet(text: str, terms: list[str], context: int) -> str:
    lowered = text.lower()
    positions = [lowered.find(term) for term in terms if lowered.find(term) >= 0]
    if not positions:
        return ""
    index = min(positions)
    matched_len = max(len(term) for term in terms if lowered.find(term) == index)
    start = max(0, index - context)
    end = min(len(text), index + matched_len + context * 2)
    snippet = _WHITESPACE_RE.sub(" ", text[start:end]).strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(text):
        snippet = snippet + "…"
    return snippet


def _inspect_field(
    label: str,
    text: str,
    state: tuple[list[str], set[str], list[dict[str, str]], bool, int],
) -> None:
    terms, found_terms, snippets, collect_snippets, context = state
    lowered = text.lower()
    present = [term for term in terms if term in lowered]
    if not present:
        return
    found_terms.update(present)
    if collect_snippets and len(snippets) < 3:
        snippet = _snippet(text, present, context)
        if snippet:
            snippets.append({"field": label, "snippet": snippet})


def _scan_log(
    path: Path,
    label: str,
    state: tuple[list[str], set[str], list[dict[str, str]], bool, int],
) -> None:
    """Stream a log in chunks so matches near the tail are never skipped.

    Keeps a small overlap between chunks so a query or context window that
    straddles a chunk boundary is still found. Memory stays bounded by the
    chunk size even for multi-GB logs.
    """
    terms, found_terms, snippets, collect_snippets, context = state
    if not terms:
        return
    max_term = max(len(term) for term in terms)
    overlap = max(2048, max_term + context * 3 + 16)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    carry = ""
    seen_snippets = {item.get("snippet") for item in snippets}
    try:
        handle = path.open("rb")
    except OSError:
        return
    with handle:
        while True:
            chunk = handle.read(SEARCH_CHUNK_BYTES)
            if not chunk:
                break
            text = carry + decoder.decode(chunk)
            lowered = text.lower()
            present = [term for term in terms if term in lowered]
            if present:
                found_terms.update(present)
                if collect_snippets and len(snippets) < 3:
                    snippet = _snippet(text, present, context)
                    if snippet and snippet not in seen_snippets:
                        snippets.append({"field": label, "snippet": snippet})
                        seen_snippets.add(snippet)
            carry = text[-overlap:] if len(text) > overlap else text
        tail = decoder.decode(b"", final=True)
        if tail:
            text = carry + tail
            lowered = text.lower()
            present = [term for term in terms if term in lowered]
            if present:
                found_terms.update(present)
                if collect_snippets and len(snippets) < 3:
                    snippet = _snippet(text, present, context)
                    if snippet and snippet not in seen_snippets:
                        snippets.append({"field": label, "snippet": snippet})
                        seen_snippets.add(snippet)


def search_runs(
    project_root: Path | str,
    query: str,
    *,
    status: str | None = None,
    since: str | datetime | None = None,
    labels: dict[str, str] | None = None,
    limit: int = 20,
    context: int = 80,
) -> dict[str, Any]:
    """Search run ids, projects, commands, stdout and stderr (newest first)."""
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    if not isinstance(query, str) or not query.strip():
        raise RetraceError("search query must not be empty")
    if len(query) > MAX_QUERY_CHARS:
        raise RetraceError(
            f"search query is too long (maximum {MAX_QUERY_CHARS} characters)"
        )
    if status is not None and status not in ("passed", "failed", "running"):
        raise RetraceError(f"invalid status filter: {status}")
    if (
        not isinstance(limit, int)
        or isinstance(limit, bool)
        or not 1 <= limit <= MAX_LIMIT
    ):
        raise RetraceError(f"limit must be between 1 and {MAX_LIMIT}")
    if (
        not isinstance(context, int)
        or isinstance(context, bool)
        or not 0 <= context <= 400
    ):
        raise RetraceError("context must be between 0 and 400")
    since_dt = parse_since(since) if isinstance(since, str) else since
    terms = list(
        dict.fromkeys(term for term in _WHITESPACE_RE.split(query.lower()) if term)
    )

    results: list[dict[str, Any]] = []
    total = 0
    for run in list_runs(root):
        if status is not None and run.get("status") != status:
            continue
        if labels:
            run_labels = (
                run.get("labels") if isinstance(run.get("labels"), dict) else {}
            )
            if any(run_labels.get(key) != value for key, value in labels.items()):
                continue
        if since_dt is not None:
            started = _started_at(run)
            if started is None or started < since_dt:
                continue
        run_dir = run_directory(root, run)
        collect_snippets = len(results) < limit
        found_terms: set[str] = set()
        snippets: list[dict[str, str]] = []

        state = (terms, found_terms, snippets, collect_snippets, context)
        _inspect_field("run_id", str(run.get("run_id") or ""), state)
        _inspect_field("project", str(run.get("project") or ""), state)
        _inspect_field("manifest", str(run.get("manifest_path") or ""), state)

        if len(found_terms) < len(terms) or (collect_snippets and len(snippets) < 3):
            for step in run.get("steps", []):
                if not isinstance(step, dict):
                    continue
                step_id = str(step.get("id") or "?")
                _inspect_field(f"step {step_id} · id", step_id, state)
                _inspect_field(
                    f"step {step_id} · command",
                    str(step.get("command") or ""),
                    state,
                )
                if len(found_terms) >= len(terms) and (
                    not collect_snippets or len(snippets) >= 3
                ):
                    break
                for stream in ("stdout", "stderr"):
                    path = _log_path(run_dir, step, stream)
                    if path is not None:
                        _scan_log(path, f"step {step_id} · {stream}", state)
                    if len(found_terms) >= len(terms) and (
                        not collect_snippets or len(snippets) >= 3
                    ):
                        break
                if len(found_terms) >= len(terms) and (
                    not collect_snippets or len(snippets) >= 3
                ):
                    break

        if len(found_terms) < len(terms):
            continue
        total += 1
        if not collect_snippets:
            continue
        item = run_summary(run)
        item["failed_step"] = run.get("failed_step")
        item["matches"] = snippets
        results.append(item)

    return {
        "query": query,
        "project": str(root),
        "status": status,
        "labels": labels or {},
        "since": since_dt.isoformat() if since_dt is not None else None,
        "total": total,
        "returned": len(results),
        "results": results,
    }
