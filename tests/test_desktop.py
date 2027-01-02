"""Tests for the beginner-friendly desktop hub."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from retrace.core import RetraceError
from retrace.desktop import (
    DesktopApp,
    _DesktopInstanceLock,
    _instance_info_path,
    _read_instance_url,
    _write_json_atomic,
    create_desktop_server,
    local_ipv4_candidates,
)


class DesktopHubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name) / "workspace"
        self.app = DesktopApp(self.workspace)
        self.server = create_desktop_server(self.app, 0)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.app.close()
        self.temp.cleanup()

    def _get(self, path: str, token: str | None = None):
        headers = {"X-Retrace-Desktop-Token": token} if token else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        return urllib.request.urlopen(request, timeout=10)

    def _post(self, path: str, payload: dict, token: str | None = None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Retrace-Desktop-Token"] = token
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        return urllib.request.urlopen(request, timeout=15)

    def test_demo_seeded_and_state_ready(self) -> None:
        state = self.app.state()
        self.assertEqual(state["project_name"], "demo")
        self.assertEqual(state["run_count"], 3)
        self.assertTrue(state["viewer_url"].startswith("http://127.0.0.1:"))
        self.assertEqual(state["version"], __import__("retrace").__version__)
        self.assertEqual(len(state["recent_runs"]), 3)
        self.assertIn("run_id", state["recent_runs"][0])
        self.assertIn("status", state["recent_runs"][0])
        self.assertEqual(state["stats"]["total_runs"], 3)
        self.assertEqual(state["stats"]["by_status"]["passed"], 2)
        self.assertEqual(state["stats"]["by_status"]["failed"], 1)
        self.assertEqual(state["stats"]["pass_rate"], 66.7)
        self.assertEqual(state["stats"]["failed_steps"][0]["step"], "validate")
        with self._get("/api/state", self.app.token) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["run_count"], 3)

    def test_desktop_schedule_endpoint_generates_commands(self) -> None:
        with self._post(
            "/api/schedule",
            {"at": "03:15", "notify": "https://example.com/hook"},
            self.app.token,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["schedule"]["at"], "03:15")
        self.assertIn("crontab -e", payload["text"])
        self.assertIn("--notify https://example.com/hook", payload["text"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/schedule", {"at": "25:00"}, self.app.token)
        self.assertEqual(ctx.exception.code, 400)

    def test_home_page_is_chinese_and_token_guarded(self) -> None:
        with self._get("/") as response:
            html = response.read().decode("utf-8")
        self.assertIn("本地运行记录器", html)
        self.assertIn('id="lanAddress"', html)
        self.assertIn('id="lanPick"', html)
        self.assertIn(self.app.token, html)
        self.assertIn("选择文件夹并打开", html)
        self.assertIn("检查新版本", html)
        self.assertIn("刷新最近的运行", html)
        self.assertIn('id="scheduleTask"', html)
        self.assertIn("定时运行与失败提醒", html)
        self.assertEqual(html.count('id="taskCommands"'), 1)
        self.assertEqual(self.app.state()["can_pick_folder"], os.name == "nt")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/api/state")
        self.assertEqual(ctx.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/run-task", {"name": "x", "commands": ["echo hi"]})
        self.assertEqual(ctx.exception.code, 403)

    def test_run_task_without_cli_opens_project(self) -> None:
        command = f'"{sys.executable}" -c "print(42)"'
        with self._post(
            "/api/run-task",
            {"name": "第一次试跑", "commands": ["echo hello", command]},
            self.app.token,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["run"]["status"], "passed")
        self.assertIsNone(payload["run"]["failed_step_index"])
        self.assertEqual(payload["state"]["run_count"], 1)
        self.assertEqual(payload["state"]["project_name"], "第一次试跑")
        self.assertEqual(
            payload["state"]["recent_runs"][0]["run_id"], payload["run"]["run_id"]
        )
        with urllib.request.urlopen(
            payload["state"]["viewer_url"] + "api/runs", timeout=10
        ) as response:
            runs = json.loads(response.read().decode("utf-8"))
        self.assertEqual(len(runs["runs"]), 1)

    def test_windows_reserved_task_names_are_sanitized(self) -> None:
        for name in ("CON", "nul", "COM1", "LPT9"):
            payload = self.app.run_task(name, ["echo ok"])
            project = Path(payload["state"]["project"])
            self.assertNotEqual(project.name.upper(), name.upper())
            self.assertTrue(project.name.endswith("-task"))
            self.assertTrue(project.is_dir())

    def test_onboarding_dismissal_persists_across_restart(self) -> None:
        self.assertTrue(self.app.state()["show_onboarding"])
        with self._post("/api/dismiss-onboarding", {}, self.app.token) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["state"]["show_onboarding"])
        restarted = DesktopApp(self.workspace)
        try:
            self.assertFalse(restarted.state()["show_onboarding"])
        finally:
            restarted.close()

    def test_last_project_persists_and_missing_project_falls_back(self) -> None:
        project = Path(self.temp.name) / "项目甲"
        project.mkdir()
        (project / "retrace.json").write_text(
            '{"name":"项目甲","steps":[]}', encoding="utf-8"
        )
        with self._post(
            "/api/open-project", {"path": str(project)}, self.app.token
        ) as response:
            state = json.loads(response.read().decode("utf-8"))["state"]
        self.assertEqual(Path(state["project"]), project.resolve())
        restarted = DesktopApp(self.workspace)
        try:
            self.assertEqual(Path(restarted.state()["project"]), project.resolve())
        finally:
            restarted.close()
        (project / "retrace.json").unlink()
        restarted = DesktopApp(self.workspace)
        try:
            self.assertEqual(restarted.state()["project_name"], "demo")
            self.assertEqual(restarted.state()["run_count"], 3)
        finally:
            restarted.close()

    def test_pick_folder_endpoint_success_and_cancel(self) -> None:
        project = Path(self.temp.name) / "选中的项目"
        project.mkdir()
        with (
            mock.patch("retrace.desktop._pick_folder", return_value=project.resolve()),
            self._post("/api/pick-folder", {}, self.app.token) as response,
        ):
            payload = json.loads(response.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cancelled"])
        self.assertEqual(Path(payload["path"]), project.resolve())
        with (
            mock.patch("retrace.desktop._pick_folder", return_value=None),
            self._post("/api/pick-folder", {}, self.app.token) as response,
        ):
            payload = json.loads(response.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["cancelled"])
        if os.name != "nt":
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._post("/api/pick-folder", {}, self.app.token)
            self.assertEqual(ctx.exception.code, 400)

    def test_instance_info_round_trip(self) -> None:
        target = _instance_info_path(self.workspace)
        _write_json_atomic(target, {"url": "http://127.0.0.1:4567/", "pid": 1})
        self.assertEqual(_read_instance_url(self.workspace), "http://127.0.0.1:4567/")
        _write_json_atomic(target, {"url": "http://evil.example/"})
        self.assertIsNone(_read_instance_url(self.workspace))

    def test_run_task_privacy_mode_omits_logs(self) -> None:
        with self._post(
            "/api/run-task",
            {
                "name": "隐私任务",
                "commands": ["echo SECRET"],
                "record_logs": False,
            },
            self.app.token,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["run"]["status"], "passed")
        self.assertIs(payload["run"]["logs_recorded"], False)
        run_id = payload["run"]["run_id"]
        project_dir = self.workspace / "projects" / "隐私任务"
        run_dir = project_dir / ".retrace" / "runs" / run_id
        step = json.loads(
            next((run_dir / "steps").glob("*/meta.json")).read_text(encoding="utf-8")
        )
        self.assertIs(step["logs_recorded"], False)
        self.assertEqual((run_dir / step["stdout_path"]).read_bytes(), b"")

    def test_run_task_rejects_long_names_and_empty_commands(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post(
                "/api/run-task",
                {"name": "长" * 61, "commands": ["echo ok"]},
                self.app.token,
            )
        self.assertEqual(ctx.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post(
                "/api/run-task",
                {"name": "空命令", "commands": ["  ", ""]},
                self.app.token,
            )
        self.assertEqual(ctx.exception.code, 400)

    def test_failed_step_is_reported_and_can_be_retried(self) -> None:
        failing = [
            "echo first",
            f'"{sys.executable}" -c "import sys; sys.exit(3)"',
        ]
        failed = self.app.run_task("失败重试任务", failing)
        self.assertEqual(failed["run"]["status"], "failed")
        self.assertEqual(failed["run"]["failed_step"], "step-2")
        self.assertEqual(failed["run"]["failed_step_index"], 1)
        self.assertEqual(failed["state"]["recent_runs"][0]["failed_step"], "step-2")
        fixed = self.app.run_task(
            "失败重试任务",
            ["echo first", f'"{sys.executable}" -c "print(42)"'],
        )
        self.assertEqual(fixed["run"]["status"], "passed")
        self.assertEqual(fixed["state"]["run_count"], 2)
        self.assertNotEqual(fixed["run"]["run_id"], failed["run"]["run_id"])
        self.assertEqual(fixed["state"]["recent_runs"][0]["status"], "passed")

    def test_state_caps_recent_runs_at_limit(self) -> None:
        fake_runs = [{"run_id": f"run-{index}"} for index in range(60)]
        with (
            mock.patch("retrace.desktop.list_runs", return_value=fake_runs),
            mock.patch(
                "retrace.desktop.run_summary", side_effect=lambda run: dict(run)
            ),
        ):
            state = self.app.state()
        self.assertEqual(state["recent_limit"], 50)
        self.assertEqual(len(state["recent_runs"]), 50)
        self.assertEqual(state["recent_runs"][0]["run_id"], "run-0")
        self.assertEqual(state["recent_runs"][-1]["run_id"], "run-49")

    def test_desktop_export_report_single_compare_and_errors(self) -> None:
        runs = self.app.state()["recent_runs"]
        left_id = runs[0]["run_id"]
        right_id = runs[1]["run_id"]

        with self._get(f"/api/report?run={left_id}", token=self.app.token) as resp:
            body = resp.read().decode("utf-8")
            self.assertIn("text/html", resp.headers.get("Content-Type", ""))
            self.assertIn(
                f"retrace-report-{left_id}.html",
                resp.headers.get("Content-Disposition", ""),
            )
        self.assertIn(left_id, body)
        self.assertNotIn('"diffPair"', body)

        compare_url = f"/api/report?run={left_id}&compare={right_id}"
        with self._get(compare_url, token=self.app.token) as resp:
            compare_body = resp.read().decode("utf-8")
            self.assertIn(
                f"retrace-compare-{left_id}-{right_id}.html",
                resp.headers.get("Content-Disposition", ""),
            )
        self.assertIn(f'"diffPair":["{left_id}","{right_id}"]', compare_body)

        with self.assertRaises(urllib.error.HTTPError) as denied:
            self._get(f"/api/report?run={left_id}")
        self.assertEqual(denied.exception.code, 403)

        with self.assertRaises(urllib.error.HTTPError) as same:
            self._get(
                f"/api/report?run={left_id}&compare={left_id}", token=self.app.token
            )
        self.assertEqual(same.exception.code, 400)
        self.assertIn("两次不同", same.exception.read().decode("utf-8"))

        with self.assertRaises(urllib.error.HTTPError) as missing:
            self._get("/api/report?run=no-such-run", token=self.app.token)
        self.assertEqual(missing.exception.code, 400)
        self.assertIn("找不到", missing.exception.read().decode("utf-8"))

    def test_desktop_rejects_untrusted_host_header(self) -> None:
        request = urllib.request.Request(
            self.base + "/",
            headers={"Host": "evil.example"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 403)
        request = urllib.request.Request(
            self.base + "/api/state",
            headers={
                "Host": "evil.example",
                "X-Retrace-Desktop-Token": self.app.token,
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 403)

    def test_corrupt_run_file_does_not_hide_other_runs(self) -> None:
        bad_dir = self.workspace / "demo" / ".retrace" / "runs" / "20260101T000000Z-bad"
        bad_dir.mkdir(parents=True)
        (bad_dir / "run.json").write_text("{ broken", encoding="utf-8")
        state = self.app.state()
        self.assertEqual(state["run_count"], 3)
        self.assertEqual(len(state["recent_runs"]), 3)
        with urllib.request.urlopen(
            state["viewer_url"] + "api/runs", timeout=10
        ) as response:
            runs = json.loads(response.read().decode("utf-8"))["runs"]
        self.assertEqual(len(runs), 3)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(
                state["viewer_url"] + "api/runs/20260101T000000Z-bad", timeout=10
            )
        self.assertIn(ctx.exception.code, (400, 404))

    def test_open_project_accepts_chinese_path_and_reopen(self) -> None:
        project = Path(self.temp.name) / "中文 项目"
        project.mkdir()
        before = self.app.state()["viewer_url"]
        for pasted in (str(project), f'"{project}"', f"'{project}'"):
            with self._post(
                "/api/open-project", {"path": pasted}, self.app.token
            ) as response:
                state = json.loads(response.read().decode("utf-8"))["state"]
            self.assertEqual(Path(state["project"]), project.resolve())
            self.assertEqual(state["run_count"], 0)
            self.assertEqual(state["viewer_url"], before)

    def test_run_task_validation_and_lan_toggle(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/run-task", {"name": "", "commands": []}, self.app.token)
        self.assertEqual(ctx.exception.code, 400)
        with self._post("/api/lan", {"enabled": True}, self.app.token) as response:
            state = json.loads(response.read().decode("utf-8"))["state"]
        self.assertTrue(state["lan_enabled"])
        with self._post("/api/lan", {"enabled": False}, self.app.token) as response:
            state = json.loads(response.read().decode("utf-8"))["state"]
        self.assertFalse(state["lan_enabled"])
        self.assertIsNone(state["lan_url"])

    def test_lan_toggle_rejects_non_boolean_and_huge_json_values(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/lan", {"enabled": "false"}, self.app.token)
        self.assertEqual(ctx.exception.code, 400)
        self.assertFalse(self.app.state()["lan_enabled"])

        request = urllib.request.Request(
            self.base + "/api/run-task",
            data=b'{"name":"x","commands":[' + b"9" * 5000 + b"]}",
            headers={
                "Content-Type": "application/json",
                "X-Retrace-Desktop-Token": self.app.token,
            },
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(ctx.exception.code, 400)

    def test_run_task_refuses_symlinked_project_and_temp_manifest(self) -> None:
        projects = self.workspace / "projects"
        projects.mkdir(parents=True, exist_ok=True)
        outside = self.workspace.parent / "outside-task"
        outside.mkdir()
        try:
            os.symlink(outside, projects / "linked-task", target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation is not permitted on this platform")
        with self.assertRaises(RetraceError):
            self.app.run_task("linked task", ["echo hi"])
        self.assertFalse((outside / "retrace.json").exists())

        project_dir = projects / "temp-link-task"
        project_dir.mkdir()
        victim = self.workspace.parent / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        try:
            os.symlink(victim, project_dir / ".retrace-manifest.tmp")
        except OSError:
            self.skipTest("symlink creation is not permitted on this platform")
        with self.assertRaises(RetraceError):
            self.app.run_task("temp link task", ["echo hi"])
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep")

    def test_lan_token_redirect_sets_cookie(self) -> None:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        with self._post("/api/lan", {"enabled": True}, self.app.token) as response:
            state = json.loads(response.read().decode("utf-8"))["state"]
        try:
            lan_url = state["lan_url"]
            split = urllib.parse.urlsplit(lan_url)
            token = urllib.parse.parse_qs(split.query)["token"][0]
            direct = f"http://127.0.0.1:{split.port}/?token=" + urllib.parse.quote(
                token, safe=""
            )
            opener = urllib.request.build_opener(NoRedirect)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open(direct, timeout=5)
            self.assertEqual(ctx.exception.code, 303)
            self.assertEqual(ctx.exception.headers.get("Location"), "/")
            cookie = ctx.exception.headers.get("Set-Cookie", "")
            self.assertIn("retrace_view=", cookie)
            request = urllib.request.Request(
                f"http://127.0.0.1:{split.port}/",
                headers={"Cookie": cookie.split(";", 1)[0]},
            )
            with urllib.request.urlopen(request, timeout=5) as page:
                self.assertIn("Retrace", page.read().decode("utf-8"))
        finally:
            self.app.set_lan(False)

    def test_multiple_lan_addresses_and_address_selection(self) -> None:
        addresses = ["192.168.1.20", "10.8.0.2", "169.254.3.4"]
        with mock.patch(
            "retrace.desktop.local_ipv4_candidates", return_value=addresses
        ):
            with self._post("/api/lan", {"enabled": True}, self.app.token) as response:
                state = json.loads(response.read().decode("utf-8"))["state"]
            self.assertEqual([item["address"] for item in state["lan_urls"]], addresses)
            self.assertEqual(
                [item["kind"] for item in state["lan_urls"]],
                ["lan", "lan", "link_local"],
            )
            self.assertEqual(state["lan_address"], "192.168.1.20")
            self.assertEqual(
                urllib.parse.urlsplit(state["lan_url"]).hostname, "192.168.1.20"
            )
            self.assertEqual(
                sum(1 for item in state["lan_urls"] if item["selected"]), 1
            )

            with self._post(
                "/api/lan",
                {"enabled": True, "address": "10.8.0.2"},
                self.app.token,
            ) as response:
                selected = json.loads(response.read().decode("utf-8"))["state"]
            self.assertEqual(selected["lan_address"], "10.8.0.2")
            self.assertEqual(
                urllib.parse.urlsplit(selected["lan_url"]).hostname, "10.8.0.2"
            )
            self.assertTrue(selected["lan_urls"][0]["selected"])

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._post(
                    "/api/lan",
                    {"enabled": True, "address": "203.0.113.9"},
                    self.app.token,
                )
            self.assertEqual(ctx.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._post(
                    "/api/lan",
                    {"enabled": True, "address": 123},
                    self.app.token,
                )
            self.assertEqual(ctx.exception.code, 400)

            with self._post("/api/lan", {"enabled": False}, self.app.token) as response:
                disabled = json.loads(response.read().decode("utf-8"))["state"]
            self.assertEqual(disabled["lan_urls"], [])
            self.assertIsNone(disabled["lan_url"])
            self.assertIsNone(disabled["lan_address"])

            # Re-enabling refreshes adapters immediately instead of reusing
            # the previous five-second candidate cache.
            with (
                mock.patch(
                    "retrace.desktop.local_ipv4_candidates",
                    return_value=["192.168.50.7"],
                ),
                self._post("/api/lan", {"enabled": True}, self.app.token) as response,
            ):
                refreshed = json.loads(response.read().decode("utf-8"))["state"]
            self.assertEqual(
                [item["address"] for item in refreshed["lan_urls"]], ["192.168.50.7"]
            )
            self.assertEqual(refreshed["lan_address"], "192.168.50.7")

    def test_verify_endpoint_and_desktop_button(self) -> None:
        with self._get("/") as response:
            html = response.read().decode("utf-8")
        self.assertIn("校验完整性", html)
        self.assertIn("日志内容被改动", html)
        self.assertIn("复制问题摘要", html)
        self.assertIn('id="verifyPanel"', html)
        with self._post(
            "/api/run-task",
            {"name": "校验测试", "commands": ["echo verify"]},
            self.app.token,
        ) as response:
            data = json.loads(response.read().decode("utf-8"))
        run_id = data["run"]["run_id"]
        project = Path(data["state"]["project"])
        with self._post("/api/verify", {"run": run_id}, self.app.token) as response:
            verified = json.loads(response.read().decode("utf-8"))
        self.assertTrue(verified["ok"], verified)
        self.assertTrue(verified["sealed"])

        run_dir = project / ".retrace" / "runs" / run_id
        run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        log_path = run_dir / run["steps"][0]["stdout_path"]
        log_path.write_text("tampered\n", encoding="utf-8")
        with self._post("/api/verify", {"run": run_id}, self.app.token) as response:
            tampered = json.loads(response.read().decode("utf-8"))
        self.assertFalse(tampered["ok"])
        reasons = {item["reason"] for item in tampered["issues"]}
        self.assertIn("log_changed", reasons)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/verify", {"run": "no-such-run"}, self.app.token)
        self.assertEqual(ctx.exception.code, 400)
        body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("找不到", body["error"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post("/api/verify", {"run": run_id})
        self.assertEqual(ctx.exception.code, 403)


class LocalIPv4CandidateTests(unittest.TestCase):
    def test_candidates_filter_loopback_and_prefer_lan_addresses(self) -> None:
        sock = mock.MagicMock()
        sock.getsockname.return_value = ("169.254.9.9", 0)
        with (
            mock.patch("retrace.desktop.socket.socket", return_value=sock),
            mock.patch("retrace.desktop.socket.gethostname", return_value="pc"),
            mock.patch("retrace.desktop.socket.getfqdn", return_value="pc.local"),
            mock.patch(
                "retrace.desktop.socket.getaddrinfo",
                side_effect=[
                    [(2, 1, 6, "", ("192.168.1.50", 0))],
                    OSError("no address"),
                ],
            ),
            mock.patch(
                "retrace.desktop.socket.gethostbyname_ex",
                side_effect=[
                    OSError("no address"),
                    ("pc", [], ["10.8.0.2", "127.0.0.1", "0.0.0.0"]),
                ],
            ),
        ):
            self.assertEqual(
                local_ipv4_candidates(),
                ["192.168.1.50", "10.8.0.2", "169.254.9.9"],
            )


class DesktopInstanceLockTests(unittest.TestCase):
    def test_lock_is_exclusive_and_reusable(self) -> None:
        script = (
            "import sys\n"
            "from retrace.desktop import _DesktopInstanceLock\n"
            "lock = _DesktopInstanceLock(sys.argv[1])\n"
            "print('locked' if lock.acquire() else 'busy')\n"
        )
        env = os.environ.copy()
        root = str(Path(__file__).resolve().parents[1])
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = root + (os.pathsep + existing if existing else "")

        def try_lock(workspace: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-c", script, workspace],
                capture_output=True,
                text=True,
                timeout=20,
                env=env,
                check=False,
            )

        with tempfile.TemporaryDirectory() as temp:
            first = _DesktopInstanceLock(temp)
            self.assertTrue(first.acquire())
            try:
                busy = try_lock(temp)
                self.assertEqual(busy.returncode, 0, busy.stderr)
                self.assertEqual(busy.stdout.strip(), "busy")
                first.release()
                free = try_lock(temp)
                self.assertEqual(free.returncode, 0, free.stderr)
                self.assertEqual(free.stdout.strip(), "locked")
            finally:
                first.release()


if __name__ == "__main__":
    unittest.main()
