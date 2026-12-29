from __future__ import annotations

import io
import json
import re
import shlex
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.cli import main
from retrace.core import RetraceError, run_directory, run_manifest
from retrace.report import render_report
from retrace.ui_server import create_ui_server


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class ReportCompareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.left = self.make_run("left-task", "LEFT-VALUE", {"stage": "first"})
        self.right = self.make_run("right-task", "RIGHT-VALUE", {"stage": "second"})

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_run(self, name: str, text: str, labels: dict) -> dict:
        manifest = self.root / f"{name}.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": name,
                    "labels": labels,
                    "steps": [{"id": "say", "run": py_command(f"print({text!r})")}],
                }
            ),
            encoding="utf-8",
        )
        return run_manifest(manifest)

    def payload_from_html(self, path: Path) -> dict:
        html = path.read_text(encoding="utf-8")
        match = re.search(
            r"window\.__RETRACE_STATIC__ = (.*?);</script>", html, re.DOTALL
        )
        self.assertIsNotNone(match)
        return json.loads(match.group(1))

    def test_compare_report_payload_and_cli(self) -> None:
        left_id = self.left["run_id"]
        right_id = self.right["run_id"]
        output = self.root / "compare.html"
        target = render_report(self.root, left_id, output, compare_id=right_id)
        self.assertEqual(target, output.resolve())
        payload = self.payload_from_html(target)
        self.assertEqual(payload["diffPair"], [left_id, right_id])
        self.assertFalse(payload["diff"]["identical"])
        self.assertIn("label_changes", payload["diff"])
        self.assertEqual(
            {item["run_id"] for item in payload["runsPayload"]["runs"]},
            {left_id, right_id},
        )
        self.assertEqual(set(payload["runs"]), {left_id, right_id})
        self.assertIn(left_id, payload["logs"])
        self.assertIn(right_id, payload["logs"])
        self.assertIn("LEFT-VALUE", payload["logs"][left_id]["0"]["stdout"]["text"])
        self.assertIn("RIGHT-VALUE", payload["logs"][right_id]["0"]["stdout"]["text"])

        cli_output = self.root / "cli-compare.html"
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "report",
                    left_id,
                    "--compare",
                    right_id,
                    "-o",
                    str(cli_output),
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("Compare report", out.getvalue())
        self.assertTrue(cli_output.is_file())

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(
                [
                    "report",
                    left_id,
                    "--compare",
                    left_id,
                    "--project",
                    str(self.root),
                ]
            )
        self.assertEqual(code, 2)

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["report", "--compare", right_id, "--project", str(self.root)])
        self.assertEqual(code, 2)

        right_run_dir = run_directory(self.root, self.right)
        with self.assertRaises(RetraceError):
            render_report(
                self.root,
                left_id,
                right_run_dir / "compare.html",
                compare_id=right_id,
            )

    def test_ui_diff_report_endpoint(self) -> None:
        left_id = self.left["run_id"]
        right_id = self.right["run_id"]
        server = create_ui_server(self.root, port=0, quiet=True)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            with urllib.request.urlopen(
                base + f"/api/runs/{left_id}/diff/{right_id}/report", timeout=10
            ) as response:
                body = response.read().decode("utf-8")
                self.assertIn(
                    "attachment", response.headers.get("Content-Disposition", "")
                )
            payload = self.payload_from_html_text(body)
            self.assertEqual(payload["diffPair"], [left_id, right_id])
            self.assertFalse(payload["diff"]["identical"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def payload_from_html_text(self, html: str) -> dict:
        match = re.search(
            r"window\.__RETRACE_STATIC__ = (.*?);</script>", html, re.DOTALL
        )
        self.assertIsNotNone(match)
        return json.loads(match.group(1))


if __name__ == "__main__":
    unittest.main()
