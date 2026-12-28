"""Beginner-friendly desktop launcher for Retrace.

The Windows desktop build wraps the local CLI and viewer in a single
double-clickable executable. It starts a loopback-only control page in the
default browser, seeds a bundled demo project, can run simple tasks without
the command line, and can optionally expose the read-only viewer to a phone on
the same Wi-Fi network.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .core import RETRACE_VERSION, RetraceError, list_runs, run_manifest, run_summary
from .resources import resource_dir
from .stats import compute_stats
from .ui_server import create_ui_server, host_header_allowed

WEB_DIR = resource_dir() / "web"
DESKTOP_HTML = WEB_DIR / "desktop.html"
DEMO_SOURCE = resource_dir() / "demo"
MAX_BODY_BYTES = 1024 * 1024


def _log(message: str) -> None:
    if sys.stdout is not None:
        print(message)


def _show_fatal(message: str, dialog: bool = True) -> None:
    """Show startup errors even in the windowed Windows executable."""
    _log(message)
    if dialog and os.name == "nt" and getattr(sys, "frozen", False):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "Retrace", 0x10)
        except Exception:  # noqa: BLE001 - best-effort dialog only
            return


def default_workspace() -> Path:
    override = os.environ.get("RETRACE_HOME")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
        return base / "Retrace" / "workspace"
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "retrace-desktop" / "workspace"


def local_ipv4() -> str | None:
    """Best-effort LAN IPv4 address without sending application traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.4)
        sock.connect(("10.255.255.255", 1))
        address = sock.getsockname()[0]
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        sock.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = str(info[4][0])
            if address and not address.startswith("127."):
                return address
    except OSError:
        pass
    return None


_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)


def _safe_slug(value: str) -> str:
    slug = re.sub(r"[^\w\-]+", "-", value, flags=re.UNICODE).strip("-_")
    slug = (slug[:48] or "task").rstrip(". ")
    if slug.upper() in _WINDOWS_RESERVED_NAMES:
        slug = f"{slug}-task"
    return slug


