"""Local, read-only web UI for Retrace.

The server binds to loopback by default and only exposes trace data that is
already present under the project's `.retrace/runs/` directory. It never
executes commands or mutates run state.
"""

from __future__ import annotations

import ipaddress
import json
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from collections import deque
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .core import (
    RETRACE_VERSION,
    RetraceError,
    diff_runs,
    export_run,
    list_runs,
    load_run,
    run_directory,
    run_summary,
)
from .resources import resource_dir
from .triage import last_good_context

INDEX_PATH = resource_dir() / "web" / "index.html"
MAX_LOG_BYTES = 2 * 1024 * 1024
ACCESS_COOKIE = "retrace_view"
ACCESS_HEADER = "X-Retrace-Access-Token"
AUTH_FAILURE_LIMIT = 20
AUTH_FAILURE_WINDOW_SECONDS = 60.0
AUTH_BLOCK_SECONDS = 60.0
AUTH_MAX_TRACKED_CLIENTS = 512

_RUN_ROUTE = re.compile(r"^/api/runs/([^/]+)$")
_LAST_GOOD_ROUTE = re.compile(r"^/api/runs/([^/]+)/last-good$")
_LOG_ROUTE = re.compile(r"^/api/runs/([^/]+)/steps/(\d{1,9})/(stdout|stderr)$")
_EXPORT_ROUTE = re.compile(r"^/api/runs/([^/]+)/export$")
_DIFF_ROUTE = re.compile(r"^/api/runs/([^/]+)/diff/([^/]+)$")
_DIFF_REPORT_ROUTE = re.compile(r"^/api/runs/([^/]+)/diff/([^/]+)/report$")


def host_header_allowed(value: str | None) -> bool:
    """Allow loopback names and IP literals only, blocking DNS rebinding."""
    if not value:
        return False
    try:
        hostname = urllib.parse.urlsplit("//" + value).hostname
    except ValueError:
        return False
    if not hostname:
        return False
    lower = hostname.lower().rstrip(".")
    if lower == "localhost" or lower.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(lower)
    except ValueError:
        return False
    return True


