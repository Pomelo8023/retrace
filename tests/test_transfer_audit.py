from __future__ import annotations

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
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from retrace.audit import scan_run
from retrace.cli import main
from retrace.core import RetraceError, export_run, import_run, list_runs, run_manifest
from retrace.desktop import DesktopApp, create_desktop_server
from retrace.redact import build_rules, redact_structure, redact_text


def py_command(code: str) -> str:
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


class TransferAndAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        self.target = self.root / "target"
        self.source.mkdir()
        self.target.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_run(self, project: Path, text: str = "hello") -> dict:
        manifest = project / "retrace.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": "transfer-demo",
                    "steps": [{"id": "say", "run": py_command(f"print({text!r})")}],
                }
            ),
            encoding="utf-8",
        )
        return run_manifest(manifest)

    def test_export_import_round_trip_and_replace(self) -> None:
        run = self.make_run(self.source, "from-source")
        run_id = run["run_id"]
        bundle = export_run(self.source, run_id, self.root / "bundle.zip")

        imported = import_run(self.target, bundle)
        self.assertEqual(imported["run_id"], run_id)
        self.assertEqual([item["run_id"] for item in list_runs(self.target)], [run_id])
        log = (
            self.target / ".retrace" / "runs" / run_id / run["steps"][0]["stdout_path"]
        )
        self.assertIn("from-source", log.read_text(encoding="utf-8"))

        with self.assertRaises(RetraceError):
            import_run(self.target, bundle)
        replaced = import_run(self.target, bundle, replace=True)
        self.assertEqual(replaced["run_id"], run_id)

    def test_import_rejects_unsafe_archives(self) -> None:
        unsafe = self.root / "unsafe.zip"
        with zipfile.ZipFile(unsafe, "w") as archive:
            archive.writestr("../evil.txt", "nope")
        with self.assertRaises(RetraceError):
            import_run(self.target, unsafe)

        symlink = self.root / "symlink.zip"
        with zipfile.ZipFile(symlink, "w") as archive:
            info = zipfile.ZipInfo("run-1/run.json")
            info.external_attr = 0o120777 << 16
            archive.writestr(info, "{}")
        with self.assertRaises(RetraceError):
            import_run(self.target, symlink)

        missing = self.root / "missing.zip"
        with zipfile.ZipFile(missing, "w") as archive:
            archive.writestr("run-1/other.txt", "x")
        with self.assertRaises(RetraceError):
            import_run(self.target, missing)

        escaping = self.root / "escape-path.zip"
        bad_run = {
            "schema_version": 1,
            "run_id": "20261229T000000Z-000001",
            "retrace_version": "0.9.0",
            "project": "x",
            "status": "passed",
            "steps": [
                {
                    "id": "s",
                    "index": 0,
                    "status": "passed",
                    "stdout_path": "../../outside.log",
                }
            ],
        }
        with zipfile.ZipFile(escaping, "w") as archive:
            archive.writestr(
                f"{bad_run['run_id']}/run.json",
                json.dumps(bad_run),
            )
        with self.assertRaises(RetraceError):
            import_run(self.target, escaping)

    def test_cli_import_and_scan(self) -> None:
        run = self.make_run(self.source, "share-me")
        run_id = run["run_id"]
        bundle = export_run(self.source, run_id, self.root / "bundle.zip")

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["import", str(bundle), "--project", str(self.target)])
        self.assertEqual(code, 0)
        self.assertIn("Imported", out.getvalue())

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["import", str(bundle), "--project", str(self.target)])
        self.assertEqual(code, 2)

        # Simulate an old or third-party run whose log was never redacted.
        log_path = (
            self.target / ".retrace" / "runs" / run_id / run["steps"][0]["stdout_path"]
        )
        secret = "supersecret123456"
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"password={secret}\n")

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["scan", "--project", str(self.target), "--json"])
        self.assertEqual(code, 1)
        payload = out.getvalue()
        self.assertNotIn(secret, payload)
        report = json.loads(payload)[0]
        self.assertFalse(report["clean"])
        self.assertGreaterEqual(report["total_matches"], 1)
        self.assertEqual(report["findings"][0]["file"], run["steps"][0]["stdout_path"])

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = main(
                [
                    "export",
                    run_id,
                    "-o",
                    str(self.root / "out.zip"),
                    "--project",
                    str(self.target),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("possible secret", err.getvalue())
        self.assertNotIn(secret, err.getvalue())

        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["scan", "--project", str(self.target), "--fix", "--json"])
        self.assertEqual(code, 0)
        fixed = json.loads(out.getvalue())[0]
        self.assertTrue(fixed["ok"])
        self.assertEqual(fixed["remaining_matches"], 0)
        self.assertNotIn(secret, log_path.read_text(encoding="utf-8"))
        self.assertIn("[REDACTED]", log_path.read_text(encoding="utf-8"))

        with redirect_stdout(io.StringIO()):
            code = main(["scan", "--project", str(self.target)])
        self.assertEqual(code, 0)

    def test_scan_handles_quoted_json_fields_and_structure(self) -> None:
        rules = build_rules()
        cleaned = redact_text('{"password": "supersecret123"}', rules)
        self.assertEqual(cleaned, '{"password": "[REDACTED]"}')
        self.assertEqual(
            redact_structure({"token": "abc123456", "name": "ok"})["token"],
            "[REDACTED]",
        )

        run = self.make_run(self.target)
        manifest = self.target / ".retrace" / "runs" / run["run_id"] / "manifest.json"
        manifest.write_text(
            '{"name": "x", "password": "supersecret123"}\n', encoding="utf-8"
        )
        report = scan_run(self.target, run["run_id"], fix=True)
        self.assertTrue(report["ok"])
        text = manifest.read_text(encoding="utf-8")
        self.assertNotIn("supersecret123", text)
        json.loads(text)


class DesktopImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.workspace = root / "workspace"
        self.external = root / "external"
        self.external.mkdir()
        manifest = self.external / "retrace.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": "imported-demo",
                    "steps": [{"id": "say", "run": py_command("print('imported')")}],
                }
            ),
            encoding="utf-8",
        )
        self.run = run_manifest(manifest)
        self.bundle = export_run(
            self.external, self.run["run_id"], root / "import-me.zip"
        )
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
        self.tmp.cleanup()

    def _post_raw(self, data: bytes, token: str | None):
        headers = {"Content-Type": "application/zip"}
        if token:
            headers["X-Retrace-Desktop-Token"] = token
        request = urllib.request.Request(
            self.base + "/api/import", data=data, headers=headers, method="POST"
        )
        return urllib.request.urlopen(request, timeout=15)

    def test_import_endpoint_and_duplicate_handling(self) -> None:
        before = self.app.state()["run_count"]
        with self._post_raw(self.bundle.read_bytes(), self.app.token) as response:
            data = json.loads(response.read())
        self.assertEqual(data["run"]["run_id"], self.run["run_id"])
        self.assertEqual(data["state"]["run_count"], before + 1)
        self.assertEqual(data["run"]["project"], "imported-demo")

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post_raw(self.bundle.read_bytes(), self.app.token)
        self.assertEqual(ctx.exception.code, 400)
        message = json.loads(ctx.exception.read())["error"]
        self.assertIn("已经导入过", message)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post_raw(b"not a zip", self.app.token)
        self.assertEqual(ctx.exception.code, 400)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._post_raw(self.bundle.read_bytes(), "wrong-token")
        self.assertEqual(ctx.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
