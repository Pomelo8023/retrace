"""Tests for the beginner-friendly desktop hub."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from retrace.desktop import DesktopApp, create_desktop_server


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
        with self._get("/api/state", self.app.token) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(payload["run_count"], 3)

    def test_home_page_is_chinese_and_token_guarded(self) -> None:
        with self._get("/") as response:
            html = response.read().decode("utf-8")
        self.assertIn("本地运行记录器", html)
        self.assertIn(self.app.token, html)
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
        self.assertEqual(payload["state"]["run_count"], 1)
        self.assertEqual(payload["state"]["project_name"], "第一次试跑")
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


if __name__ == "__main__":
    unittest.main()
