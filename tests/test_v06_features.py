from __future__ import annotations

import io
import json
import shlex
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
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
from retrace.redact import build_rules, redact_text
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
