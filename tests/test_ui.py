import io
import json
import shlex
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.core import RetraceError, run_manifest
from retrace.ui_server import create_ui_server


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceUITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        talk = py_command(
            "import sys; print('hello stdout'); print('hello stderr', file=sys.stderr)"
        )
        write = py_command(
            "from pathlib import Path; "
            "Path('out.txt').write_text('ok', encoding='utf-8')"
        )
        manifest = {
            "name": "ui-demo",
            "env_allowlist": ["LANG"],
            "steps": [
                {"id": "talk", "run": talk},
                {"id": "write", "run": write, "outputs": ["out.txt"]},
            ],
        }
        manifest_path = self.root / "retrace.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.run = run_manifest(manifest_path)
        self.run_id = self.run["run_id"]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @contextmanager
    def server(self):
        server = create_ui_server(self.root, port=0, quiet=True)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}", server
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def get(self, url: str):
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.headers, response.read()

    def test_index_has_csp_and_health_endpoint(self) -> None:
        with self.server() as (base, _):
            status, headers, body = self.get(base + "/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers["Content-Type"])
            self.assertIn(b"Retrace", body)
            self.assertIn("Content-Security-Policy", headers)
            self.assertEqual(headers["X-Frame-Options"], "DENY")

            status, headers, body = self.get(base + "/api/health")
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["status"], "ok")
            self.assertTrue(data["read_only"])

    def test_runs_list_and_run_detail(self) -> None:
        with self.server() as (base, _):
            data = json.loads(self.get(base + "/api/runs")[2])
            self.assertEqual(data["project_name"], self.root.name)
            self.assertEqual(len(data["runs"]), 1)
            summary = data["runs"][0]
            self.assertEqual(summary["run_id"], self.run_id)
            self.assertEqual(summary["project"], "ui-demo")
            self.assertEqual(summary["status"], "passed")
            self.assertEqual(summary["step_count"], 2)

            detail = json.loads(self.get(base + f"/api/runs/{self.run_id}")[2])
            self.assertEqual(detail["run_id"], self.run_id)
            self.assertEqual(len(detail["steps"]), 2)

    def test_log_endpoints_return_stdout_and_stderr(self) -> None:
        with self.server() as (base, _):
            status, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stdout"
            )
            self.assertEqual(status, 200)
            self.assertEqual(body.decode("utf-8"), "hello stdout\n")
            self.assertEqual(headers["X-Retrace-Truncated"], "false")
            self.assertEqual(headers["X-Retrace-Size"], "13")

            status, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stderr"
            )
            self.assertEqual(status, 200)
            self.assertEqual(body.decode("utf-8"), "hello stderr\n")

    def test_rejects_untrusted_host_header(self) -> None:
        with self.server() as (base, _):
            request = urllib.request.Request(
                base + "/api/runs", headers={"Host": "evil.example"}
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(request, timeout=10)
            self.assertEqual(ctx.exception.code, 403)

            request = urllib.request.Request(
                base + "/api/runs", headers={"Host": "localhost"}
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                self.assertEqual(response.status, 200)

    def test_large_log_is_truncated(self) -> None:
        with patch("retrace.ui_server.MAX_LOG_BYTES", 8), self.server() as (base, _):
            _, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stdout"
            )
            self.assertEqual(headers["X-Retrace-Truncated"], "true")
            self.assertEqual(headers["X-Retrace-Size"], "13")
            self.assertEqual(body, b"hello st")

    def test_large_log_supports_tail_mode(self) -> None:
        with patch("retrace.ui_server.MAX_LOG_BYTES", 8), self.server() as (base, _):
            _, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stdout?tail=1"
            )
            self.assertEqual(headers["X-Retrace-Truncated"], "true")
            self.assertEqual(headers["X-Retrace-Mode"], "tail")
            self.assertEqual(headers["X-Retrace-Size"], "13")
            self.assertEqual(body, b" stdout\n")

            _, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stdout?tail=0"
            )
            self.assertEqual(headers["X-Retrace-Mode"], "head")
            self.assertEqual(body, b"hello st")

    def test_small_log_tail_mode_returns_full_text(self) -> None:
        with self.server() as (base, _):
            _, headers, body = self.get(
                base + f"/api/runs/{self.run_id}/steps/0/stdout?tail=1"
            )
            self.assertEqual(headers["X-Retrace-Truncated"], "false")
            self.assertEqual(headers["X-Retrace-Mode"], "tail")
            self.assertEqual(body.decode("utf-8"), "hello stdout\n")

    def test_export_download_returns_zip(self) -> None:
        with self.server() as (base, _):
            status, headers, body = self.get(base + f"/api/runs/{self.run_id}/export")
            self.assertEqual(status, 200)
            self.assertIn("application/zip", headers["Content-Type"])
            self.assertIn(
                f'filename="retrace-{self.run_id}.zip"',
                headers["Content-Disposition"],
            )
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                names = archive.namelist()
                self.assertIn(f"{self.run_id}/run.json", names)
                self.assertIn(f"{self.run_id}/steps/00-talk/stdout.log", names)

    def test_missing_run_and_step_return_json_errors(self) -> None:
        with self.server() as (base, _):
            with self.assertRaises(urllib.error.HTTPError) as missing_run:
                self.get(base + "/api/runs/does-not-exist")
            self.assertEqual(missing_run.exception.code, 404)
            self.assertIn(b"run not found", missing_run.exception.read())

            with self.assertRaises(urllib.error.HTTPError) as missing_step:
                self.get(base + f"/api/runs/{self.run_id}/steps/99/stdout")
            self.assertEqual(missing_step.exception.code, 404)
            self.assertIn(b"step not found", missing_step.exception.read())

    def test_tampered_log_path_cannot_escape_run_directory(self) -> None:
        run_path = self.root / ".retrace" / "runs" / self.run_id / "run.json"
        data = json.loads(run_path.read_text(encoding="utf-8"))
        data["steps"][0]["stdout_path"] = "../../outside.txt"
        run_path.write_text(json.dumps(data), encoding="utf-8")
        secret = self.root / ".retrace" / "outside.txt"
        secret.write_text("secret", encoding="utf-8")

        with self.server() as (base, _):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.get(base + f"/api/runs/{self.run_id}/steps/0/stdout")
            self.assertEqual(error.exception.code, 400)
            self.assertIn(b"escapes run directory", error.exception.read())

    def test_create_ui_server_rejects_bad_inputs(self) -> None:
        with self.assertRaises(RetraceError):
            create_ui_server(self.root / "missing")
        with self.assertRaises(RetraceError):
            create_ui_server(self.root, port=70000)


if __name__ == "__main__":
    unittest.main()
