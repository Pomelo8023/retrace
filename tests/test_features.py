import io
import json
import os
import shlex
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.core import RetraceError, diff_runs, rerun_from, run_manifest
from retrace.report import render_report


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceFeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_manifest(self, data: dict) -> Path:
        path = self.root / "retrace.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_diff_identical_runs_ignore_timing(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "diff-demo",
                "steps": [
                    {
                        "id": "write",
                        "run": py_command(
                            "from pathlib import Path; "
                            "Path('out.txt').write_text('same', encoding='utf-8'); "
                            "print('hello')"
                        ),
                        "outputs": ["out.txt"],
                    }
                ],
            }
        )
        left = run_manifest(manifest)
        right = run_manifest(manifest)
        diff = diff_runs(self.root, left["run_id"], right["run_id"])
        self.assertTrue(diff["identical"])
        self.assertEqual(diff["steps"]["changed"], [])
        self.assertEqual(diff["steps"]["added"], [])
        self.assertEqual(diff["steps"]["removed"], [])

    def test_diff_reports_command_log_and_artifact_changes(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "diff-demo",
                "steps": [
                    {
                        "id": "write",
                        "run": "printf 'alpha' > out.txt; printf 'alpha-log'",
                        "outputs": ["out.txt"],
                    }
                ],
            }
        )
        left = run_manifest(manifest)
        self.write_manifest(
            {
                "name": "diff-demo",
                "steps": [
                    {
                        "id": "write",
                        "run": "printf 'bravo' > out.txt; printf 'bravo-log'",
                        "outputs": ["out.txt"],
                    }
                ],
            }
        )
        right = run_manifest(manifest)
        diff = diff_runs(self.root, left["run_id"], right["run_id"])
        self.assertFalse(diff["identical"])
        changed = diff["steps"]["changed"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["id"], "write")
        fields = {item["field"] for item in changed[0]["changes"]}
        self.assertIn("command", fields)
        self.assertIn("stdout", fields)
        self.assertIn("output", fields)
        output_change = next(
            item for item in changed[0]["changes"] if item["field"] == "output"
        )
        self.assertEqual(output_change["kind"], "changed")
        self.assertNotEqual(
            output_change["left"]["sha256"], output_change["right"]["sha256"]
        )

    def test_diff_reports_added_removed_steps_and_environment(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "env-demo",
                "env_allowlist": ["RETRACE_TEST_VALUE"],
                "steps": [
                    {"id": "a", "run": "echo a"},
                    {"id": "b", "run": "echo b"},
                ],
            }
        )
        with patch.dict(os.environ, {"RETRACE_TEST_VALUE": "one"}, clear=False):
            left = run_manifest(manifest)
        self.write_manifest(
            {
                "name": "env-demo",
                "env_allowlist": ["RETRACE_TEST_VALUE"],
                "steps": [
                    {"id": "a", "run": "echo a"},
                    {"id": "c", "run": "echo c"},
                ],
            }
        )
        with patch.dict(os.environ, {"RETRACE_TEST_VALUE": "two"}, clear=False):
            right = run_manifest(manifest)
        diff = diff_runs(self.root, left["run_id"], right["run_id"])
        self.assertFalse(diff["identical"])
        self.assertEqual(diff["steps"]["added"], ["c"])
        self.assertEqual(diff["steps"]["removed"], ["b"])
        env_fields = {item["field"] for item in diff["environment_changes"]}
        self.assertIn("env:RETRACE_TEST_VALUE", env_fields)

    def test_diff_missing_run_raises(self) -> None:
        with self.assertRaises(RetraceError):
            diff_runs(self.root, "missing-left", "missing-right")

    def test_rerun_from_step_uses_saved_manifest_and_records_origin(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "rerun-demo",
                "steps": [
                    {"id": "first", "run": "printf 'first\\n' >> log.txt"},
                    {"id": "second", "run": "printf 'second\\n' >> log.txt"},
                ],
            }
        )
        original = run_manifest(manifest)
        self.assertEqual(
            (self.root / "log.txt").read_text(encoding="utf-8"), "first\nsecond\n"
        )
        rerun = rerun_from(self.root, original["run_id"], "second")
        self.assertEqual(rerun["status"], "passed")
        self.assertEqual(rerun["rerun_of"], original["run_id"])
        self.assertEqual(rerun["rerun_from"], "second")
        self.assertEqual(rerun["rerun_from_index"], 1)
        self.assertEqual([step["id"] for step in rerun["steps"]], ["second"])
        self.assertEqual(
            (self.root / "log.txt").read_text(encoding="utf-8"),
            "first\nsecond\nsecond\n",
        )
        saved_manifest = json.loads(
            (
                self.root / ".retrace" / "runs" / rerun["run_id"] / "manifest.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(len(saved_manifest["steps"]), 2)

    def test_rerun_from_numeric_step_and_invalid_step(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "rerun-demo",
                "steps": [
                    {"id": "first", "run": "printf 'first\\n' >> log.txt"},
                    {"id": "second", "run": "printf 'second\\n' >> log.txt"},
                ],
            }
        )
        original = run_manifest(manifest)
        rerun = rerun_from(self.root, original["run_id"], "1")
        self.assertEqual([step["id"] for step in rerun["steps"]], ["first", "second"])
        with self.assertRaises(RetraceError):
            rerun_from(self.root, original["run_id"], "nope")

    def test_streaming_redaction_masks_log_before_command_exits(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "stream-redact",
                "steps": [
                    {
                        "id": "talk",
                        "run": py_command(
                            "import time; "
                            "print('token=supersecret12345', flush=True); "
                            "time.sleep(1.2); "
                            "print('finished', flush=True)"
                        ),
                    }
                ],
            }
        )
        result: dict[str, object] = {}

        def runner() -> None:
            try:
                result["run"] = run_manifest(manifest)
            except RetraceError as exc:  # pragma: no cover - surfaced below
                result["error"] = exc

        thread = threading.Thread(target=runner)
        thread.start()
        observed = False
        raw_seen = False
        log_path: Path | None = None
        deadline = time.time() + 4.0
        while time.time() < deadline and thread.is_alive():
            candidates = list(
                (self.root / ".retrace" / "runs").glob("*/steps/*/stdout.log")
            )
            if candidates:
                log_path = candidates[0]
                try:
                    data = log_path.read_bytes()
                except OSError:
                    data = b""
                if b"token=" in data:
                    time.sleep(0.05)
                    try:
                        data = log_path.read_bytes()
                    except OSError:
                        data = b""
                    observed = True
                    raw_seen = b"supersecret12345" in data
                    break
            time.sleep(0.02)
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", result)
        self.assertTrue(observed, "expected the first line to be flushed while running")
        self.assertFalse(
            raw_seen, "raw secret reached the log before the command exited"
        )
        run = result["run"]
        assert isinstance(run, dict)
        self.assertEqual(run["status"], "passed")
        self.assertIsNotNone(log_path)
        final = log_path.read_bytes()
        self.assertNotIn(b"supersecret12345", final)
        self.assertIn(b"token=[REDACTED]", final)
        self.assertIn(b"finished", final)

    def test_report_embeds_static_data_and_escapes_script_markers(self) -> None:
        cmd = "printf 'hello report\\n'; printf '</script><script>alert(1)</script>\\n'"
        manifest = self.write_manifest(
            {"name": "report-demo", "steps": [{"id": "say", "run": cmd}]}
        )
        run = run_manifest(manifest)
        output = self.root / "report.html"
        target = render_report(self.root, run["run_id"], output)
        self.assertEqual(target, output.resolve())
        html = output.read_text(encoding="utf-8")
        self.assertIn("window.__RETRACE_STATIC__", html)
        self.assertIn(run["run_id"], html)
        self.assertIn("hello report", html)
        self.assertNotIn("</script><script>alert(1)</script>", html)
        self.assertIn("\\u003c/script>", html)

    def test_report_embeds_tail_window_for_large_logs(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "report-large-log",
                "steps": [
                    {
                        "id": "say",
                        "run": py_command("print('A' * 30 + 'TAILMARK')"),
                    }
                ],
            }
        )
        run = run_manifest(manifest)
        output = self.root / "large-report.html"
        with patch("retrace.report.MAX_LOG_BYTES", 12):
            render_report(self.root, run["run_id"], output)
        html = output.read_text(encoding="utf-8")
        self.assertIn('"truncated":true', html)
        self.assertIn('"tail_text"', html)
        self.assertIn("TAILMARK", html)

    def test_report_refuses_output_inside_run_directory(self) -> None:
        manifest = self.write_manifest(
            {"name": "report-demo", "steps": [{"id": "say", "run": "echo hi"}]}
        )
        run = run_manifest(manifest)
        run_dir = self.root / ".retrace" / "runs" / run["run_id"]
        with self.assertRaises(RetraceError):
            render_report(self.root, run["run_id"], run_dir / "report.html")

    def test_cli_diff_rerun_and_report_exit_codes(self) -> None:
        manifest = self.write_manifest(
            {"name": "cli-demo", "steps": [{"id": "say", "run": "echo one"}]}
        )
        left = run_manifest(manifest)
        self.write_manifest(
            {"name": "cli-demo", "steps": [{"id": "say", "run": "echo two"}]}
        )
        right = run_manifest(manifest)

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = main(
                [
                    "diff",
                    left["run_id"],
                    right["run_id"],
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("~ step say", stdout.getvalue())

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = main(
                [
                    "diff",
                    left["run_id"],
                    left["run_id"],
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("Identical: yes", stdout.getvalue())

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = main(
                [
                    "rerun",
                    left["run_id"],
                    "--from",
                    "say",
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("Rerun of:", stdout.getvalue())

        report_path = self.root / "cli-report.html"
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = main(
                [
                    "report",
                    left["run_id"],
                    "-o",
                    str(report_path),
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertTrue(report_path.is_file())

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(
                ["rerun", "missing-run", "--from", "say", "--project", str(self.root)]
            )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
