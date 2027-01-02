"""Regression tests for the product audit fixes."""

from __future__ import annotations

import http.cookiejar
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from retrace.audit import scan_run
from retrace.core import (
    RETRACE_VERSION,
    RetraceError,
    branch_from,
    export_run,
    import_run,
    list_runs,
    load_manifest,
    load_run,
    prune_runs,
    rerun_from,
    run_manifest,
    run_summary,
)
from retrace.desktop import DesktopApp
from retrace.mcp import _find_step
from retrace.redact import build_rules
from retrace.search import search_runs
from retrace.ui_server import create_ui_server
from retrace.verify import verify_run

ROOT = Path(__file__).resolve().parents[1]


class RegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.manifest = self.project / "retrace.json"
        self.manifest.write_text(
            json.dumps(
                {
                    "name": "alpha",
                    "steps": [{"id": "say", "run": "echo hello"}],
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def make_bundle(
        self, payload: dict, *, extra_files: dict[str, str] | None = None
    ) -> Path:
        run_id = payload["run_id"]
        bundle = self.root / f"{run_id}.zip"
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr(f"{run_id}/run.json", json.dumps(payload))
            archive.writestr(f"{run_id}/steps/s/stdout.log", "ok\n")
            for name, content in (extra_files or {}).items():
                archive.writestr(f"{run_id}/{name}", content)
        return bundle

    def test_import_rejects_malformed_run_fields(self) -> None:
        run_id = "20261230T000000Z-abcdef"
        payload = {
            "run_id": run_id,
            "project": "bad",
            "status": "passed",
            "steps": [
                {
                    "id": "s",
                    "status": "passed",
                    "duration_ms": "oops",
                    "stdout_path": "steps/s/stdout.log",
                }
            ],
        }
        with self.assertRaises(RetraceError):
            import_run(self.project, self.make_bundle(payload))

        payload["steps"][0]["duration_ms"] = 1
        payload["labels"] = ["not-a-dict"]
        with self.assertRaises(RetraceError):
            import_run(self.project, self.make_bundle(payload))

        self.assertTrue(
            hasattr(run_summary({"steps": [{"duration_ms": "oops"}]}), "get")
        )
        summary = run_summary({"steps": [{"duration_ms": "oops"}]})
        self.assertEqual(summary["duration_ms"], 0)

    def test_schema_invalid_run_does_not_break_desktop_state(self) -> None:
        workspace = self.root / "workspace"
        app = DesktopApp(workspace)
        try:
            corrupt = workspace / "demo" / ".retrace" / "runs" / "20260101T000000Z-bad"
            corrupt.mkdir(parents=True)
            (corrupt / "run.json").write_text(
                json.dumps(
                    {
                        "run_id": "20260101T000000Z-bad",
                        "project": "bad",
                        "status": "passed",
                        "steps": [{"id": "s", "status": "passed", "duration_ms": {}}],
                    }
                ),
                encoding="utf-8",
            )
            state = app.state()
            self.assertEqual(state["run_count"], 3)
            self.assertEqual(len(state["recent_runs"]), 3)
        finally:
            app.close()

    def test_export_refuses_symlink_inside_run(self) -> None:
        run = run_manifest(self.manifest)
        run_dir = self.project / ".retrace" / "runs" / run["run_id"]
        target = self.root / "outside.txt"
        target.write_text("secret", encoding="utf-8")
        link = run_dir / "leak.log"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is not permitted on this platform")
        with self.assertRaises(RetraceError):
            export_run(self.project, run["run_id"], self.root / "out.zip")

    def test_symlink_run_directory_is_rejected(self) -> None:
        run = run_manifest(self.manifest)
        runs_dir = self.project / ".retrace" / "runs"
        original = runs_dir / run["run_id"]
        moved = self.root / "moved-run"
        original.rename(moved)
        try:
            os.symlink(moved, original, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest(
                "directory symlink creation is not permitted on this platform"
            )
        self.assertEqual(list_runs(self.project), [])
        with self.assertRaises(RetraceError):
            load_run(self.project, run["run_id"])
        with self.assertRaises(RetraceError):
            verify_run(self.project, run["run_id"])
        with self.assertRaises(RetraceError):
            export_run(self.project, run["run_id"], self.root / "out.zip")

    def test_import_refuses_symlink_target_directory(self) -> None:
        runs_dir = self.project / ".retrace" / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        outside = self.root / "outside-run"
        outside.mkdir()
        run_id = "20261230T000000Z-import"
        target = runs_dir / run_id
        try:
            os.symlink(outside, target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest(
                "directory symlink creation is not permitted on this platform"
            )
        payload = {
            "run_id": run_id,
            "project": "import",
            "status": "passed",
            "steps": [
                {
                    "id": "s",
                    "status": "passed",
                    "duration_ms": 1,
                    "stdout_path": "steps/s/stdout.log",
                }
            ],
        }
        with self.assertRaises(RetraceError):
            import_run(self.project, self.make_bundle(payload), replace=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_rerun_and_branch_reject_symlinked_saved_manifest(self) -> None:
        run = run_manifest(self.manifest)
        run_dir = self.project / ".retrace" / "runs" / run["run_id"]
        manifest_copy = run_dir / "manifest.json"
        outside = self.root / "outside-manifest.json"
        manifest_copy.rename(outside)
        try:
            os.symlink(outside, manifest_copy)
        except (OSError, NotImplementedError):
            self.skipTest("file symlink creation is not permitted on this platform")
        with self.assertRaises(RetraceError):
            rerun_from(self.project, run["run_id"], 0)
        with self.assertRaises(RetraceError):
            branch_from(self.project, run["run_id"])

    def test_mcp_install_refuses_symlink_config(self) -> None:
        from retrace.mcp import install_mcp_config

        outside = self.root / "outside-mcp.json"
        outside.write_text('{"mcpServers": {}}\n', encoding="utf-8")
        config = self.project / ".mcp.json"
        try:
            os.symlink(outside, config)
        except (OSError, NotImplementedError):
            self.skipTest("file symlink creation is not permitted on this platform")
        with self.assertRaises(RetraceError):
            install_mcp_config(self.project, force=True)
        self.assertEqual(outside.read_text(encoding="utf-8"), '{"mcpServers": {}}\n')

    def test_verify_hashes_logs_manifest_and_seal(self) -> None:
        run = run_manifest(self.manifest)
        first = verify_run(self.project, run["run_id"])
        self.assertTrue(first["ok"], first)
        self.assertTrue(first["sealed"])
        self.assertGreater(first["logs_hashed"], 0)

        run_dir = self.project / ".retrace" / "runs" / run["run_id"]
        log_path = run_dir / run["steps"][0]["stdout_path"]
        log_path.write_text("tampered\n", encoding="utf-8")
        second = verify_run(self.project, run["run_id"])
        self.assertFalse(second["ok"])
        reasons = {item["reason"] for item in second["issues"]}
        self.assertIn("log_changed", reasons)
        self.assertIn("seal_mismatch", reasons)

        other = run_manifest(self.manifest)
        other_dir = self.project / ".retrace" / "runs" / other["run_id"]
        (other_dir / "manifest.json").write_text("{}", encoding="utf-8")
        third = verify_run(self.project, other["run_id"])
        reasons = {item["reason"] for item in third["issues"]}
        self.assertIn("manifest_changed", reasons)
        self.assertIn("seal_mismatch", reasons)

    def test_scan_fix_refreshes_hashes_and_seal(self) -> None:
        run = run_manifest(self.manifest)
        run_dir = self.project / ".retrace" / "runs" / run["run_id"]
        log_path = run_dir / run["steps"][0]["stdout_path"]
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write("password=supersecret123456\n")
        report = scan_run(self.project, run["run_id"], fix=True)
        self.assertTrue(report["ok"])
        self.assertTrue(verify_run(self.project, run["run_id"])["ok"])

    def test_scan_fix_does_not_restore_secrets_from_run_json(self) -> None:
        manifest = self.project / "secret.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": "secret-project",
                    "labels": {"note": "password=supersecret123456"},
                    "steps": [{"id": "say", "run": "echo ok"}],
                }
            ),
            encoding="utf-8",
        )
        run = run_manifest(manifest)
        run_dir = self.project / ".retrace" / "runs" / run["run_id"]
        report = scan_run(self.project, run["run_id"], fix=True)
        self.assertTrue(report["ok"])
        raw = (run_dir / "run.json").read_text(encoding="utf-8")
        self.assertNotIn("supersecret123456", raw)
        self.assertTrue(verify_run(self.project, run["run_id"])["ok"])

    def test_redact_rejects_nested_quantifiers(self) -> None:
        build_rules([r"CUSTOM-\d+"])
        build_rules([r"(?:foo|bar)+-\d+"])
        build_rules([r"password\s*[:=]\s*\S+"])
        build_rules([r"\d{4}-\d{4}"])
        for pattern in (
            r"(a+)+",
            r"(a?)+",
            r"(a|aa)+",
            r"(?:http|https)+",
            r"a+a+",
            r".*\s*",
            r"a{1,300}",
        ):
            with self.subTest(pattern=pattern), self.assertRaises(RetraceError):
                build_rules([pattern])
        with self.assertRaises(RetraceError):
            build_rules(["x" * 513])

    def test_search_skips_log_reads_when_metadata_matches(self) -> None:
        run = run_manifest(self.manifest)
        query = f"{run['run_id']} alpha retrace.json"
        with mock.patch(
            "retrace.search._read_log",
            side_effect=AssertionError("log should not be read"),
        ):
            result = search_runs(self.project, query)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["returned"], 1)
        self.assertEqual(len(result["results"][0]["matches"]), 3)

    def test_prune_cleans_corrupt_runs_and_backups(self) -> None:
        run = run_manifest(self.manifest)
        runs_dir = self.project / ".retrace" / "runs"
        corrupt = runs_dir / "20260101T000000Z-bad"
        corrupt.mkdir(parents=True)
        (corrupt / "run.json").write_text("{ broken", encoding="utf-8")
        backup = runs_dir / f".{run['run_id']}.backup-abcd"
        backup.mkdir()
        (backup / "old.txt").write_text("old", encoding="utf-8")

        dry = prune_runs(self.project, keep=5, dry_run=True)
        self.assertEqual(len(dry["removed"]), 2)
        self.assertEqual(dry["cleaned_invalid"], [corrupt.name])
        self.assertEqual(dry["cleaned_backups"], [backup.name])
        self.assertTrue(corrupt.exists() and backup.exists())

        result = prune_runs(self.project, keep=5)
        self.assertEqual(result["kept"], [run["run_id"]])
        self.assertEqual(len(result["removed"]), 2)
        self.assertFalse(corrupt.exists())
        self.assertFalse(backup.exists())
        self.assertEqual(len(list_runs(self.project)), 1)

    def test_desktop_refresh_reuses_loaded_runs(self) -> None:
        app = DesktopApp(self.root / "workspace")
        try:
            first = app.state()
            self.assertEqual(first["run_count"], 3)
            with mock.patch(
                "retrace.stats.list_runs",
                side_effect=AssertionError("stats should reuse loaded runs"),
            ):
                second = app.state()
            self.assertEqual(second["run_count"], 3)
        finally:
            app.close()

    def test_diff_marks_label_only_differences(self) -> None:
        left = run_manifest(self.manifest, labels={"stage": "first"})
        right = run_manifest(self.manifest, labels={"stage": "second"})
        from retrace.core import diff_runs

        diff = diff_runs(self.project, left["run_id"], right["run_id"])
        self.assertTrue(diff["identical"])
        self.assertTrue(diff["labels_differ"])
        self.assertEqual(diff["label_changes"][0]["key"], "stage")

    def test_release_metadata_and_docs_match_runtime_version(self) -> None:
        self.assertIn(
            f'version = "{RETRACE_VERSION}"',
            (ROOT / "pyproject.toml").read_text(encoding="utf-8"),
        )
        self.assertIn(
            f'default: "v{RETRACE_VERSION}"',
            (ROOT / "action.yml").read_text(encoding="utf-8"),
        )
        index = (ROOT / "retrace" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"v{RETRACE_VERSION} · 仅本机", index)
        for name in ("README.md", "README.en.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(
                f"retrace_local-{RETRACE_VERSION}-py3-none-any.whl",
                text,
                name,
            )

    def test_readme_lead_and_self_use_backup_example(self) -> None:
        zh = (ROOT / "README.md").read_text(encoding="utf-8")
        en = (ROOT / "README.en.md").read_text(encoding="utf-8")
        self.assertIn("脚本和定时任务的“运行记录本”", zh)
        self.assertIn("Your run logbook for scripts and scheduled tasks", en)
        self.assertIn("examples/daily-backup", zh)
        example = ROOT / "examples" / "daily-backup"
        project_root, manifest = load_manifest(example / "retrace.json")
        self.assertEqual(project_root, example)
        self.assertEqual(manifest["name"], "daily-doc-backup")
        self.assertEqual(
            [step["id"] for step in manifest["steps"]], ["backup", "show-report"]
        )
        script = (example / "scripts" / "daily-backup.ps1").read_text(encoding="utf-8")
        self.assertIn("MaxFileMB", script)
        self.assertIn("DryRun", script)
        self.assertIn("backup-report.txt", script)

    def test_huge_numeric_inputs_fail_cleanly(self) -> None:
        huge = "9" * 5000
        (self.project / "retrace.json").write_text(
            '{"name":"x","steps":[{"id":"a","run":"echo hi",'
            f'"timeout_seconds":{huge}}}]}}',
            encoding="utf-8",
        )
        with self.assertRaises(RetraceError):
            load_manifest(self.manifest)

        self.manifest.write_text(
            json.dumps({"name": "x", "steps": [{"id": "a", "run": "echo hi"}]}),
            encoding="utf-8",
        )
        run = run_manifest(self.manifest, project_root=self.project)
        with self.assertRaises(RetraceError):
            rerun_from(self.project, run["run_id"], huge)
        with self.assertRaises(RetraceError):
            _find_step([{"id": "a"}], huge)

        run_file = self.project / ".retrace" / "runs" / run["run_id"] / "run.json"
        run_file.write_text(
            run_file.read_text(encoding="utf-8").replace(
                '"status": "passed"', f'"status": {huge}'
            ),
            encoding="utf-8",
        )
        with self.assertRaises(RetraceError):
            load_run(self.project, run["run_id"])
        self.assertEqual(list_runs(self.project), [])

        bundle = self.root / "huge.zip"
        payload = (
            '{"run_id":"20270101T000000Z-abcdef","status":"passed",'
            f'"steps":[],"extra":{huge}}}'
        )
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("20270101T000000Z-abcdef/run.json", payload)
        with self.assertRaises(RetraceError):
            import_run(self.project, bundle)

    def test_ci_infrastructure_hardening_is_checked_in(self) -> None:
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        self.assertNotIn("@main", action)
        self.assertIn("version:", action)
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("tests.test_regressions", ci_text)
        self.assertIn("retrace-cli.exe", ci_text)
        self.assertIn("action-smoke", ci_text)
        self.assertIn("verify --json", ci_text)


class ViewerAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.project = Path(self.temp.name)
        (self.project / "retrace.json").write_text(
            json.dumps({"name": "viewer", "steps": [{"id": "say", "run": "echo hi"}]}),
            encoding="utf-8",
        )
        self.server = create_ui_server(
            self.project, port=0, quiet=True, access_token="test-access-token"
        )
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
        self.temp.cleanup()

    def test_token_cookie_flow_and_nonce_csp(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.base + "/api/runs", timeout=5)
        self.assertEqual(ctx.exception.code, 403)

        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        with opener.open(self.base + "/?token=test-access-token", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("Retrace", html)
        self.assertIn("script-src 'self' 'nonce-", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertEqual(len(list(jar)), 1)

        with opener.open(self.base + "/api/runs", timeout=5) as resp:
            payload = json.loads(resp.read())
        self.assertEqual(payload["runs"], [])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.base + "/?token=wrong", timeout=5)
        self.assertEqual(ctx.exception.code, 403)

    def test_repeated_bad_tokens_are_rate_limited(self) -> None:
        codes = []
        for _ in range(20):
            try:
                urllib.request.urlopen(self.base + "/api/runs", timeout=5)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
        self.assertIn(403, codes)
        self.assertEqual(codes[-1], 429)

    def test_auth_failures_are_tracked_per_client_address(self) -> None:
        for _ in range(20):
            self.server.record_auth_failure("192.0.2.10")
        self.assertTrue(self.server.auth_blocked("192.0.2.10"))
        self.assertFalse(self.server.auth_blocked("192.0.2.11"))
        self.assertFalse(self.server.auth_blocked())
        with mock.patch("retrace.ui_server.AUTH_MAX_TRACKED_CLIENTS", 4):
            for index in range(12):
                self.server.record_auth_failure(f"198.51.100.{index}")
            tracked = set(self.server._auth_failures) | set(
                self.server._auth_blocked_until
            )
            self.assertLessEqual(len(tracked), 4)


if __name__ == "__main__":
    unittest.main()
