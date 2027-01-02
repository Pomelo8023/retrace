import io
import json
import os
import shlex
import socket
import stat
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.core import (
    RetraceError,
    load_run,
    prune_runs,
    run_directory,
    run_manifest,
    write_json,
)
from retrace.doctor import run_doctor
from retrace.mcp import build_mcp_server_config, handle_message
from retrace.notify import normalize_notify_targets
from retrace.search import search_runs
from retrace.triage import failure_context, guard_status, last_good_context
from retrace.ui_server import create_ui_server


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


def write_manifest(root: Path, data: dict) -> Path:
    path = root / "retrace.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class _Webhook:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except ValueError:
                    payload = {"raw": raw.decode("utf-8", errors="replace")}
                outer.messages.append(
                    {
                        "path": self.path,
                        "payload": payload,
                        "headers": dict(self.headers),
                    }
                )
                self.send_response(204)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/hook"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class RetraceV012Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_search_reads_log_tail_beyond_old_256k_window(self) -> None:
        manifest = write_manifest(
            self.root,
            {
                "name": "long-log",
                "steps": [
                    {
                        "id": "emit",
                        "run": py_command("print('x' * 300000 + 'tail-needle-42')"),
                    }
                ],
            },
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")
        result = search_runs(self.root, "tail-needle-42")
        self.assertEqual(result["total"], 1)
        self.assertIn("tail-needle-42", result["results"][0]["matches"][0]["snippet"])

    def test_search_finds_term_across_chunk_boundary(self) -> None:
        manifest = write_manifest(
            self.root,
            {
                "name": "boundary",
                "steps": [{"id": "emit", "run": py_command("print('ok')")}],
            },
        )
        run = run_manifest(manifest)
        step_dir = run_directory(self.root, run) / "steps" / "00-emit"
        log = step_dir / "stdout.log"
        log.write_bytes(b"a" * (1024 * 1024 - 4) + b"boundary-marker" + b"b" * 10)
        result = search_runs(self.root, "boundary-marker")
        self.assertEqual(result["total"], 1)
        self.assertIn("boundary-marker", result["results"][0]["matches"][0]["snippet"])

    def test_last_good_context_cli_and_markdown_report(self) -> None:
        write_manifest(
            self.root,
            {"name": "nightly", "steps": [{"id": "work", "run": "echo good"}]},
        )
        passed = run_manifest(self.root / "retrace.json")
        write_manifest(
            self.root,
            {
                "name": "nightly",
                "steps": [
                    {
                        "id": "work",
                        "run": py_command(
                            "import sys; print('boom', file=sys.stderr); sys.exit(3)"
                        ),
                    }
                ],
            },
        )
        failed = run_manifest(self.root / "retrace.json")
        self.assertEqual(failed["status"], "failed")

        context = last_good_context(self.root, failed["run_id"])
        self.assertEqual(context["baseline"]["run_id"], passed["run_id"])
        self.assertEqual(context["failed_step"]["id"], "work")
        self.assertEqual(context["failed_step"]["exit_code"], 3)
        self.assertFalse(context["highlights"]["identical"])

        payload = failure_context(self.root, failed["run_id"], max_log_chars=200)
        self.assertIn("boom", payload["log_tails"]["stderr"])
        self.assertIn("retrace rerun", " ".join(payload["advice"]))

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "last-good",
                    failed["run_id"],
                    "--project",
                    str(self.root),
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        cli_payload = json.loads(out.getvalue())
        self.assertEqual(cli_payload["baseline"]["run_id"], passed["run_id"])

        md_path = self.root / "report.md"
        with redirect_stdout(io.StringIO()):
            code = main(
                [
                    "report",
                    failed["run_id"],
                    "--last-good",
                    "--format",
                    "md",
                    "-o",
                    str(md_path),
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 0)
        text = md_path.read_text(encoding="utf-8")
        self.assertIn("# Retrace 运行报告", text)
        self.assertIn("boom", text)
        self.assertIn(passed["run_id"], text)
        self.assertIn("与基线运行对比", text)

    def test_last_good_ui_endpoint(self) -> None:
        write_manifest(
            self.root,
            {"name": "ui-task", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        passed = run_manifest(self.root / "retrace.json")
        write_manifest(
            self.root,
            {"name": "ui-task", "steps": [{"id": "s", "run": "exit 7"}]},
        )
        failed = run_manifest(self.root / "retrace.json")
        server = create_ui_server(self.root, port=0, quiet=True)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            with urllib.request.urlopen(
                f"{base}/api/runs/{failed['run_id']}/last-good", timeout=5
            ) as response:
                data = json.load(response)
            self.assertEqual(data["baseline"]["run_id"], passed["run_id"])
            self.assertEqual(data["diff"]["right"]["run_id"], failed["run_id"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_notifications_on_failure_and_recovery_best_effort(self) -> None:
        with _Webhook() as webhook:
            manifest = write_manifest(
                self.root,
                {
                    "name": "notify-task",
                    "notify": webhook.url,
                    "steps": [{"id": "s", "run": "exit 2"}],
                },
            )
            failed = run_manifest(manifest)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(len(webhook.messages), 1)
            self.assertEqual(webhook.messages[0]["payload"]["event"], "failed")
            self.assertIn(
                "command exited with code 2", webhook.messages[0]["payload"]["text"]
            )

            write_manifest(
                self.root,
                {
                    "name": "notify-task",
                    "notify": webhook.url,
                    "steps": [{"id": "s", "run": "echo recovered"}],
                },
            )
            recovered = run_manifest(self.root / "retrace.json")
            self.assertEqual(recovered["status"], "passed")
            self.assertEqual(len(webhook.messages), 2)
            self.assertEqual(webhook.messages[1]["payload"]["event"], "recovered")

        # A dead webhook must never change the recorded run result.
        manifest = write_manifest(
            self.root,
            {
                "name": "dead-webhook",
                "notify": "http://127.0.0.1:9/unreachable",
                "steps": [{"id": "s", "run": "echo ok"}],
            },
        )
        run = run_manifest(manifest)
        self.assertEqual(run["status"], "passed")

        write_manifest(
            self.root,
            {
                "name": "bad-notify",
                "notify": "ftp://example.com/hook",
                "steps": [{"id": "s", "run": "echo ok"}],
            },
        )
        with redirect_stderr(io.StringIO()), self.assertRaises(RetraceError):
            run_manifest(self.root / "retrace.json")

    def test_guard_detects_fresh_and_stale(self) -> None:
        manifest = write_manifest(
            self.root,
            {"name": "guard-task", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        stale = guard_status(self.root, manifest, max_age="1h")
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["status"], "stale")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(["guard", str(manifest), "--max-age", "1h", "--json"]), 1
            )

        run = run_manifest(manifest)
        fresh = guard_status(self.root, manifest, max_age="1h")
        self.assertTrue(fresh["ok"])
        self.assertEqual(fresh["last_success_run_id"], run["run_id"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(["guard", str(manifest), "--max-age", "1h", "--json"]), 0
            )

        # Make the recorded start time old enough to be stale.
        doc = load_run(self.root, run["run_id"])
        doc["started_at"] = "2000-01-01T00:00:00.000Z"
        write_json(run_directory(self.root, run) / "run.json", doc)
        old = guard_status(self.root, manifest, max_age="1h")
        self.assertFalse(old["ok"])

    def test_prune_max_size_and_dry_run(self) -> None:
        ids: list[str] = []
        for index in range(3):
            manifest = write_manifest(
                self.root,
                {
                    "name": f"prune-{index}",
                    "steps": [
                        {
                            "id": "s",
                            "run": py_command(f"print('x' * {60000 + index})"),
                        }
                    ],
                },
            )
            ids.append(run_manifest(manifest)["run_id"])

        preview = prune_runs(self.root, keep=10, max_size_bytes=20000, dry_run=True)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(len(preview["kept"]), 1)
        self.assertEqual(preview["kept"][0], ids[-1])
        self.assertGreater(preview["freed_bytes"], 0)
        self.assertTrue((run_directory(self.root, {"run_id": ids[0]})).is_dir())

        result = prune_runs(self.root, keep=10, max_size_bytes=20000)
        self.assertEqual(result["kept"], [ids[-1]])
        self.assertFalse((run_directory(self.root, {"run_id": ids[0]})).is_dir())

    @unittest.skipIf(os.name == "nt", "POSIX permission bits only")
    def test_posix_state_permissions_are_private(self) -> None:
        manifest = write_manifest(
            self.root,
            {
                "name": "perms",
                "steps": [{"id": "s", "run": "echo hello"}],
            },
        )
        run = run_manifest(manifest)
        state = self.root / ".retrace"
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
        run_dir = run_directory(self.root, run)
        self.assertEqual(stat.S_IMODE(run_dir.stat().st_mode), 0o700)
        run_json = run_dir / "run.json"
        self.assertEqual(stat.S_IMODE(run_json.stat().st_mode), 0o600)
        log = run_dir / "steps" / "00-s" / "stdout.log"
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)

    def test_schedule_prints_cron_and_windows_entries(self) -> None:
        manifest = write_manifest(
            self.root,
            {"name": "Daily Backup", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "schedule",
                    str(manifest),
                    "--at",
                    "03:15",
                    "--notify",
                    "https://example.com/hook",
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["at"], "03:15")
        self.assertEqual(payload["guard_at"], "05:15")
        self.assertIn("15 3 * * *", payload["crontab"][0])
        self.assertIn("15 5 * * *", payload["crontab"][1])
        self.assertIn("--notify https://example.com/hook", payload["crontab"][0])
        self.assertIn("/SC DAILY /ST 03:15", payload["windows_schtasks"][0])
        self.assertIn("Retrace\\Daily-Backup-run", payload["windows_schtasks"][0])
        self.assertIn("guard", payload["windows_schtasks"][1])

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["schedule", str(manifest), "--at", "03:15"])
        self.assertEqual(code, 0)
        self.assertIn("crontab -e", out.getvalue())
        self.assertIn("schtasks /Create", out.getvalue())

        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["schedule", str(manifest), "--at", "25:00"]), 2)

    def test_schedule_and_mcp_use_frozen_executable_prefix(self) -> None:
        manifest = write_manifest(
            self.root,
            {"name": "frozen-task", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        fake_exe = self.root / "Retrace.exe"
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(fake_exe)),
        ):
            config = build_mcp_server_config(self.root)
            self.assertEqual(config["command"], str(fake_exe.resolve()))
            self.assertEqual(config["args"][0], "mcp")
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["schedule", str(manifest), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertIn(str(fake_exe.resolve()), payload["crontab"][0])
        self.assertNotIn("-m retrace", payload["crontab"][0])
        self.assertIn(str(fake_exe.resolve()), payload["windows_schtasks"][0])

    @unittest.skipIf(os.name == "nt", "POSIX permission bits only")
    def test_doctor_warns_and_fixes_loose_state_permissions(self) -> None:
        manifest = write_manifest(
            self.root,
            {"name": "doctor-perms", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        run_manifest(manifest)
        state = self.root / ".retrace"
        runs = state / "runs"
        os.chmod(state, 0o755)
        os.chmod(runs, 0o755)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = int(probe.getsockname()[1])
        report = run_doctor(self.root, port=port)
        checks = {item["name"]: item for item in report["checks"]}
        self.assertEqual(checks["state_permissions"]["status"], "warn")
        self.assertTrue(report["ok"])
        fixed = run_doctor(self.root, port=port, fix=True)
        self.assertIn("tightened .retrace permissions to 0700", fixed["fixes"])
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(runs.stat().st_mode), 0o700)
        fixed_checks = {item["name"]: item for item in fixed["checks"]}
        self.assertEqual(fixed_checks["state_permissions"]["status"], "ok")

    def test_prune_rejects_zero_keep_with_max_size(self) -> None:
        with self.assertRaises(RetraceError):
            prune_runs(self.root, keep=0, max_size_bytes=1000)

    def test_notify_and_search_reject_unsafe_input_boundaries(self) -> None:
        for bad in (
            'https://example.com/hook"x',
            "https://example.com/hook'x",
            "https://example.com/hook\nx",
            "https://example.com/hook\x00x",
        ):
            with self.assertRaises(RetraceError):
                normalize_notify_targets(bad, field="--notify")
        with self.assertRaises(RetraceError):
            search_runs(self.root, "x" * 4097)

    def test_ui_has_last_good_action(self) -> None:
        html = (PROJECT_ROOT / "retrace" / "web" / "index.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("openLastGood", html)
        self.assertIn("对比上次成功", html)

    def test_mcp_failure_context_verify_and_stats(self) -> None:
        write_manifest(
            self.root,
            {"name": "mcp-task", "steps": [{"id": "s", "run": "echo ok"}]},
        )
        passed = run_manifest(self.root / "retrace.json")
        write_manifest(
            self.root,
            {"name": "mcp-task", "steps": [{"id": "s", "run": "exit 4"}]},
        )
        failed = run_manifest(self.root / "retrace.json")
        response = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "retrace_failure_context",
                    "arguments": {"run_id": failed["run_id"]},
                },
            },
            self.root,
        )
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(payload["baseline"]["run_id"], passed["run_id"])
        self.assertEqual(payload["failed_step"]["exit_code"], 4)

        verified = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "retrace_verify_run",
                    "arguments": {"run_id": failed["run_id"]},
                },
            },
            self.root,
        )
        verify_payload = json.loads(verified["result"]["content"][0]["text"])
        self.assertTrue(verify_payload["ok"])

        stats = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "retrace_stats", "arguments": {}},
            },
            self.root,
        )
        stats_payload = json.loads(stats["result"]["content"][0]["text"])
        self.assertEqual(stats_payload["total_runs"], 2)


if __name__ == "__main__":
    unittest.main()
