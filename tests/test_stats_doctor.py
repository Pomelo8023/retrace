import io
import json
import os
import shlex
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.core import RetraceError, run_manifest
from retrace.doctor import run_doctor
from retrace.stats import compute_stats


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceStatsDoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_manifest(self, data: dict) -> Path:
        path = self.root / "retrace.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def _free_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def test_stats_counts_statuses_failed_steps_and_storage(self) -> None:
        passing = self.write_manifest(
            {
                "name": "stats-pass",
                "steps": [{"id": "prepare", "run": py_command("print('ok')")}],
            }
        )
        passed = run_manifest(passing)
        failing = self.write_manifest(
            {
                "name": "stats-fail",
                "steps": [
                    {"id": "prepare", "run": py_command("print('first')")},
                    {
                        "id": "boom",
                        "run": py_command("import sys; sys.exit(5)"),
                    },
                ],
            }
        )
        failed = run_manifest(failing)

        stats = compute_stats(self.root)
        self.assertEqual(stats["total_runs"], 2)
        self.assertEqual(stats["by_status"]["passed"], 1)
        self.assertEqual(stats["by_status"]["failed"], 1)
        self.assertEqual(stats["pass_rate"], 50.0)
        self.assertEqual(stats["total_steps"], 3)
        self.assertEqual(stats["failed_steps"], [{"step": "boom", "count": 1}])
        self.assertGreater(stats["storage_bytes"], 0)
        self.assertIn(
            stats["latest_run"]["run_id"], {passed["run_id"], failed["run_id"]}
        )

        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["stats", "--project", str(self.root), "--json"])
        self.assertEqual(code, 0, err.getvalue())
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["total_runs"], 2)
        self.assertEqual(payload["failed_steps"][0]["step"], "boom")

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["stats", "--project", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("Runs: 2", out.getvalue())
        self.assertIn("Top failed steps:", out.getvalue())

    def test_stats_empty_project_and_missing_directory(self) -> None:
        stats = compute_stats(self.root)
        self.assertEqual(stats["total_runs"], 0)
        self.assertEqual(stats["pass_rate"], 0.0)
        self.assertIsNone(stats["latest_run"])
        with self.assertRaises(RetraceError):
            compute_stats(self.root / "missing")

    def test_doctor_healthy_project_and_json_cli(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "doctor-demo",
                "steps": [{"id": "say", "run": py_command("print('ok')")}],
            }
        )
        run_manifest(manifest)
        port = self._free_port()
        report = run_doctor(self.root, port=port)
        self.assertTrue(report["ok"])
        self.assertEqual(report["fails"], 0)
        self.assertEqual(report["warnings"], 0)
        checks = {item["name"]: item for item in report["checks"]}
        self.assertEqual(checks["python"]["status"], "ok")
        self.assertEqual(checks["project"]["status"], "ok")
        self.assertEqual(checks["manifest"]["status"], "ok")
        self.assertEqual(checks["state"]["status"], "ok")
        self.assertEqual(checks["viewer_port"]["status"], "ok")

        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                ["doctor", "--project", str(self.root), "--port", str(port), "--json"]
            )
        self.assertEqual(code, 0, err.getvalue())
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], __import__("retrace").__version__)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["doctor", "--project", str(self.root), "--port", str(port)])
        self.assertEqual(code, 0)
        self.assertIn("Retrace doctor", out.getvalue())
        self.assertIn("0 failure(s), 0 warning(s)", out.getvalue())

    def test_doctor_warnings_and_manifest_failure(self) -> None:
        empty = run_doctor(self.root, port=self._free_port())
        self.assertTrue(empty["ok"])
        self.assertGreaterEqual(empty["warnings"], 2)
        checks = {item["name"]: item for item in empty["checks"]}
        self.assertEqual(checks["manifest"]["status"], "warn")
        self.assertEqual(checks["state"]["status"], "warn")

        self.write_manifest({"name": "broken", "steps": []})
        broken = run_doctor(self.root, port=self._free_port())
        self.assertFalse(broken["ok"])
        checks = {item["name"]: item for item in broken["checks"]}
        self.assertEqual(checks["manifest"]["status"], "fail")
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["doctor", "--project", str(self.root), "--json"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out.getvalue())["ok"])

        missing = run_doctor(self.root / "does-not-exist", port=self._free_port())
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["checks"][1]["name"], "project")

    def test_doctor_fix_creates_only_state_gitignore(self) -> None:
        report = run_doctor(self.root, port=self._free_port(), fix=True)
        self.assertTrue(report["ok"])
        self.assertIn("created .retrace/.gitignore", report["fixes"])
        ignore = self.root / ".retrace" / ".gitignore"
        self.assertTrue(ignore.is_file())
        self.assertFalse((self.root / "retrace.json").exists())
        checks = {item["name"]: item for item in report["checks"]}
        self.assertEqual(checks["state"]["status"], "ok")
        self.assertEqual(checks["manifest"]["status"], "warn")

        # A second --fix run is idempotent and does not report the same fix again.
        again = self.root.parent / (self.root.name + "-again")
        again.mkdir()
        first = run_doctor(again, port=self._free_port(), fix=True)
        second = run_doctor(again, port=self._free_port(), fix=True)
        self.assertEqual(len(first["fixes"]), 1)
        self.assertEqual(second["fixes"], [])

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["doctor", "--project", str(again), "--json", "--fix"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["fixes"], [])

    def test_doctor_warns_when_port_is_busy(self) -> None:
        manifest = self.write_manifest(
            {"name": "doctor-demo", "steps": [{"id": "say", "run": "echo ok"}]}
        )
        run_manifest(manifest)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            port = int(busy.getsockname()[1])
            report = run_doctor(self.root, port=port)
        self.assertTrue(report["ok"])
        checks = {item["name"]: item for item in report["checks"]}
        self.assertEqual(checks["viewer_port"]["status"], "warn")
        with self.assertRaises(RetraceError):
            run_doctor(self.root, port=0)


if __name__ == "__main__":
    unittest.main()


class DoctorSymlinkTests(unittest.TestCase):
    def test_symlinked_state_reports_failure_and_writes_nothing_outside(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            project.mkdir()
            outside = root / "outside"
            outside.mkdir()
            os.symlink(outside, project / ".retrace")
            report = run_doctor(project, fix=True)
            state = next(c for c in report["checks"] if c["name"] == "state")
            self.assertEqual(state["status"], "fail")
            self.assertFalse(report["ok"])
            self.assertEqual(list(outside.iterdir()), [])

            project2 = root / "project2"
            project2.mkdir()
            state_dir = project2 / ".retrace"
            state_dir.mkdir()
            os.symlink(outside, state_dir / "runs")
            report2 = run_doctor(project2, fix=True)
            state2 = next(c for c in report2["checks"] if c["name"] == "state")
            self.assertEqual(state2["status"], "fail")
            self.assertEqual(list(outside.iterdir()), [])

            project3 = root / "project3"
            project3.mkdir()
            state3 = project3 / ".retrace"
            state3.mkdir()
            target = root / "outside-gitignore"
            target.write_text("keep", encoding="utf-8")
            os.symlink(target, state3 / ".gitignore")
            report3 = run_doctor(project3, fix=True)
            state_check = next(c for c in report3["checks"] if c["name"] == "state")
            self.assertEqual(state_check["status"], "warn")
            self.assertIn("symbolic link", state_check["message"])
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")
