import hashlib
import json
import shlex
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.core import (
    RetraceError,
    export_run,
    init_project,
    list_runs,
    load_run,
    run_manifest,
)


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_manifest(self, steps, name: str = "demo", **extra):
        manifest = {"name": name, "steps": steps, **extra}
        path = self.root / "retrace.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_successful_run_records_trace_and_output_hash(self) -> None:
        command = py_command(
            "from pathlib import Path; Path('out.txt').write_text('hi\\n', encoding='utf-8')"
        )
        manifest = self.write_manifest(
            [{"id": "write", "run": command, "outputs": ["out.txt"]}]
        )

        run = run_manifest(manifest)

        self.assertEqual(run["status"], "passed")
        self.assertIsNone(run["failed_step"])
        self.assertEqual(len(run["steps"]), 1)
        step = run["steps"][0]
        self.assertEqual(step["status"], "passed")
        self.assertEqual(step["exit_code"], 0)
        self.assertEqual(step["outputs"][0]["path"], "out.txt")
        self.assertEqual(step["outputs"][0]["size"], 3)
        self.assertEqual(
            step["outputs"][0]["sha256"],
            hashlib.sha256(b"hi\n").hexdigest(),
        )

        run_dir = self.root / ".retrace" / "runs" / run["run_id"]
        self.assertTrue((run_dir / "run.json").is_file())
        self.assertTrue((run_dir / "manifest.json").is_file())
        self.assertTrue((run_dir / step["stdout_path"]).is_file())
        self.assertTrue((run_dir / step["stderr_path"]).is_file())

    def test_record_logs_false_keeps_hashes_but_omits_logs(self) -> None:
        manifest = self.write_manifest(
            [
                {
                    "id": "secret",
                    "run": py_command(
                        "from pathlib import Path; "
                        "Path('out.txt').write_text('kept', encoding='utf-8'); "
                        "print('TOP SECRET'); "
                        "import sys; print('ERR SECRET', file=sys.stderr)"
                    ),
                    "outputs": ["out.txt"],
                }
            ],
            record_logs=False,
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")
        self.assertIs(run["logs_recorded"], False)
        step = run["steps"][0]
        self.assertIs(step["logs_recorded"], False)
        self.assertEqual(
            step["outputs"][0]["sha256"],
            hashlib.sha256(b"kept").hexdigest(),
        )
        run_dir = self.root / ".retrace" / "runs" / run["run_id"]
        self.assertEqual((run_dir / step["stdout_path"]).read_bytes(), b"")
        self.assertEqual((run_dir / step["stderr_path"]).read_bytes(), b"")

    def test_record_logs_must_be_boolean(self) -> None:
        manifest = self.write_manifest(
            [{"id": "say", "run": py_command("print('x')")}],
            record_logs="no",
        )
        with self.assertRaises(RetraceError):
            run_manifest(manifest)
        manifest = self.write_manifest([{"id": "say", "run": py_command("print('x')")}])
        with self.assertRaises(RetraceError):
            run_manifest(manifest, record_logs="yes")

    def test_failed_step_stops_later_steps(self) -> None:
        fail = py_command("import sys; sys.exit(3)")
        later = py_command(
            "from pathlib import Path; Path('second.txt').write_text('should not exist')"
        )
        manifest = self.write_manifest(
            [
                {"id": "boom", "run": fail},
                {"id": "after", "run": later, "outputs": ["second.txt"]},
            ]
        )

        run = run_manifest(manifest)

        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["failed_step"], "boom")
        self.assertEqual(len(run["steps"]), 1)
        self.assertEqual(run["steps"][0]["exit_code"], 3)
        self.assertFalse((self.root / "second.txt").exists())

    def test_missing_input_fails_before_running_command(self) -> None:
        manifest = self.write_manifest(
            [
                {
                    "id": "needs-input",
                    "run": py_command("raise SystemExit(1)"),
                    "inputs": ["missing.txt"],
                }
            ]
        )

        run = run_manifest(manifest)

        step = run["steps"][0]
        self.assertEqual(run["status"], "failed")
        self.assertEqual(step["status"], "failed")
        self.assertIsNone(step["exit_code"])
        self.assertIn("input not found: missing.txt", step["error"])

    def test_missing_output_is_a_warning_not_a_failure(self) -> None:
        command = py_command(
            "from pathlib import Path; Path('out.txt').write_text('ok', encoding='utf-8')"
        )
        manifest = self.write_manifest(
            [
                {
                    "id": "write",
                    "run": command,
                    "outputs": ["out.txt", "reports/*.txt"],
                }
            ]
        )

        run = run_manifest(manifest)

        self.assertEqual(run["status"], "passed")
        self.assertEqual(run["steps"][0]["missing_outputs"], ["reports/*.txt"])

    def test_output_glob_never_hashes_retrace_state(self) -> None:
        command = py_command(
            "from pathlib import Path; Path('out.txt').write_text('ok', encoding='utf-8')"
        )
        manifest = self.write_manifest(
            [{"id": "write", "run": command, "outputs": ["**/*"]}]
        )

        run = run_manifest(manifest)

        paths = [item["path"] for item in run["steps"][0]["outputs"]]
        self.assertIn("out.txt", paths)
        self.assertTrue(all(not path.startswith(".retrace/") for path in paths))

    def test_input_path_cannot_escape_project_root(self) -> None:
        manifest = self.write_manifest(
            [
                {
                    "id": "escape",
                    "run": py_command("print('no')"),
                    "inputs": ["../outside.txt"],
                }
            ]
        )

        run = run_manifest(manifest)

        self.assertEqual(run["status"], "failed")
        self.assertIn("escapes project root", run["steps"][0]["error"])

    def test_timeout_marks_step_failed_without_hanging(self) -> None:
        manifest = self.write_manifest(
            [
                {
                    "id": "slow",
                    "run": py_command("import time; time.sleep(5)"),
                    "timeout_seconds": 0.1,
                }
            ]
        )

        started = time.monotonic()
        run = run_manifest(manifest)
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 2.0)
        self.assertEqual(run["status"], "failed")
        self.assertIsNone(run["steps"][0]["exit_code"])
        self.assertIn("timed out after 0.1 seconds", run["steps"][0]["error"])

    def test_timeout_kills_child_processes(self) -> None:
        (self.root / "child.py").write_text(
            "import time\nfrom pathlib import Path\n"
            "time.sleep(0.8)\nPath('marker.txt').write_text('alive')\n",
            encoding="utf-8",
        )
        (self.root / "parent.py").write_text(
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, 'child.py'])\n"
            "time.sleep(5)\n",
            encoding="utf-8",
        )
        manifest = self.write_manifest(
            [
                {
                    "id": "spawn",
                    "run": f"{shlex.quote(sys.executable)} parent.py",
                    "timeout_seconds": 0.15,
                }
            ]
        )

        run = run_manifest(manifest)
        time.sleep(1.0)

        self.assertEqual(run["status"], "failed")
        self.assertFalse((self.root / "marker.txt").exists())

    def test_non_finite_timeout_is_rejected(self) -> None:
        manifest = self.write_manifest(
            [{"id": "bad-timeout", "run": "true", "timeout_seconds": float("nan")}]
        )

        with self.assertRaises(RetraceError):
            run_manifest(manifest)

    def test_load_run_rejects_run_id_mismatch(self) -> None:
        manifest = self.write_manifest([{"id": "ok", "run": py_command("print('ok')")}])
        run = run_manifest(manifest)
        run_path = self.root / ".retrace" / "runs" / run["run_id"] / "run.json"
        data = json.loads(run_path.read_text(encoding="utf-8"))
        data["run_id"] = "tampered"
        run_path.write_text(json.dumps(data), encoding="utf-8")

        with self.assertRaises(RetraceError):
            load_run(self.root, run["run_id"])

    def test_export_cannot_write_inside_run_directory(self) -> None:
        manifest = self.write_manifest([{"id": "ok", "run": py_command("print('ok')")}])
        run = run_manifest(manifest)
        inside = self.root / ".retrace" / "runs" / run["run_id"] / "bundle.zip"

        with self.assertRaises(RetraceError):
            export_run(self.root, run["run_id"], inside)

    def test_load_list_export(self) -> None:
        manifest = self.write_manifest([{"id": "ok", "run": py_command("print('ok')")}])
        run = run_manifest(manifest)

        self.assertEqual(load_run(self.root, run["run_id"])["run_id"], run["run_id"])
        self.assertEqual(len(list_runs(self.root)), 1)

        bundle = export_run(self.root, run["run_id"], self.root / "bundle.zip")
        self.assertTrue(bundle.is_file())
        with zipfile.ZipFile(bundle) as archive:
            names = archive.namelist()
            self.assertIn(f"{run['run_id']}/run.json", names)
            self.assertIn(f"{run['run_id']}/steps/00-ok/meta.json", names)

    def test_init_project_creates_manifest(self) -> None:
        manifest = init_project(self.root / "fresh")

        self.assertTrue(manifest.is_file())
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "fresh")
        self.assertEqual(data["steps"][0]["id"], "say-hello")

        with self.assertRaises(RetraceError):
            init_project(self.root / "fresh")

    def test_init_project_rejects_existing_file(self) -> None:
        target = self.root / "not-a-directory"
        target.write_text("occupied", encoding="utf-8")

        with self.assertRaises(RetraceError):
            init_project(target)


if __name__ == "__main__":
    unittest.main()
