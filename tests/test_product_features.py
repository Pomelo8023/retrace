import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.core import (
    RetraceError,
    init_project,
    list_runs,
    prune_runs,
    run_manifest,
    write_json,
)
from retrace.mcp import handle_message, serve
from retrace.search import parse_since, search_runs


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceProductFeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manifest_path = self.root / "retrace.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_manifest(self, data: dict) -> Path:
        self.manifest_path.write_text(json.dumps(data), encoding="utf-8")
        return self.manifest_path

    def passing_manifest(self, text: str = "alpha marker") -> Path:
        return self.write_manifest(
            {
                "name": "demo",
                "steps": [
                    {
                        "id": "say",
                        "run": py_command(f"print({text!r})"),
                    }
                ],
            }
        )

    def failing_manifest(self, text: str = "needle in stderr") -> Path:
        return self.write_manifest(
            {
                "name": "demo",
                "steps": [
                    {
                        "id": "boom",
                        "run": py_command(
                            f"import sys; print({text!r}, file=sys.stderr); sys.exit(4)"
                        ),
                    }
                ],
            }
        )

    def test_init_and_run_write_state_gitignore(self) -> None:
        manifest = init_project(self.root)
        ignore = self.root / ".retrace" / ".gitignore"
        self.assertTrue(ignore.is_file())
        self.assertIn("*", ignore.read_text(encoding="utf-8"))
        self.assertIn("!.gitignore", ignore.read_text(encoding="utf-8"))
        # An existing user-customised file is not overwritten.
        ignore.write_text("custom\n", encoding="utf-8")
        run_manifest(manifest)
        self.assertEqual(ignore.read_text(encoding="utf-8"), "custom\n")

    def test_dry_run_prints_plan_without_executing(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "plan-demo",
                "steps": [
                    {
                        "id": "touch",
                        "run": py_command(
                            "from pathlib import Path; Path('created.txt').write_text('x')"
                        ),
                        "outputs": ["created.txt"],
                    }
                ],
            }
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["run", "--dry-run", str(manifest)])
        self.assertEqual(code, 0)
        self.assertIn("dry run", out.getvalue())
        self.assertIn("touch", out.getvalue())
        self.assertFalse((self.root / "created.txt").exists())
        self.assertEqual(list_runs(self.root), [])

    def test_search_finds_commands_logs_and_filters(self) -> None:
        passing_manifest = self.passing_manifest()
        passed = run_manifest(passing_manifest)
        failing_manifest = self.failing_manifest()
        failed = run_manifest(failing_manifest)
        self.assertEqual(failed["status"], "failed")

        result = search_runs(self.root, "needle")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["results"][0]["run_id"], failed["run_id"])
        self.assertIn("needle in stderr", result["results"][0]["matches"][0]["snippet"])

        self.assertEqual(search_runs(self.root, "needle", status="passed")["total"], 0)
        self.assertEqual(
            search_runs(self.root, "alpha marker", status="passed")["total"], 1
        )
        self.assertEqual(
            search_runs(self.root, "alpha marker", since="1h")["results"][0]["run_id"],
            passed["run_id"],
        )
        self.assertEqual(
            search_runs(self.root, "say", limit=1)["results"][0]["run_id"],
            passed["run_id"],
        )
        # Command text is searchable too, even when stdout is empty.
        self.assertEqual(search_runs(self.root, "boom")["total"], 1)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["search", "needle", "--project", str(self.root), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["returned"], 1)

        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(["search", "does-not-exist", "--project", str(self.root)]), 1
            )
        with self.assertRaises(RetraceError):
            search_runs(self.root, "")
        with self.assertRaises(RetraceError):
            parse_since("not-a-date")
        with self.assertRaises(RetraceError):
            parse_since("9" * 40 + "d")
        with self.assertRaises(RetraceError):
            parse_since("9" * 5000 + "h")

    def test_prune_keeps_newest_runs_and_supports_dry_run(self) -> None:
        manifest = self.passing_manifest()
        runs = [run_manifest(manifest)["run_id"] for _ in range(3)]
        dry = prune_runs(self.root, keep=1, dry_run=True)
        self.assertEqual(len(dry["removed"]), 2)
        self.assertEqual(len(list_runs(self.root)), 3)

        result = prune_runs(self.root, keep=1)
        self.assertEqual(result["kept"], [runs[-1]])
        self.assertEqual(len(list_runs(self.root)), 1)
        self.assertEqual(list_runs(self.root)[0]["run_id"], runs[-1])

        prune_runs(self.root, keep=0)
        self.assertEqual(list_runs(self.root), [])
        with self.assertRaises(RetraceError):
            prune_runs(self.root, keep=-1)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                ["prune", "--project", str(self.root), "--keep", "5", "--dry-run"]
            )
        self.assertEqual(code, 0)
        self.assertIn("Would remove 0", out.getvalue())

    def test_prune_cli_requires_confirmation_and_supports_yes(self) -> None:
        manifest = self.passing_manifest()
        for _ in range(3):
            run_manifest(manifest)
        # Non-interactive without --yes: refuses and keeps every run.
        with patch("retrace.cli.sys.stdin.isatty", return_value=False):
            err = io.StringIO()
            with redirect_stderr(err):
                code = main(["prune", "--project", str(self.root), "--keep", "1"])
        self.assertEqual(code, 2)
        self.assertIn("--yes", err.getvalue())
        self.assertEqual(len(list_runs(self.root)), 3)

        # Interactive "no": nothing removed.
        with (
            patch("retrace.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="no"),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = main(["prune", "--project", str(self.root), "--keep", "1"])
        self.assertEqual(code, 1)
        self.assertIn("Cancelled", out.getvalue())
        self.assertEqual(len(list_runs(self.root)), 3)

        # Interactive "yes": removes and reports the result.
        with (
            patch("retrace.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="yes"),
            redirect_stdout(io.StringIO()) as out,
        ):
            code = main(["prune", "--project", str(self.root), "--keep", "1"])
        self.assertEqual(code, 0)
        self.assertIn("Removed 2 run(s)", out.getvalue())
        self.assertEqual(len(list_runs(self.root)), 1)

        # --yes removes without prompting (for scripts).
        run_manifest(manifest)
        with redirect_stdout(io.StringIO()) as out:
            code = main(["prune", "--project", str(self.root), "--keep", "1", "--yes"])
        self.assertEqual(code, 0)
        self.assertIn("Removed 1 run(s)", out.getvalue())

    def test_list_json_status_and_limit(self) -> None:
        run_manifest(self.passing_manifest())
        run_manifest(self.failing_manifest())
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                ["list", "--project", str(self.root), "--status", "failed", "--json"]
            )
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["status"], "failed")
        self.assertEqual(payload[0]["step_count"], 1)

        out = io.StringIO()
        with redirect_stdout(out):
            main(["list", "--project", str(self.root), "--limit", "1", "--json"])
        self.assertEqual(len(json.loads(out.getvalue())), 1)

    def test_cli_no_logs_and_mcp_privacy_message(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "private-task",
                "steps": [
                    {
                        "id": "say",
                        "run": py_command("print('PRIVATE OUTPUT')"),
                    }
                ],
            }
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["run", str(manifest), "--no-logs"])
        self.assertEqual(code, 0, stderr.getvalue())
        run = list_runs(self.root)[0]
        self.assertIs(run["logs_recorded"], False)
        log_path = (
            self.root
            / ".retrace"
            / "runs"
            / run["run_id"]
            / run["steps"][0]["stdout_path"]
        )
        self.assertEqual(log_path.read_bytes(), b"")

        response = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "retrace_read_log",
                    "arguments": {
                        "run_id": run["run_id"],
                        "step": "say",
                        "stream": "stdout",
                    },
                },
            },
            self.root,
        )
        self.assertTrue(response["result"]["isError"])
        self.assertIn("privacy mode", response["result"]["content"][0]["text"])

    def test_mcp_protocol_and_read_only_tools(self) -> None:
        run = run_manifest(self.passing_manifest("hello mcp world"))
        default_project = self.root

        init_response = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
            },
            default_project,
        )
        self.assertEqual(init_response["result"]["serverInfo"]["name"], "retrace")
        self.assertEqual(init_response["result"]["protocolVersion"], "2025-06-18")

        tools = handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, default_project
        )
        names = {tool["name"] for tool in tools["result"]["tools"]}
        self.assertEqual(
            names,
            {
                "retrace_list_runs",
                "retrace_get_run",
                "retrace_diff_runs",
                "retrace_search_runs",
                "retrace_read_log",
                "retrace_failure_context",
                "retrace_verify_run",
                "retrace_stats",
            },
        )

        listed = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "retrace_list_runs", "arguments": {}},
            },
            default_project,
        )
        listed_payload = json.loads(listed["result"]["content"][0]["text"])
        self.assertEqual(listed_payload["runs"][0]["run_id"], run["run_id"])

        searched = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "retrace_search_runs",
                    "arguments": {"query": "hello mcp"},
                },
            },
            default_project,
        )
        self.assertEqual(
            json.loads(searched["result"]["content"][0]["text"])["total"], 1
        )

        got = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "retrace_get_run",
                    "arguments": {"run_id": run["run_id"]},
                },
            },
            default_project,
        )
        self.assertEqual(
            json.loads(got["result"]["content"][0]["text"])["run_id"], run["run_id"]
        )

        read_log = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "retrace_read_log",
                    "arguments": {
                        "run_id": run["run_id"],
                        "step": "say",
                        "stream": "stdout",
                        "max_chars": 5,
                    },
                },
            },
            default_project,
        )
        log_payload = json.loads(read_log["result"]["content"][0]["text"])
        self.assertEqual(log_payload["step"], "say")
        self.assertEqual(log_payload["text"], "hello")
        self.assertTrue(log_payload["truncated"])

        read_log_tail = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "retrace_read_log",
                    "arguments": {
                        "run_id": run["run_id"],
                        "step": 1,
                        "tail": True,
                        "max_chars": 6,
                    },
                },
            },
            default_project,
        )
        tail_payload = json.loads(read_log_tail["result"]["content"][0]["text"])
        self.assertEqual(tail_payload["text"], "world\n")
        self.assertTrue(tail_payload["truncated"])

        missing_step = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "retrace_read_log",
                    "arguments": {"run_id": run["run_id"], "step": "missing"},
                },
            },
            default_project,
        )
        self.assertTrue(missing_step["result"]["isError"])
        self.assertIn("step not found", missing_step["result"]["content"][0]["text"])

        bad_args = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "retrace_list_runs", "arguments": {"nope": 1}},
            },
            default_project,
        )
        self.assertTrue(bad_args["result"]["isError"])
        self.assertIn("unknown argument", bad_args["result"]["content"][0]["text"])

        unknown = handle_message(
            {"jsonrpc": "2.0", "id": 7, "method": "no/such"}, default_project
        )
        self.assertEqual(unknown["error"]["code"], -32601)
        # Notifications get no response.
        self.assertIsNone(
            handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                default_project,
            )
        )

        stdin = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "id": 8, "method": "ping"})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
            + "\n"
        )
        stdout = io.StringIO()
        self.assertEqual(serve(default_project, stdin=stdin, stdout=stdout), 0)
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([line["id"] for line in lines], [8, 9])
        self.assertEqual(lines[0]["result"], {})