class DesktopApp:
    """Owns the local viewer server, optional LAN server, and workspace state."""

    def __init__(self, workspace: Path | str | None = None) -> None:
        self.workspace = Path(workspace or default_workspace()).expanduser().resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.demo_project = self.workspace / "demo"
        self._ensure_demo()
        self._onboarding_dismissed = self._load_onboarding_state()
        self.current_project = self.demo_project
        self.token = secrets.token_urlsafe(24)
        self.shutdown_event = threading.Event()
        self.lan_enabled = False
        self._lock = threading.RLock()
        self._viewer = create_ui_server(
            self.current_project, host="127.0.0.1", port=0, quiet=True
        )
        self._viewer_port = int(self._viewer.server_address[1])
        self._viewer_thread = threading.Thread(
            target=self._viewer.serve_forever,
            kwargs={"poll_interval": 0.2},
            daemon=True,
            name="retrace-viewer",
        )
        self._viewer_thread.start()
        self._lan: Any = None
        self._lan_thread: threading.Thread | None = None
        self._lan_port: int | None = None

    def _onboarding_file(self) -> Path:
        return self.workspace / ".desktop-state.json"

    def _load_onboarding_state(self) -> bool:
        try:
            data = json.loads(self._onboarding_file().read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return False
        return bool(isinstance(data, dict) and data.get("onboarding_dismissed"))

    def dismiss_onboarding(self) -> None:
        with self._lock:
            self._onboarding_dismissed = True
            target = self._onboarding_file()
            temp = target.with_suffix(".json.tmp")
            try:
                temp.write_text(
                    json.dumps({"onboarding_dismissed": True}) + "\n",
                    encoding="utf-8",
                )
                os.replace(temp, target)
            except OSError as exc:
                raise RetraceError(f"无法保存新手引导状态：{exc}") from exc

    # -- demo / project lifecycle -----------------------------------------
    def _ensure_demo(self) -> None:
        runs_dir = self.demo_project / ".retrace" / "runs"
        if runs_dir.is_dir() and any(runs_dir.iterdir()):
            return
        manifest = DEMO_SOURCE / "retrace.json"
        seed_runs = DEMO_SOURCE / "seed_runs"
        if not manifest.is_file() or not seed_runs.is_dir():
            raise RetraceError(f"bundled demo project is missing: {DEMO_SOURCE}")
        self.demo_project.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, self.demo_project / "retrace.json")
        runs_dir.parent.mkdir(parents=True, exist_ok=True)
        if runs_dir.exists():
            shutil.rmtree(runs_dir)
        shutil.copytree(seed_runs, runs_dir)

    @property
    def viewer_url(self) -> str:
        return f"http://127.0.0.1:{self._viewer_port}/"

    def _lan_url(self) -> str | None:
        if not self.lan_enabled or self._lan_port is None:
            return None
        address = local_ipv4()
        if not address:
            return None
        return f"http://{address}:{self._lan_port}/"

    def set_project(self, path: Path | str) -> None:
        root = Path(path).expanduser().resolve()
        if not root.is_dir():
            raise RetraceError(f"找不到这个项目文件夹：{root}")
        with self._lock:
            self.current_project = root
            # Both servers read project_root per request; pointing them at the
            # new folder keeps existing URLs and phone links stable.
            self._viewer.project_root = root
            if self._lan is not None:
                self._lan.project_root = root

    def set_lan(self, enabled: bool) -> None:
        with self._lock:
            if enabled:
                if self._lan is None:
                    self._lan = create_ui_server(
                        self.current_project, host="0.0.0.0", port=0, quiet=True
                    )
                    self._lan_port = int(self._lan.server_address[1])
                    self._lan_thread = threading.Thread(
                        target=self._lan.serve_forever,
                        kwargs={"poll_interval": 0.2},
                        daemon=True,
                        name="retrace-lan-viewer",
                    )
                    self._lan_thread.start()
                self.lan_enabled = True
            else:
                self.lan_enabled = False
                if self._lan is not None:
                    server, thread = self._lan, self._lan_thread
                    self._lan = None
                    self._lan_thread = None
                    self._lan_port = None
                    server.shutdown()
                    server.server_close()
                    if thread is not None:
                        thread.join(timeout=2)

    def _sample_commands(self) -> list[str]:
        if os.name == "nt":
            return [
                "echo 你好，Retrace > hello.txt",
                "type hello.txt",
            ]
        return [
            "printf '你好，Retrace\\n' > hello.txt",
            "cat hello.txt",
        ]

    def state(self) -> dict[str, Any]:
        with self._lock:
            try:
                runs = list_runs(self.current_project)
                stats = compute_stats(self.current_project)
            except RetraceError:
                runs = []
                stats = None
            return {
                "version": RETRACE_VERSION,
                "is_windows": os.name == "nt",
                "workspace": str(self.workspace),
                "project": str(self.current_project),
                "project_name": self.current_project.name,
                "run_count": len(runs),
                "stats": stats,
                "viewer_url": self.viewer_url,
                "lan_enabled": self.lan_enabled,
                "lan_url": self._lan_url(),
                "sample_steps": self._sample_commands(),
                "recent_runs": [run_summary(run) for run in runs[:6]],
                "show_onboarding": not self._onboarding_dismissed,
            }

    def run_task(
        self, name: Any, commands: Any, record_logs: Any = True
    ) -> dict[str, Any]:
        if not isinstance(record_logs, bool):
            raise RetraceError("日志选项格式不正确")
        if not isinstance(name, str) or not name.strip():
            raise RetraceError("请填写任务名称")
        if len(name.strip()) > 60:
            raise RetraceError("任务名称不能超过 60 个字")
        if not isinstance(commands, list):
            raise RetraceError("步骤命令格式不正确")
        cleaned: list[str] = []
        for item in commands:
            if not isinstance(item, str):
                raise RetraceError("步骤命令必须是文本")
            command = item.strip()
            if not command:
                continue
            if len(command) > 2000:
                raise RetraceError("单条命令不能超过 2000 个字符")
            cleaned.append(command)
        if not cleaned:
            raise RetraceError("至少填写一条步骤命令")
        if len(cleaned) > 20:
            raise RetraceError("最多支持 20 个步骤")
        title = name.strip()
        project_dir = self.workspace / "projects" / _safe_slug(title)
        project_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "name": title,
            "steps": [
                {"id": f"step-{index}", "run": command}
                for index, command in enumerate(cleaned, start=1)
            ],
        }
        if not record_logs:
            manifest["record_logs"] = False
        manifest_path = project_dir / "retrace.json"
        temp_path = project_dir / ".retrace-manifest.tmp"
        temp_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temp_path, manifest_path)
        try:
            run = run_manifest(manifest_path, project_root=project_dir)
        except RetraceError as exc:
            raise RetraceError(f"运行失败：{exc}") from exc
        self.set_project(project_dir)
        steps = run.get("steps") or []
        failed_index = next(
            (
                index
                for index, step in enumerate(steps)
                if isinstance(step, dict) and step.get("status") == "failed"
            ),
            None,
        )
        return {
            "state": self.state(),
            "run": {
                "run_id": run.get("run_id"),
                "status": run.get("status"),
                "logs_recorded": run.get("logs_recorded", True),
                "failed_step": run.get("failed_step"),
                "failed_step_index": failed_index,
            },
        }

    def close(self) -> None:
        with self._lock:
            lan, lan_thread = self._lan, self._lan_thread
            self._lan = None
            self._lan_thread = None
            self._lan_port = None
            self.lan_enabled = False
            viewer, viewer_thread = self._viewer, self._viewer_thread
        for server, thread in ((lan, lan_thread), (viewer, viewer_thread)):
            if server is not None:
                server.shutdown()
                server.server_close()
            if thread is not None:
                thread.join(timeout=2)


class DesktopHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    quiet = True

    def __init__(self, address: tuple[str, int], app: DesktopApp) -> None:
        self.app = app
        super().__init__(address, DesktopHandler)


class DesktopHandler(BaseHTTPRequestHandler):
    server_version = f"RetraceDesktop/{RETRACE_VERSION}"
    sys_version = ""

    @property
    def app(self) -> DesktopApp:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        if not getattr(self.server, "quiet", True):
            super().log_message(format, *args)

    def _authorized(self) -> bool:
        supplied = self.headers.get("X-Retrace-Desktop-Token", "")
        return secrets.compare_digest(supplied, self.app.token)

    def _deny(self) -> None:
        if self.path.startswith("/api/"):
            self._send_json({"error": "未授权的请求"}, status=403)
        else:
            self._send_text("未授权访问", status=403)

    def _reject_host(self) -> bool:
        if host_header_allowed(self.headers.get("Host")):
            return False
        if self.path.startswith("/api/"):
            self._send_json({"error": "forbidden host"}, status=403)
        else:
            self._send_text("Forbidden host", status=403)
        return True

    def do_GET(self) -> None:
        if self._reject_host():
            return
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path in ("/", "/index.html"):
                return self._serve_home()
            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path == "/api/health":
                return self._send_json({"status": "ok", "version": RETRACE_VERSION})
            if path == "/api/state":
                if not self._authorized():
                    return self._deny()
                return self._send_json(self.app.state())
            if path.startswith("/api/"):
                return self._send_json({"error": "not found"}, status=404)
            return self._send_text("Not found", status=404)
        except Exception as exc:  # noqa: BLE001 - boundary handler
            self.log_error("desktop GET error: %r", exc)
            return self._send_json({"error": "本地控制台内部错误"}, status=500)

    def do_POST(self) -> None:
        if self._reject_host():
            return
        path = urllib.parse.urlsplit(self.path).path
        try:
            if not path.startswith("/api/"):
                return self._send_json({"error": "not found"}, status=404)
            if not self._authorized():
                return self._deny()
            if path == "/api/shutdown":
                self._send_json({"ok": True})
                self.app.shutdown_event.set()
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            payload = self._read_json()
            if path == "/api/dismiss-onboarding":
                self.app.dismiss_onboarding()
                return self._send_json({"ok": True, "state": self.app.state()})
            if path == "/api/open-demo":
                self.app.set_project(self.app.demo_project)
                return self._send_json({"state": self.app.state()})
            if path == "/api/open-project":
                raw = payload.get("path")
                if not isinstance(raw, str) or not raw.strip():
                    raise RetraceError("请填写项目文件夹路径")
                cleaned = raw.strip()
                if (
                    len(cleaned) >= 2
                    and cleaned[0] == cleaned[-1]
                    and cleaned[0] in ('"', "'")
                ):
                    cleaned = cleaned[1:-1].strip()
                if not cleaned:
                    raise RetraceError("请填写项目文件夹路径")
                self.app.set_project(cleaned)
                return self._send_json({"state": self.app.state()})
            if path == "/api/run-task":
                return self._send_json(
                    self.app.run_task(
                        payload.get("name"),
                        payload.get("commands"),
                        payload.get("record_logs", True),
                    )
                )
            if path == "/api/lan":
                self.app.set_lan(bool(payload.get("enabled")))
                return self._send_json({"state": self.app.state()})
            return self._send_json({"error": "not found"}, status=404)
        except RetraceError as exc:
            return self._send_json({"error": str(exc)}, status=400)
        except ValueError as exc:
            return self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:  # noqa: BLE001 - boundary handler
            self.log_error("desktop POST error: %r", exc)
            return self._send_json({"error": "本地控制台内部错误"}, status=500)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("request body is too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid JSON body") from exc
        if not isinstance(data, dict):
            raise RetraceError("JSON body must be an object")
        return data

    def _serve_home(self) -> None:
        try:
            html = DESKTOP_HTML.read_text(encoding="utf-8")
        except OSError:
            return self._send_text("Retrace desktop page is missing.", status=500)
        html = html.replace("__RETRACE_TOKEN__", self.app.token)
        self._send_bytes(
            html.encode("utf-8"),
            "text/html; charset=utf-8",
            extra_headers={
                "Content-Security-Policy": (
                    "default-src 'self'; "
                    "script-src 'self' 'unsafe-inline'; "
                    "style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; "
                    "connect-src 'self'; "
                    "font-src 'self'; "
                    "base-uri 'none'; "
                    "form-action 'none'; "
                    "frame-ancestors 'none'"
                ),
                "Cross-Origin-Opener-Policy": "same-origin",
            },
        )

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def _send_text(self, text: str, status: int = 200) -> None:
        self._send_bytes(
            text.encode("utf-8"), "text/plain; charset=utf-8", status=status
        )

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


