"""Beginner-friendly desktop launcher for Retrace.

The Windows desktop build wraps the local CLI and viewer in a single
double-clickable executable. It starts a loopback-only control page in the
default browser, seeds a bundled demo project, can run simple tasks without
the command line, and can optionally expose the read-only viewer to a phone on
the same Wi-Fi network.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .core import (
    MAX_IMPORT_ARCHIVE_BYTES,
    RETRACE_VERSION,
    RetraceError,
    import_run,
    list_runs,
    run_manifest,
    run_summary,
)
from .report import render_report
from .resources import resource_dir
from .schedule import build_schedule, format_schedule_text
from .stats import compute_stats, directory_size
from .ui_server import create_ui_server, host_header_allowed
from .verify import verify_run as verify_run_integrity

WEB_DIR = resource_dir() / "web"
DESKTOP_HTML = WEB_DIR / "desktop.html"
DEMO_SOURCE = resource_dir() / "demo"
MAX_BODY_BYTES = 1024 * 1024
MAX_IMPORT_BYTES = MAX_IMPORT_ARCHIVE_BYTES
RECENT_RUN_LIMIT = 50
STATE_FILE = ".desktop-state.json"
LOCK_FILE = ".desktop-instance.lock"
INSTANCE_FILE = ".desktop-instance.json"
RELEASES_URL = "https://github.com/Pomelo8023/retrace/releases/latest"
_FOLDER_PICK_LOCK = threading.Lock()


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temp, path)


def _pick_folder() -> Path | None:
    """Open the native Windows folder picker; return None when cancelled."""
    if os.name != "nt":
        raise RetraceError(
            "当前系统不支持在弹出的窗口里选择文件夹，请直接粘贴文件夹路径"
        )
    script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog\n"
        "$dialog.Description = '选择 Retrace 项目文件夹'\n"
        "$dialog.ShowNewFolderButton = $true\n"
        "if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) "
        "{ [Console]::Out.Write($dialog.SelectedPath) }"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        with _FOLDER_PICK_LOCK:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-STA",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                creationflags=creationflags,
                check=False,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RetraceError(f"打开文件夹选择器失败：{exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip().splitlines()
        message = detail[-1] if detail else "系统未允许打开文件夹选择器"
        raise RetraceError(f"打开文件夹选择器失败：{message}")
    raw = (completed.stdout or "").strip()
    if not raw:
        return None
    root = Path(raw).expanduser()
    if not root.is_dir():
        raise RetraceError(f"选择的文件夹不存在：{root}")
    return root.resolve()


class _DesktopInstanceLock:
    """Cross-platform best-effort single-instance lock for the desktop hub."""

    def __init__(self, workspace: Path | str) -> None:
        self.path = Path(workspace).expanduser().resolve() / LOCK_FILE
        self._handle: Any = None

    def acquire(self) -> bool:
        if self._handle is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")  # noqa: SIM115 - kept open while locked
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                try:
                    # Locking past EOF is valid on Windows and avoids reading a
                    # byte that another instance may already hold locked.
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    handle.close()
                    return False
            else:
                import fcntl

                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    handle.close()
                    return False
        except BaseException:
            handle.close()
            raise
        self._handle = handle
        return True

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            handle.close()


def _instance_info_path(workspace: Path) -> Path:
    return workspace / INSTANCE_FILE


def _read_instance_url(workspace: Path) -> str | None:
    data = _read_json_object(_instance_info_path(workspace))
    url = data.get("url")
    if isinstance(url, str) and url.startswith("http://127.0.0.1:"):
        return url
    return None


def _existing_instance_url(workspace: Path) -> str | None:
    for attempt in range(20):
        url = _read_instance_url(workspace)
        if url:
            return url
        if attempt < 19:
            time.sleep(0.15)
    return None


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


def _ipv4_kind(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "other"
    if ip.is_link_local:
        return "link_local"
    if ip.is_private:
        return "lan"
    return "other"


def local_ipv4_candidates() -> list[str]:
    """Best-effort list of usable local IPv4 addresses, best candidate first.

    Uses only local socket metadata (no packets are sent to the internet).
    Virtual adapters (VPN/Docker) may also appear, so the desktop UI lets the
    user pick a different address when more than one is available.
    """
    found: list[str] = []

    def add(raw: Any) -> None:
        if not isinstance(raw, str):
            return
        text = raw.strip()
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            return
        if ip.version != 4 or ip.is_loopback or ip.is_unspecified or ip.is_multicast:
            return
        if text not in found:
            found.append(text)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.4)
        sock.connect(("10.255.255.255", 1))
        add(sock.getsockname()[0])
    except OSError:
        pass
    finally:
        sock.close()

    hosts: list[str] = []
    for host in (socket.gethostname(), socket.getfqdn()):
        if host and host not in hosts:
            hosts.append(host)
    for host in hosts:
        try:
            for info in socket.getaddrinfo(host, None, socket.AF_INET):
                add(str(info[4][0]))
        except OSError:
            pass
        try:
            for addr in socket.gethostbyname_ex(host)[2]:
                add(addr)
        except OSError:
            pass

    def sort_key(addr: str) -> int:
        kind = _ipv4_kind(addr)
        if kind == "lan":
            return 0
        if kind == "other":
            return 1
        return 2

    return sorted(found, key=sort_key)


def local_ipv4() -> str | None:
    """Return the preferred local IPv4 address (kept for compatibility)."""
    candidates = local_ipv4_candidates()
    return candidates[0] if candidates else None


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
        self._state_data = self._load_state()
        self._storage_cache: tuple[Path, int, float] | None = None
        self._onboarding_dismissed = bool(self._state_data.get("onboarding_dismissed"))
        self.current_project = self._initial_project(
            self._state_data.get("last_project")
        )
        self.token = secrets.token_urlsafe(24)
        self.shutdown_event = threading.Event()
        self.lan_enabled = False
        self._lock = threading.RLock()
        self._task_lock = threading.Lock()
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
        self._lan_token: str | None = None
        self._lan_address: str | None = None
        self._lan_candidates_cache: tuple[float, list[str]] | None = None

    def _state_file(self) -> Path:
        return self.workspace / STATE_FILE

    def _load_state(self) -> dict[str, Any]:
        data = _read_json_object(self._state_file())
        last_project = data.get("last_project")
        return {
            "onboarding_dismissed": bool(data.get("onboarding_dismissed")),
            "last_project": last_project if isinstance(last_project, str) else "",
        }

    def _save_state(self) -> None:
        _write_json_atomic(
            self._state_file(),
            {
                "onboarding_dismissed": self._onboarding_dismissed,
                "last_project": self._state_data.get("last_project", ""),
            },
        )

    def _initial_project(self, last_project: Any) -> Path:
        if isinstance(last_project, str) and last_project.strip():
            candidate = Path(last_project).expanduser()
            try:
                candidate = candidate.resolve()
            except OSError:
                return self.demo_project
            if candidate.is_dir() and (
                (candidate / "retrace.json").is_file()
                or (candidate / ".retrace" / "runs").is_dir()
            ):
                return candidate
        return self.demo_project

    def dismiss_onboarding(self) -> None:
        with self._lock:
            self._onboarding_dismissed = True
            try:
                self._save_state()
            except OSError as exc:
                raise RetraceError(f"无法保存新手引导状态：{exc}") from exc

    # -- demo / project lifecycle -----------------------------------------
    def _ensure_demo(self) -> None:
        runs_dir = self.demo_project / ".retrace" / "runs"
        if not runs_dir.is_symlink() and runs_dir.is_dir() and any(runs_dir.iterdir()):
            return
        manifest = DEMO_SOURCE / "retrace.json"
        seed_runs = DEMO_SOURCE / "seed_runs"
        if not manifest.is_file() or not seed_runs.is_dir():
            raise RetraceError(f"bundled demo project is missing: {DEMO_SOURCE}")
        self.demo_project.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest, self.demo_project / "retrace.json")
        runs_dir.parent.mkdir(parents=True, exist_ok=True)
        if runs_dir.is_symlink() or (runs_dir.exists() and not runs_dir.is_dir()):
            runs_dir.unlink()
        elif runs_dir.exists():
            shutil.rmtree(runs_dir)
        shutil.copytree(seed_runs, runs_dir)

    @property
    def viewer_url(self) -> str:
        return f"http://127.0.0.1:{self._viewer_port}/"

    def _lan_candidates(self) -> list[str]:
        now = time.monotonic()
        cached = self._lan_candidates_cache
        if cached and now - cached[0] < 5.0:
            return list(cached[1])
        values = local_ipv4_candidates()
        self._lan_candidates_cache = (now, values)
        return list(values)

    def _lan_urls(self) -> list[dict[str, Any]]:
        if not self.lan_enabled or self._lan_port is None or not self._lan_token:
            return []
        addresses = self._lan_candidates()
        if not addresses:
            return []
        selected = self._lan_address if self._lan_address in addresses else addresses[0]
        ordered = [selected, *[addr for addr in addresses if addr != selected]]
        token = urllib.parse.quote(self._lan_token, safe="")
        return [
            {
                "url": f"http://{address}:{self._lan_port}/?token={token}",
                "address": address,
                "kind": _ipv4_kind(address),
                "selected": address == selected,
            }
            for address in ordered
        ]

    def _lan_url(self) -> str | None:
        urls = self._lan_urls()
        return urls[0]["url"] if urls else None

    def _storage_bytes(self, root: Path) -> int:
        now = time.monotonic()
        cached = self._storage_cache
        if cached and cached[0] == root and now - cached[2] < 60:
            return cached[1]
        size = directory_size(root / ".retrace")
        self._storage_cache = (root, size, now)
        return size

    def _invalidate_storage_cache(self) -> None:
        self._storage_cache = None

    def set_project(self, path: Path | str) -> None:
        root = Path(path).expanduser().resolve()
        if not root.is_dir():
            raise RetraceError(f"找不到这个项目文件夹：{root}")
        with self._lock:
            self.current_project = root
            self._invalidate_storage_cache()
            # Both servers read project_root per request; pointing them at the
            # new folder keeps existing URLs and phone links stable.
            self._viewer.project_root = root
            if self._lan is not None:
                self._lan.project_root = root
            self._state_data["last_project"] = str(root)
            try:
                self._save_state()
            except OSError:
                # A read-only workspace should not block viewing an existing project.
                pass

    def set_lan(self, enabled: bool, address: str | None = None) -> None:
        with self._lock:
            if enabled:
                if address is None:
                    # Refresh the adapter list when the user re-opens phone
                    # access, so a just-connected Wi-Fi network is visible.
                    self._lan_candidates_cache = None
                candidates = self._lan_candidates()
                if address is not None:
                    if not isinstance(address, str) or address not in candidates:
                        raise RetraceError(
                            "找不到这个局域网地址，请刷新手机访问卡片后重试"
                        )
                    self._lan_address = address
                elif (
                    self._lan_address is not None
                    and self._lan_address not in candidates
                ):
                    self._lan_address = None
                if self._lan is None:
                    token = secrets.token_urlsafe(24)
                    self._lan = create_ui_server(
                        self.current_project,
                        host="0.0.0.0",
                        port=0,
                        quiet=True,
                        access_token=token,
                    )
                    self._lan_token = token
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
                self._lan_address = None
                if self._lan is not None:
                    server, thread = self._lan, self._lan_thread
                    self._lan = None
                    self._lan_thread = None
                    self._lan_port = None
                    self._lan_token = None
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
                stats = compute_stats(
                    self.current_project,
                    runs=runs,
                    storage_bytes=self._storage_bytes(self.current_project),
                )
            except (RetraceError, OSError, ValueError, TypeError):
                runs = []
                stats = None
            recent_runs = [run_summary(run) for run in runs[:RECENT_RUN_LIMIT]]
            lan_urls = self._lan_urls()
            return {
                "version": RETRACE_VERSION,
                "is_windows": os.name == "nt",
                "can_pick_folder": os.name == "nt",
                "releases_url": RELEASES_URL,
                "workspace": str(self.workspace),
                "project": str(self.current_project),
                "project_name": self.current_project.name,
                "run_count": len(runs),
                "stats": stats,
                "viewer_url": self.viewer_url,
                "lan_enabled": self.lan_enabled,
                "lan_url": lan_urls[0]["url"] if lan_urls else None,
                "lan_urls": lan_urls,
                "lan_address": lan_urls[0]["address"] if lan_urls else None,
                "sample_steps": self._sample_commands(),
                "recent_runs": recent_runs,
                "recent_limit": RECENT_RUN_LIMIT,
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
        projects_root = self.workspace / "projects"
        project_dir = projects_root / _safe_slug(title)
        if project_dir.is_symlink():
            raise RetraceError("任务目录是一个符号链接，已拒绝写入")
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
        with self._task_lock:
            try:
                project_dir.mkdir(parents=True, exist_ok=True)
                if project_dir.is_symlink() or temp_path.is_symlink():
                    raise OSError("refusing to write through a symbolic link")
                temp_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                os.replace(temp_path, manifest_path)
            except OSError as exc:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise RetraceError(f"保存任务配置失败：{exc}") from exc
            try:
                run = run_manifest(manifest_path, project_root=project_dir)
            except RetraceError as exc:
                raise RetraceError(f"运行失败：{exc}") from exc
            self.set_project(project_dir)
            self._invalidate_storage_cache()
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

    def import_bundle(self, data: bytes) -> dict[str, Any]:
        """Import an uploaded run zip into the currently open project."""
        if not data:
            raise RetraceError("运行包是空的")
        if len(data) > MAX_IMPORT_BYTES:
            raise RetraceError("运行包不能超过 64 MB")
        try:
            temp_dir = Path(
                tempfile.mkdtemp(prefix="retrace-upload-", dir=self.workspace)
            )
        except OSError as exc:
            raise RetraceError(f"导入失败：{exc}") from exc
        try:
            archive = temp_dir / "upload.zip"
            archive.write_bytes(data)
            with self._lock:
                run = import_run(self.current_project, archive)
                self._invalidate_storage_cache()
            return {"state": self.state(), "run": run_summary(run)}
        except RetraceError as exc:
            message = str(exc).lower()
            if "already exists" in message:
                friendly = "这个运行包已经导入过了（同一运行 ID 已存在）"
            elif "not a valid zip" in message or "archive is empty" in message:
                friendly = "这不是有效的运行包（请选择 Retrace 导出的 .zip 文件）"
            elif "too large" in message or "expands beyond" in message:
                friendly = "运行包太大了（压缩包不能超过 64 MB，解压后不能超过 256 MB）"
            elif "too many files" in message:
                friendly = "运行包里的文件太多了（最多 2000 个）"
            elif any(
                key in message
                for key in (
                    "unsafe path",
                    "absolute path",
                    "path traversal",
                    "symbolic link",
                    "symbolic-link",
                    "encrypted",
                    "duplicate file",
                )
            ):
                friendly = "运行包包含不安全的路径或文件，已拒绝导入"
            elif any(
                key in message
                for key in (
                    "top-level",
                    "missing a run directory",
                    "missing run.json",
                    "invalid run id",
                    "outside the run directory",
                    "run id mismatch",
                )
            ):
                friendly = "运行包结构不正确，请确认是用 Retrace 导出的运行包"
            elif any(
                key in message
                for key in (
                    "run.json is invalid",
                    "invalid run",
                    "run record",
                )
            ):
                friendly = "运行包里的运行记录格式不正确或已损坏，无法导入"
            else:
                friendly = f"导入失败：{exc}"
            raise RetraceError(friendly) from exc
        except OSError as exc:
            raise RetraceError(f"导入失败：{exc}") from exc
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def schedule_task(self, at: Any, notify: Any = "") -> dict[str, Any]:
        """Generate cron/schtasks commands for the current project manifest."""
        if not isinstance(at, str) or not at.strip():
            raise RetraceError("请填写每天运行时间，例如 03:00")
        if notify is None:
            notify = ""
        if not isinstance(notify, str):
            raise RetraceError("通知地址必须是文本")
        notify_text = notify.strip()
        if len(notify_text) > 2048:
            raise RetraceError("通知地址过长")
        with self._lock:
            manifest_path = self.current_project / "retrace.json"
            if manifest_path.is_symlink() or not manifest_path.is_file():
                raise RetraceError(
                    "当前项目没有 retrace.json；请先运行一次任务，或打开包含 retrace.json 的项目。"
                )
            try:
                payload = build_schedule(
                    manifest_path,
                    at=at.strip(),
                    notify=[notify_text] if notify_text else [],
                )
            except RetraceError as exc:
                raise RetraceError(f"生成计划任务失败：{exc}") from exc
        return {"schedule": payload, "text": format_schedule_text(payload)}

    def verify_run(self, run_id: Any) -> dict[str, Any]:
        """Check one run's recorded hashes, logs and content seal."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise RetraceError("请选择要校验的运行记录")
        run_id = run_id.strip()
        with self._lock:
            try:
                return verify_run_integrity(self.current_project, run_id)
            except RetraceError as exc:
                message = str(exc).lower()
                if "not found" in message or "no such run" in message:
                    raise RetraceError(
                        "找不到这次运行记录，可能已被删除；请刷新后重试"
                    ) from exc
                if "invalid" in message or "run id" in message:
                    raise RetraceError("运行记录编号不正确，请刷新后重试") from exc
                raise RetraceError(f"校验失败：{exc}") from exc

    def build_report(self, run_id: Any, compare_id: Any = None) -> tuple[str, bytes]:
        """Render a single-run or two-run offline HTML report and return it."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise RetraceError("请指定要导出的运行记录")
        run_id = run_id.strip()
        compare: str | None = None
        if compare_id is not None and compare_id != "":
            if not isinstance(compare_id, str) or not compare_id.strip():
                raise RetraceError("请选择两次不同的运行记录进行对比")
            compare = compare_id.strip()
            if compare == run_id:
                raise RetraceError("请选择两次不同的运行记录进行对比")
        temp_dir: Path | None = None
        try:
            temp_dir = Path(
                tempfile.mkdtemp(prefix="retrace-report-", dir=self.workspace)
            )
            output = temp_dir / "report.html"
            with self._lock:
                report_path = render_report(
                    self.current_project, run_id, output, compare_id=compare
                )
            data = report_path.read_bytes()
        except RetraceError as exc:
            message = str(exc).lower()
            if compare and "different runs" in message:
                friendly = "请选择两次不同的运行记录进行对比"
            elif "not found" in message or "no such run" in message:
                friendly = "找不到这次运行记录，可能已被删除；请刷新后重试"
            elif "invalid" in message or "run id" in message:
                friendly = "运行记录编号不正确，请刷新后重试"
            else:
                friendly = f"生成报告失败：{exc}"
            raise RetraceError(friendly) from exc
        except OSError as exc:
            raise RetraceError(f"生成报告失败：{exc}") from exc
        finally:
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)
        if compare:
            filename = f"retrace-compare-{run_id}-{compare}.html"
        else:
            filename = f"retrace-report-{run_id}.html"
        return filename, data

    def close(self) -> None:
        with self._lock:
            lan, lan_thread = self._lan, self._lan_thread
            self._lan = None
            self._lan_thread = None
            self._lan_port = None
            self._lan_token = None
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
            if path == "/api/report":
                if not self._authorized():
                    return self._deny()
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                filename, data = self.app.build_report(
                    query.get("run", [""])[0],
                    query.get("compare", [""])[0] or None,
                )
                return self._send_bytes(
                    data,
                    "text/html; charset=utf-8",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="{filename}"',
                    },
                )
            if path.startswith("/api/"):
                return self._send_json({"error": "not found"}, status=404)
            return self._send_text("Not found", status=404)
        except RetraceError as exc:
            return self._send_json({"error": str(exc)}, status=400)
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
            if path == "/api/import":
                return self._send_json(self.app.import_bundle(self._read_bytes()))
            payload = self._read_json()
            if path == "/api/dismiss-onboarding":
                self.app.dismiss_onboarding()
                return self._send_json({"ok": True, "state": self.app.state()})
            if path == "/api/open-demo":
                self.app.set_project(self.app.demo_project)
                return self._send_json({"state": self.app.state()})
            if path == "/api/pick-folder":
                selected = _pick_folder()
                if selected is None:
                    return self._send_json({"ok": True, "cancelled": True})
                return self._send_json(
                    {"ok": True, "cancelled": False, "path": str(selected)}
                )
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
            if path == "/api/verify":
                return self._send_json(self.app.verify_run(payload.get("run")))
            if path == "/api/run-task":
                return self._send_json(
                    self.app.run_task(
                        payload.get("name"),
                        payload.get("commands"),
                        payload.get("record_logs", True),
                    )
                )
            if path == "/api/schedule":
                return self._send_json(
                    self.app.schedule_task(payload.get("at"), payload.get("notify"))
                )
            if path == "/api/lan":
                enabled = payload.get("enabled")
                if not isinstance(enabled, bool):
                    raise ValueError("手机访问开关必须是布尔值")
                address = payload.get("address")
                if address is not None and not isinstance(address, str):
                    raise ValueError("局域网地址格式不正确")
                self.app.set_lan(enabled, address=address if enabled else None)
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
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("invalid JSON body") from exc
        if not isinstance(data, dict):
            raise RetraceError("JSON body must be an object")
        return data

    def _read_bytes(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError as exc:
            raise RetraceError("请求格式不正确") from exc
        if length <= 0:
            raise RetraceError("运行包是空的")
        if length > MAX_IMPORT_BYTES:
            raise RetraceError("运行包不能超过 64 MB")
        data = self.rfile.read(length)
        if len(data) != length:
            raise RetraceError("上传未完成，请重试")
        return data

    def _serve_home(self) -> None:
        try:
            html = DESKTOP_HTML.read_text(encoding="utf-8")
        except OSError:
            return self._send_text("Retrace desktop page is missing.", status=500)
        nonce = secrets.token_urlsafe(16)
        html = html.replace("__RETRACE_NONCE__", nonce)
        html = html.replace("__RETRACE_TOKEN__", self.app.token)
        self._send_bytes(
            html.encode("utf-8"),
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
    workspace = (
        Path(args.workspace).expanduser() if args.workspace else default_workspace()
    )
    lock: _DesktopInstanceLock | None = None
    instance_written = False
    if not args.self_test:
        lock = _DesktopInstanceLock(workspace)
        try:
            acquired = lock.acquire()
        except OSError as exc:
            _show_fatal(
                f"Retrace 启动失败：无法创建工作目录锁：{exc}",
                dialog=not args.self_test,
            )
            return 2
        if not acquired:
            existing = _existing_instance_url(workspace)
            if existing:
                _log(f"Retrace 桌面版已经在运行：{existing}")
                if not args.no_open:
                    webbrowser.open(existing)
            else:
                _log("Retrace 桌面版已经在运行，请查看已打开的页面。")
            return 0
        try:
            _instance_info_path(workspace).unlink()
        except OSError:
            pass

    try:
        app, server = create_desktop_app(workspace, args.port)
    except (RetraceError, OSError) as exc:
        if lock is not None:
            lock.release()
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
    if lock is not None:
        try:
            _write_json_atomic(
                _instance_info_path(workspace),
                {"url": url, "pid": os.getpid()},
            )
            instance_written = True
        except OSError:
            pass
    try:
        if args.self_test:
            state = app.state()
            try:
                demo_runs = len(list_runs(app.demo_project))
            except RetraceError:
                demo_runs = 0
            if not state.get("viewer_url", "").startswith("http://127.0.0.1:"):
                _show_fatal("Retrace 自检失败：本地查看器没有启动", dialog=False)
                return 1
            if demo_runs < 3:
                _show_fatal("Retrace 自检失败：内置示例运行没有写入", dialog=False)
                return 1
            _log(
                f"Retrace desktop self-test ok: v{RETRACE_VERSION}, "
                f"{demo_runs} demo runs, hub {url}"
            )
            return 0
        _log(f"Retrace 桌面版已启动：{url}")
        _log("请用页面右上角「退出桌面版」结束，或按 Ctrl+C。")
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
        if instance_written:
            try:
                _instance_info_path(workspace).unlink()
            except OSError:
                pass
        if lock is not None:
            lock.release()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