class RetraceUIHandler(BaseHTTPRequestHandler):
    server_version = f"RetraceUI/{RETRACE_VERSION}"
    sys_version = ""

    def version_string(self) -> str:
        return self.server_version

    def log_message(self, format: str, *args: Any) -> None:
        if not getattr(self.server, "quiet", True):
            super().log_message(format, *args)

    def _access_token(self) -> str | None:
        token = getattr(self.server, "access_token", None)
        return token if isinstance(token, str) and token else None

    def _supplied_cookie_token(self) -> str:
        raw = self.headers.get("Cookie")
        if not raw:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:  # noqa: BLE001 - ignore malformed Cookie headers
            return ""
        morsel = cookie.get(ACCESS_COOKIE)
        return morsel.value if morsel is not None else ""

    def _request_authorized(self, token: str) -> bool:
        supplied = self.headers.get(ACCESS_HEADER, "")
        if not supplied:
            supplied = self._supplied_cookie_token()
        return bool(supplied) and secrets.compare_digest(supplied, token)

    def _deny_access(self, status: int, message: str) -> None:
        if urllib.parse.urlsplit(self.path).path.startswith("/api/"):
            self._send_json({"error": message}, status=status)
        else:
            self._send_text(message, "text/plain; charset=utf-8", status=status)

    def _client_address(self) -> str:
        try:
            return str(self.client_address[0])
        except (AttributeError, IndexError, TypeError):
            return "unknown"

    def _check_lan_access(self, path: str) -> bool:
        """Return True when this request was answered by the access check."""
        token = self._access_token()
        if token is None:
            return False
        client = self._client_address()
        if self.server.auth_blocked(client):
            self._deny_access(429, "尝试次数过多，请稍后再试")
            return True
        if path in ("/", "/index.html"):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            supplied = query.get("token", [""])[0]
            if supplied and secrets.compare_digest(supplied, token):
                self._send_redirect_with_cookie("/", token)
                return True
        if self._request_authorized(token):
            return False
        self.server.record_auth_failure(client)
        status = 429 if self.server.auth_blocked(client) else 403
        message = (
            "尝试次数过多，请稍后再试"
            if status == 429
            else "需要有效的手机访问链接（请从电脑上的 Retrace 复制最新链接）"
        )
        self._deny_access(status, message)
        return True

    def _send_redirect_with_cookie(self, location: str, token: str) -> None:
        try:
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header(
                "Set-Cookie",
                f"{ACCESS_COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200",
            )
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if not host_header_allowed(self.headers.get("Host")):
            if path.startswith("/api/"):
                return self._send_json({"error": "forbidden host"}, status=403)
            return self._send_text(
                "Forbidden host", "text/plain; charset=utf-8", status=403
            )
        try:
            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self._check_lan_access(path):
                return
            self._route()
        except RetraceError as exc:
            status = (
                HTTPStatus.NOT_FOUND
                if "not found" in str(exc).lower()
                else HTTPStatus.BAD_REQUEST
            )
            if self.path.startswith("/api/"):
                self._send_json({"error": str(exc)}, status=int(status))
            else:
                self._send_text(
                    str(exc), "text/plain; charset=utf-8", status=int(status)
                )
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive server boundary
            self.log_error("unhandled UI error: %r", exc)
            if self.path.startswith("/api/"):
                self._send_json({"error": "internal server error"}, status=500)
            else:
                self._send_text(
                    "Internal server error", "text/plain; charset=utf-8", status=500
                )

    def _route(self) -> None:
        path = urllib.parse.urlsplit(self.path).path

        if path in ("/", "/index.html"):
            return self._serve_index()
        if path == "/api/health":
            return self._send_json(
                {
                    "status": "ok",
                    "name": "retrace-ui",
                    "version": RETRACE_VERSION,
                    "project_name": self.server.project_root.name,
                    "read_only": True,
                }
            )
        if path == "/api/runs":
            runs = list_runs(self.server.project_root)
            return self._send_json(
                {
                    "project_name": self.server.project_root.name,
                    "retrace_version": RETRACE_VERSION,
                    "runs": [run_summary(run) for run in runs],
                }
            )

        match = _DIFF_REPORT_ROUTE.match(path)
        if match:
            left = urllib.parse.unquote(match.group(1))
            right = urllib.parse.unquote(match.group(2))
            return self._serve_diff_report(left, right)

        match = _DIFF_ROUTE.match(path)
        if match:
            left = urllib.parse.unquote(match.group(1))
            right = urllib.parse.unquote(match.group(2))
            return self._send_json(diff_runs(self.server.project_root, left, right))

        match = _LAST_GOOD_ROUTE.match(path)
        if match:
            run_id = urllib.parse.unquote(match.group(1))
            return self._send_json(last_good_context(self.server.project_root, run_id))

        match = _RUN_ROUTE.match(path)
        if match:
            run_id = urllib.parse.unquote(match.group(1))
            return self._send_json(load_run(self.server.project_root, run_id))

        match = _LOG_ROUTE.match(path)
        if match:
            run_id = urllib.parse.unquote(match.group(1))
            step_index = int(match.group(2))
            stream = match.group(3)
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            tail = query.get("tail", ["0"])[0].lower() in ("1", "true", "yes")
            return self._serve_log(run_id, step_index, stream, tail=tail)

        match = _EXPORT_ROUTE.match(path)
        if match:
            run_id = urllib.parse.unquote(match.group(1))
            return self._serve_export(run_id)

        if path.startswith("/api/"):
            return self._send_json({"error": "not found"}, status=404)
        return self._send_text("Not found", "text/plain; charset=utf-8", status=404)

    def _serve_index(self) -> None:
        try:
            template = INDEX_PATH.read_text(encoding="utf-8")
        except OSError:
            return self._send_text(
                "Retrace UI asset is missing.", "text/plain; charset=utf-8", status=500
            )
        nonce = secrets.token_urlsafe(16)
        body = template.replace("__RETRACE_NONCE__", nonce).encode("utf-8")
        self._send_bytes(
            body,
            "text/html; charset=utf-8",
            extra_headers={
                "Content-Security-Policy": (
                    "default-src 'self'; "
                    f"script-src 'self' 'nonce-{nonce}'; "
                    "style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; "
                    "connect-src 'self'; "
                    "font-src 'self'; "
                    "object-src 'none'; "
                    "base-uri 'none'; "
                    "form-action 'none'; "
                    "frame-ancestors 'none'"
                ),
                "Cross-Origin-Opener-Policy": "same-origin",
            },
        )

    def _serve_log(
        self, run_id: str, step_index: int, stream: str, tail: bool = False
    ) -> None:
        run = load_run(self.server.project_root, run_id)
        steps = run.get("steps", [])
        if step_index < 0 or step_index >= len(steps):
            raise RetraceError(f"step not found: {step_index}")
        step = steps[step_index]
        relative = step.get(f"{stream}_path")
        if not isinstance(relative, str) or not relative:
            raise RetraceError(f"{stream} log not found for step {step_index}")

        run_dir = run_directory(self.server.project_root, run).resolve()
        path = (run_dir / relative).resolve()
        try:
            path.relative_to(run_dir)
        except ValueError as exc:
            raise RetraceError("log path escapes run directory") from exc
        if not path.is_file():
            raise RetraceError(f"{stream} log file not found for step {step_index}")

        try:
            size = path.stat().st_size
            with path.open("rb") as handle:
                if tail and size > MAX_LOG_BYTES:
                    handle.seek(size - MAX_LOG_BYTES)
                data = handle.read(MAX_LOG_BYTES)
        except OSError as exc:
            raise RetraceError(f"cannot read {stream} log: {exc}") from exc

        truncated = size > len(data)
        text = data.decode("utf-8", errors="replace")
        self._send_bytes(
            text.encode("utf-8"),
            "text/plain; charset=utf-8",
            extra_headers={
                "X-Retrace-Truncated": "true" if truncated else "false",
                "X-Retrace-Size": str(size),
                "X-Retrace-Mode": "tail" if tail else "head",
            },
        )

    def _serve_export(self, run_id: str) -> None:
        run = load_run(self.server.project_root, run_id)
        try:
            with tempfile.TemporaryDirectory(prefix="retrace-ui-") as temp_dir:
                zip_path = export_run(
                    self.server.project_root,
                    run["run_id"],
                    Path(temp_dir) / f"retrace-{run['run_id']}.zip",
                )
                data = zip_path.read_bytes()
        except RetraceError:
            raise
        except OSError as exc:
            raise RetraceError(f"cannot build export: {exc}") from exc

        filename = f"retrace-{run['run_id']}.zip"
        self._send_bytes(
            data,
            "application/zip",
            extra_headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _serve_diff_report(self, left: str, right: str) -> None:
        # Lazy import: report imports this module's template constants.
        from .report import render_report

        try:
            with tempfile.TemporaryDirectory(prefix="retrace-ui-compare-") as temp_dir:
                report_path = render_report(
                    self.server.project_root,
                    left,
                    Path(temp_dir) / "compare.html",
                    compare_id=right,
                )
                data = report_path.read_bytes()
        except RetraceError:
            raise
        except OSError as exc:
            raise RetraceError(f"cannot build compare report: {exc}") from exc
        filename = f"retrace-compare-{left}-{right}.html"
        self._send_bytes(
            data,
            "text/html; charset=utf-8",
            extra_headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def _send_text(self, text: str, content_type: str, status: int = 200) -> None:
        self._send_bytes(text.encode("utf-8"), content_type, status=status)

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class RetraceHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        project_root: Path,
        quiet: bool = True,
        access_token: str | None = None,
    ) -> None:
        self.project_root = project_root.resolve()
        self.quiet = quiet
        self.access_token = access_token if access_token else None
        self._auth_lock = threading.Lock()
        # Auth failures are tracked per client address so one device on the
        # LAN cannot lock the phone link for everyone else. The number of
        # tracked addresses is capped to bound memory use.
        self._auth_failures: dict[str, deque[float]] = {}
        self._auth_blocked_until: dict[str, float] = {}
        super().__init__(server_address, RetraceUIHandler)

    @staticmethod
    def _auth_client_key(client: str | None) -> str:
        text = (client or "").strip()
        return text or "unknown"

    def _prune_auth_locked(self, now: float) -> None:
        for key in list(self._auth_failures):
            failures = self._auth_failures[key]
            while failures and now - failures[0] > AUTH_FAILURE_WINDOW_SECONDS:
                failures.popleft()
            if not failures and now >= self._auth_blocked_until.get(key, 0.0):
                self._auth_failures.pop(key, None)
                self._auth_blocked_until.pop(key, None)
        for key, until in list(self._auth_blocked_until.items()):
            if now >= until:
                self._auth_blocked_until.pop(key, None)

    def record_auth_failure(self, client: str = "unknown") -> None:
        key = self._auth_client_key(client)
        now = time.monotonic()
        with self._auth_lock:
            self._prune_auth_locked(now)
            if key not in self._auth_failures and key not in self._auth_blocked_until:
                tracked = set(self._auth_failures) | set(self._auth_blocked_until)
                if len(tracked) >= AUTH_MAX_TRACKED_CLIENTS:
                    return
                self._auth_failures[key] = deque()
            failures = self._auth_failures.setdefault(key, deque())
            while failures and now - failures[0] > AUTH_FAILURE_WINDOW_SECONDS:
                failures.popleft()
            failures.append(now)
            if len(failures) >= AUTH_FAILURE_LIMIT:
                self._auth_blocked_until[key] = now + AUTH_BLOCK_SECONDS
                failures.clear()

    def auth_blocked(self, client: str = "unknown") -> bool:
        key = self._auth_client_key(client)
        with self._auth_lock:
            return time.monotonic() < self._auth_blocked_until.get(key, 0.0)


def create_ui_server(
    project_root: Path | str,
    host: str = "127.0.0.1",
    port: int = 8765,
    quiet: bool = True,
    access_token: str | None = None,
) -> RetraceHTTPServer:
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise RetraceError(f"project directory not found: {root}")
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise RetraceError("port must be between 0 and 65535")
    if not INDEX_PATH.is_file():
        raise RetraceError(f"UI asset is missing: {INDEX_PATH}")
    # Any listener beyond loopback must require a token, even if a caller
    # forgot to pass one explicitly.
    if access_token is None and host not in ("127.0.0.1", "localhost", "::1"):
        access_token = secrets.token_urlsafe(24)
    try:
        return RetraceHTTPServer(
            (host, port), root, quiet=quiet, access_token=access_token
        )
    except OSError as exc:
        raise RetraceError(f"cannot bind {host}:{port}: {exc}") from exc


def serve_ui(
    project_root: Path | str,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    quiet: bool = True,
) -> int:
    root = Path(project_root).expanduser().resolve()
    server = create_ui_server(root, host=host, port=port, quiet=quiet)
    actual_port = server.server_address[1]

    display_host = host
    if host in ("0.0.0.0", ""):
        display_host = "127.0.0.1"
    elif host in ("::", "::0"):
        display_host = "::1"
    if ":" in display_host and not display_host.startswith("["):
        display_host = f"[{display_host}]"
    url = f"http://{display_host}:{actual_port}/"
    if server.access_token:
        url += "?token=" + urllib.parse.quote(server.access_token, safe="")

    print(f"Retrace UI: {url}")
    print(f"Project: {root}")
    print(f"Version: {RETRACE_VERSION} (read-only local trace viewer)")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            "Warning: the UI is listening beyond loopback. The printed link contains "
            "an access token; anyone with the link can read run logs until the server stops.",
            file=sys.stderr,
        )
    print("Press Ctrl+C to stop.")

    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


__all__ = [
    "ACCESS_COOKIE",
    "ACCESS_HEADER",
    "MAX_LOG_BYTES",
    "RetraceHTTPServer",
    "create_ui_server",
    "host_header_allowed",
    "serve_ui",
]