if __name__ == "__main__":
    unittest.main()


class RetraceStateHardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _manifest(self, project: Path) -> Path:
        manifest = project / "retrace.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": "hardening",
                    "steps": [{"id": "say", "run": py_command("print('ok')")}],
                }
            ),
            encoding="utf-8",
        )
        return manifest

    def test_symlinked_state_directories_are_rejected(self) -> None:
        project = self.root / "project"
        project.mkdir()
        manifest = self._manifest(project)
        outside = self.root / "outside"
        outside.mkdir()
        os.symlink(outside, project / ".retrace", target_is_directory=True)
        with self.assertRaises(RetraceError):
            run_manifest(manifest)
        with self.assertRaises(RetraceError):
            prune_runs(project, keep=1)
        self.assertEqual(list(outside.iterdir()), [])

        (project / ".retrace").unlink()
        state = project / ".retrace"
        state.mkdir()
        os.symlink(outside, state / "runs", target_is_directory=True)
        with self.assertRaises(RetraceError):
            run_manifest(manifest)
        with self.assertRaises(RetraceError):
            prune_runs(project, keep=1)
        self.assertEqual(list(outside.iterdir()), [])

    def test_init_project_refuses_symlink_manifest_and_state(self) -> None:
        project = self.root / "new-project"
        project.mkdir()
        target = self.root / "target.json"
        target.write_text("keep me", encoding="utf-8")
        os.symlink(target, project / "retrace.json")
        with self.assertRaises(RetraceError):
            init_project(project)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep me")

        (project / "retrace.json").unlink()
        outside = self.root / "outside"
        outside.mkdir()
        os.symlink(outside, project / ".retrace", target_is_directory=True)
        with self.assertRaises(RetraceError):
            init_project(project)
        self.assertEqual(list(outside.iterdir()), [])

    def test_write_json_refuses_symlink_temp_file(self) -> None:
        victim = self.root / "victim.txt"
        victim.write_text("safe", encoding="utf-8")
        tmp = self.root / "data.json.tmp"
        os.symlink(victim, tmp)
        with self.assertRaises(RetraceError):
            write_json(self.root / "data.json", {"a": 1})
        self.assertEqual(victim.read_text(encoding="utf-8"), "safe")
        self.assertFalse((self.root / "data.json").exists())
