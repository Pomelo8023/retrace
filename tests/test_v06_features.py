from __future__ import annotations

import io
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.completions import COMMAND_OPTIONS, COMMANDS
from retrace.core import (
    RetraceError,
    branch_from,
    diff_runs,
    list_runs,
    normalize_labels,
    rerun_from,
    run_manifest,
    run_summary,
)
from retrace.redact import build_rules, redact_file, redact_text
from retrace.ui_server import create_ui_server
from retrace.watch import watch_manifest, watched_files


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class RetraceV06Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manifest_path = self.root / "retrace.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_manifest(self, data: dict) -> Path:
        self.manifest_path.write_text(json.dumps(data), encoding="utf-8")
        return self.manifest_path

    def simple_manifest(self, text: str = "hello", labels: dict | None = None) -> Path:
        data = {
            "name": "labels-demo",
            "steps": [{"id": "say", "run": py_command(f"print({text!r})")}],
        }
        if labels is not None:
            data["labels"] = labels
        return self.write_manifest(data)

    def test_labels_validation_and_cli_filters(self) -> None:
        manifest = self.simple_manifest(labels={"env": "dev"})
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "run",
                    str(manifest),
                    "--label",
                    "stage=first",
                    "--tag",
                    "team=core",
                ]
            )
        self.assertEqual(code, 0)
        run = list_runs(self.root)[0]
        self.assertEqual(
            run["labels"], {"env": "dev", "stage": "first", "team": "core"}
        )
        self.assertEqual(run_summary(run)["labels"], run["labels"])

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "list",
                    "--project",
                    str(self.root),
                    "--label",
                    "stage=first",
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out.getvalue())), 1)

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "list",
                    "--project",
                    str(self.root),
                    "--label",
                    "stage=other",
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), [])

        with self.assertRaises(RetraceError):
            normalize_labels({"bad key": "x"})
        with self.assertRaises(RetraceError):
            normalize_labels({"ok": "line1\nline2"})
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(["run", str(manifest), "--label", "missing-equals"]), 2
            )
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", str(manifest), "--label", "bad key=x"]), 2)

    def test_branch_inherits_labels_and_records_lineage(self) -> None:
        manifest = self.simple_manifest(labels={"env": "dev"})
        parent = run_manifest(manifest, labels={"stage": "first", "team": "core"})

        branch = branch_from(
            self.root,
            parent["run_id"],
            reason="try a safer flag",
            labels={"stage": "second"},
            redact_patterns=None,
        )
        self.assertEqual(branch["parent_run_id"], parent["run_id"])
        self.assertEqual(branch["branch_reason"], "try a safer flag")
        self.assertEqual(
            branch["labels"], {"env": "dev", "stage": "second", "team": "core"}
        )

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "branch",
                    parent["run_id"],
                    "--project",
                    str(self.root),
                    "--reason",
                    "cli branch",
                    "--label",
                    "stage=third",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("Branched from", out.getvalue())
        cli_branch = list_runs(self.root)[0]
        self.assertEqual(cli_branch["parent_run_id"], parent["run_id"])
        self.assertEqual(cli_branch["branch_reason"], "cli branch")
        self.assertEqual(cli_branch["labels"]["stage"], "third")

        rerun = rerun_from(
            self.root,
            parent["run_id"],
            "say",
            reason="partial rerun",
            labels={"stage": "fourth"},
        )
        self.assertEqual(rerun["parent_run_id"], parent["run_id"])
        self.assertEqual(rerun["branch_reason"], "partial rerun")
        self.assertEqual(rerun["labels"]["env"], "dev")
        self.assertEqual(rerun["labels"]["stage"], "fourth")

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["show", parent["run_id"], "--project", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("Labels: env=dev, stage=first, team=core", out.getvalue())

        diff = diff_runs(self.root, parent["run_id"], branch["run_id"])
        self.assertTrue(diff["identical"])
        changed_keys = {item["key"]: item for item in diff["label_changes"]}
        self.assertEqual(changed_keys["stage"]["left"], "first")
        self.assertEqual(changed_keys["stage"]["right"], "second")

        out = io.StringIO()
        with redirect_stdout(out):
            main(
                [
                    "diff",
                    parent["run_id"],
                    branch["run_id"],
                    "--project",
                    str(self.root),
                ]
            )
        self.assertIn("label.stage", out.getvalue())

    def test_redaction_hides_secrets_from_command_logs_and_manifest(self) -> None:
        secret = "supersecret123"
        github_token = "ghp_" + "A" * 30
        code = (
            f"import sys; print('token={secret} {github_token} CUSTOM-42'); "
            f"print('url=https://alice:hunter2@example.com', file=sys.stderr)"
        )
        manifest = self.write_manifest(
            {
                "name": "redact-demo",
                "redact": [r"CUSTOM-\d+"],
                "steps": [{"id": "leak", "run": py_command(code)}],
            }
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")
        run_dir = self.root / ".retrace" / "runs" / run["run_id"]
        run_text = (run_dir / "run.json").read_text(encoding="utf-8")
        manifest_text = (run_dir / "manifest.json").read_text(encoding="utf-8")
        stdout_text = (run_dir / "steps" / "00-leak" / "stdout.log").read_text(
            encoding="utf-8"
        )
        stderr_text = (run_dir / "steps" / "00-leak" / "stderr.log").read_text(
            encoding="utf-8"
        )
        for text in (run_text, manifest_text, stdout_text, stderr_text):
            self.assertNotIn(secret, text)
            self.assertNotIn(github_token, text)
        for text in (run_text, manifest_text, stdout_text):
            self.assertNotIn("CUSTOM-42", text)
            self.assertIn("[REDACTED]", text)
        self.assertNotIn("hunter2", stderr_text)
        self.assertNotIn("alice", stderr_text)
        self.assertIn("[REDACTED]", stderr_text)
        saved_manifest = json.loads(manifest_text)
        self.assertEqual(saved_manifest["redact"], [r"CUSTOM-\d+"])

        # Branching from a redacted run still works with the saved manifest.
        branch = branch_from(self.root, run["run_id"], reason="after redaction")
        self.assertEqual(branch["status"], "passed")
        branch_stdout = (
            self.root
            / ".retrace"
            / "runs"
            / branch["run_id"]
            / "steps"
            / "00-leak"
            / "stdout.log"
        ).read_text(encoding="utf-8")
        self.assertNotIn(secret, branch_stdout)

        rules = build_rules()
        cleaned = redact_text(
            "password=hunter2 Bearer abcdefghijklmnop https://alice:pw12345@example.com",
            rules,
        )
        self.assertNotIn("hunter2", cleaned)
        self.assertNotIn("abcdefghijklmnop", cleaned)
        self.assertNotIn("pw12345", cleaned)
        self.assertIn("[REDACTED]", cleaned)

        with self.assertRaises(RetraceError):
            run_manifest(manifest, redact_patterns=["["])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", str(manifest), "--redact", "["]), 2)

    def test_watch_reruns_when_input_changes_and_cli_once(self) -> None:
        input_file = self.root / "input.txt"
        input_file.write_text("one", encoding="utf-8")
        manifest = self.write_manifest(
            {
                "name": "watch-demo",
                "steps": [
                    {
                        "id": "show",
                        "run": py_command(
                            "from pathlib import Path; print(Path('input.txt').read_text())"
                        ),
                        "inputs": ["input.txt"],
                    }
                ],
            }
        )
        root, paths = watched_files(manifest)
        self.assertEqual(root, self.root.resolve())
        self.assertIn(input_file.resolve(), paths)

        events = []

        def sleep_and_modify(_seconds: float) -> None:
            input_file.write_text("changed!", encoding="utf-8")

        result = watch_manifest(
            manifest,
            interval=0.05,
            max_polls=1,
            sleep_fn=sleep_and_modify,
            on_run=lambda run, changed: events.append((run, changed)),
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(len(events), 1)
        self.assertIn(str(input_file.resolve()), events[0][1])
        self.assertEqual(result[0]["project"], "watch-demo")

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "watch",
                    str(manifest),
                    "--run-immediately",
                    "--max-runs",
                    "1",
                    "--interval",
                    "0.05",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("[initial]", out.getvalue())
        self.assertEqual(len(list_runs(self.root)), 2)

        with self.assertRaises(RetraceError):
            watch_manifest(manifest, interval=0, on_run=lambda *_: None)

    def test_shell_completion_scripts(self) -> None:
        for shell, marker in (
            ("bash", "complete -F _retrace retrace"),
            ("zsh", "compdef _retrace retrace"),
            ("fish", "complete -c retrace"),
            ("powershell", "Register-ArgumentCompleter"),
        ):
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["completion", shell])
            self.assertEqual(code, 0)
            self.assertIn(marker, out.getvalue())
            self.assertIn("branch", out.getvalue())

    def test_redaction_preserves_non_utf8_bytes(self) -> None:
        code = (
            r"import sys; sys.stdout.buffer.write("
            r"b'GBK:\xc4\xe3\xba\xc3\xff\xfe token=supersecret123\n')"
        )
        manifest = self.write_manifest(
            {"name": "bytes-demo", "steps": [{"id": "bytes", "run": py_command(code)}]}
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")
        log = (
            self.root
            / ".retrace"
            / "runs"
            / run["run_id"]
            / "steps"
            / "00-bytes"
            / "stdout.log"
        )
        data = log.read_bytes()
        self.assertIn(b"GBK:\xc4\xe3\xba\xc3\xff\xfe", data)
        self.assertNotIn(b"supersecret123", data)
        self.assertIn(b"token=[REDACTED]", data)
        self.assertFalse(log.with_name("stdout.log.redact.tmp").exists())

    def test_redaction_covers_cwd_manifest_name_and_artifact_paths(self) -> None:
        (self.root / "token=abcdef123456_dir").mkdir()
        (self.root / "token=abcdef123456.txt").write_text("ok", encoding="utf-8")
        manifest = self.write_manifest(
            {
                "name": "name token=abcdef123456",
                "steps": [
                    {
                        "id": "s",
                        "run": py_command("print('ok')"),
                        "cwd": "token=abcdef123456_dir",
                        "inputs": ["token=abcdef123456.txt"],
                    }
                ],
            }
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")
        self.assertNotIn("abcdef123456", json.dumps(run, ensure_ascii=False))
        self.assertEqual(run["project"], "name token=[REDACTED]")
        step = run["steps"][0]
        self.assertEqual(step["cwd"], "token=[REDACTED]")
        self.assertEqual(step["inputs"][0]["path"], "token=[REDACTED]")

    def test_watch_tracks_missing_declared_input(self) -> None:
        missing = self.root / "later.txt"
        manifest = self.write_manifest(
            {
                "name": "watch-missing",
                "steps": [
                    {
                        "id": "s",
                        "run": py_command("print('ok')"),
                        "inputs": ["later.txt"],
                    }
                ],
            }
        )
        _, paths = watched_files(manifest)
        self.assertIn(missing.resolve(), paths)
        events = []

        def create_input(_seconds: float) -> None:
            missing.write_text("now exists", encoding="utf-8")

        result = watch_manifest(
            manifest,
            interval=0.05,
            max_polls=1,
            sleep_fn=create_input,
            on_run=lambda run, changed: events.append((run, changed)),
        )
        self.assertEqual(len(result), 1)
        self.assertIn(str(missing.resolve()), events[0][1])

    def test_watch_survives_manifest_becoming_invalid_after_run(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "watch-broken",
                "steps": [
                    {
                        "id": "s",
                        "run": py_command("print('ok')"),
                        "inputs": ["input.txt"],
                    }
                ],
            }
        )
        input_file = self.root / "input.txt"
        input_file.write_text("initial", encoding="utf-8")

        def corrupting_run(_path):
            manifest.write_text("{ broken", encoding="utf-8")
            return {"run_id": "fake", "status": "passed"}

        errors = []
        events = []
        with mock.patch("retrace.watch.run_manifest", side_effect=corrupting_run):
            result = watch_manifest(
                manifest,
                interval=0.05,
                run_immediately=True,
                max_polls=1,
                sleep_fn=lambda _seconds: None,
                on_run=lambda run, changed: events.append((run, changed)),
                on_error=errors.append,
            )
        self.assertEqual(len(result), 1)
        self.assertEqual(len(events), 1)
        self.assertTrue(errors)
        self.assertTrue(any("JSON" in message for message in errors))

    def test_shell_completion_scripts_are_valid_and_command_specific(self) -> None:
        scripts = {}
        for shell in ("bash", "zsh", "fish", "powershell"):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["completion", shell]), 0)
            scripts[shell] = out.getvalue()
        self.assertNotIn("{{", scripts["zsh"])
        self.assertNotIn("}}", scripts["zsh"])
        self.assertIn("_retrace() {", scripts["zsh"])
        self.assertIn("compdef _retrace retrace", scripts["zsh"])
        self.assertIn("watch) _arguments", scripts["zsh"])
        self.assertIn("--max-runs[", scripts["zsh"])
        self.assertIn("--from[", scripts["zsh"])

        bash_watch = scripts["bash"].split("    watch)", 1)[1].split("      ;;", 1)[0]
        self.assertIn("--max-runs", bash_watch)
        self.assertNotIn("--dry-run", bash_watch)
        self.assertIn(
            "--dry-run", scripts["bash"].split("    run)", 1)[1].split("      ;;", 1)[0]
        )
        self.assertIn(
            "'watch' = @('--path', '--interval', '--run-immediately', '--max-runs')",
            scripts["powershell"],
        )
        self.assertIn(
            "complete -c retrace -n '__fish_seen_subcommand_from watch' -l max-runs",
            scripts["fish"],
        )
        for shell in sorted(COMMAND_OPTIONS):
            self.assertIn(shell, COMMANDS)

        for shell in ("bash", "zsh"):
            executable = shutil.which(shell)
            if not executable:
                continue
            script_path = self.root / f"completion.{shell}"
            script_path.write_text(scripts[shell], encoding="utf-8")
            result = subprocess.run(
                [executable, "-n", str(script_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_dry_run_validates_flags_and_shows_timeout(self) -> None:
        manifest = self.write_manifest(
            {
                "name": "dry-demo",
                "steps": [
                    {
                        "id": "s",
                        "run": py_command("print('should not run')"),
                        "timeout_seconds": 5,
                    }
                ],
            }
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "run",
                    str(manifest),
                    "--dry-run",
                    "--label",
                    "stage=x",
                    "--redact",
                    r"SECRET-\d+",
                ]
            )
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("timeout=5s", text)
        self.assertIn("Labels: stage=x", text)
        self.assertIn("no run record written", text)
        self.assertEqual(list_runs(self.root), [])

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(["run", str(manifest), "--dry-run", "--label", "bad key=x"]), 2
            )
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                main(["run", str(manifest), "--dry-run", "--redact", "["]), 2
            )

    def test_redaction_streams_large_files_without_corrupting_bytes(self) -> None:
        log_path = self.root / "large.log"
        log_path.write_bytes(
            b"GBK:\xc4\xe3\xba\xc3\xff\xfe\nsecond line\npassword=supersecret123\n"
        )
        with mock.patch("retrace.redact.STREAM_REDACT_THRESHOLD", 0):
            redact_file(log_path, build_rules())
        data = log_path.read_bytes()
        self.assertIn(b"GBK:\xc4\xe3\xba\xc3\xff\xfe", data)
        self.assertIn(b"second line", data)
        self.assertNotIn(b"supersecret123", data)
        self.assertIn(b"password=[REDACTED]", data)
        self.assertFalse(log_path.with_name("large.log.redact.tmp").exists())

        unchanged = self.root / "unchanged.log"
        original = b"plain \xc4\xe3 bytes\r\n"
        unchanged.write_bytes(original)
        with mock.patch("retrace.redact.STREAM_REDACT_THRESHOLD", 0):
            redact_file(unchanged, build_rules())
        self.assertEqual(unchanged.read_bytes(), original)
        self.assertFalse(unchanged.with_name("unchanged.log.redact.tmp").exists())

    def test_cli_parser_options_match_completions(self) -> None:
        import argparse

        from retrace.cli import build_parser
        from retrace.completions import COMMAND_OPTIONS, COMMANDS

        parser = build_parser()
        subparsers = next(
            action
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        )
        choices = subparsers.choices
        self.assertEqual(set(choices), set(COMMANDS.split()))
        self.assertEqual(set(choices), set(COMMAND_OPTIONS))
        for command, command_parser in choices.items():
            actual = sorted(
                {
                    option
                    for action in command_parser._actions
                    for option in action.option_strings
                    if option not in ("-h", "--help")
                }
            )
            self.assertEqual(
                actual,
                sorted(COMMAND_OPTIONS[command]),
                f"completion options out of sync for {command}",
            )

    def test_watch_survives_transient_manifest_errors(self) -> None:
        input_file = self.root / "input.txt"
        input_file.write_text("one", encoding="utf-8")
        manifest = self.write_manifest(
            {
                "name": "watch-errors",
                "steps": [
                    {
                        "id": "s",
                        "run": py_command(
                            "from pathlib import Path; print(Path('input.txt').read_text())"
                        ),
                        "inputs": ["input.txt"],
                    }
                ],
            }
        )
        events = []
        errors = []
        sleeps = {"count": 0}
        original_manifest = manifest.read_text(encoding="utf-8")

        def sleep_fn(_seconds: float) -> None:
            sleeps["count"] += 1
            if sleeps["count"] == 1:
                manifest.write_text("{ not valid json", encoding="utf-8")
            elif sleeps["count"] == 2:
                manifest.write_text("{ still not valid json", encoding="utf-8")
            elif sleeps["count"] == 3:
                manifest.write_text(original_manifest, encoding="utf-8")
                input_file.write_text("two changed", encoding="utf-8")

        result = watch_manifest(
            manifest,
            interval=0.05,
            max_polls=3,
            sleep_fn=sleep_fn,
            on_run=lambda run, changed: events.append((run, changed)),
            on_error=errors.append,
        )
        self.assertEqual(len(errors), 2)
        self.assertIn("not valid JSON", errors[0])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["status"], "passed")
        self.assertEqual(len(events), 1)
        self.assertTrue(any(path.endswith("input.txt") for path in events[0][1]))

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
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_ui_diff_endpoint(self) -> None:
        manifest = self.simple_manifest("one")
        left = run_manifest(manifest)
        manifest = self.simple_manifest("two")
        right = run_manifest(manifest)
        with self.server() as base:
            with urllib.request.urlopen(
                base + f"/api/runs/{left['run_id']}/diff/{right['run_id']}",
                timeout=5,
            ) as response:
                data = json.loads(response.read())
            self.assertFalse(data["identical"])
            self.assertEqual(data["steps"]["changed"][0]["id"], "say")
            self.assertIn("label_changes", data)

            with urllib.request.urlopen(
                base + f"/api/runs/{left['run_id']}/diff/{left['run_id']}",
                timeout=5,
            ) as response:
                same = json.loads(response.read())
            self.assertTrue(same["identical"])


if __name__ == "__main__":
    unittest.main()