def create_desktop_server(app: DesktopApp, port: int = 0) -> DesktopHTTPServer:
    if not DESKTOP_HTML.is_file():
        raise RetraceError(f"desktop page is missing: {DESKTOP_HTML}")
    try:
        return DesktopHTTPServer(("127.0.0.1", port), app)
    except OSError as exc:
        raise RetraceError(f"cannot bind desktop control server: {exc}") from exc


def create_desktop_app(
    workspace: Path | str | None = None, port: int = 0
) -> tuple[DesktopApp, DesktopHTTPServer]:
    app = DesktopApp(workspace)
    try:
        server = create_desktop_server(app, port)
    except BaseException:
        app.close()
        raise
    return app, server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="retrace-desktop",
        description="Retrace desktop launcher (Chinese offline-friendly home page).",
    )
    parser.add_argument(
        "--no-open", action="store_true", help="do not open the browser"
    )
    parser.add_argument("--port", type=int, default=0, help="hub port (0 = random)")
    parser.add_argument(
        "--workspace", default=None, help="override workspace directory"
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="start local services, verify demo state, then exit",
    )
    args = parser.parse_args(argv)

    try:
        app, server = create_desktop_app(args.workspace, args.port)
    except RetraceError as exc:
        _show_fatal(f"Retrace 启动失败：{exc}", dialog=not args.self_test)
        return 2

    hub_port = int(server.server_address[1])
    url = f"http://127.0.0.1:{hub_port}/"
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.2},
        daemon=True,
        name="retrace-desktop-hub",
    )
    thread.start()
    try:
        if args.self_test:
            state = app.state()
            if not state.get("viewer_url", "").startswith("http://127.0.0.1:"):
                _show_fatal("Retrace 自检失败：本地查看器没有启动", dialog=False)
                return 1
            if state.get("run_count", 0) < 3:
                _show_fatal("Retrace 自检失败：内置示例运行没有写入", dialog=False)
                return 1
            _log(
                f"Retrace desktop self-test ok: v{RETRACE_VERSION}, "
                f"{state['run_count']} demo runs, hub {url}"
            )
            return 0
        _log(f"Retrace 桌面版已启动：{url}")
        _log("关闭此窗口或按 Ctrl+C 可退出。")
        if not args.no_open:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            while not app.shutdown_event.wait(0.5):
                pass
            _log("已退出。")
            return 0
        except KeyboardInterrupt:
            _log("\n已退出。")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        app.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
