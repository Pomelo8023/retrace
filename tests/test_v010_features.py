"""Tests for one-shot recording, integrity verification and MCP config install."""

from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from retrace.cli import main
from retrace.core import list_runs, load_run, run_manifest
from retrace.verify import verify_run, verify_runs


def quoted_python(code: str) -> str:
    parts = [sys.executable, "-c", code]
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


class V010FeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_record_runs_one_command_without_manifest(self) -> None:
        code, out, err = self._cli(
            [
                "record",
                "--project",
                str(self.project),
                "--name",
                "单命令测试",
                "--label",
                "env=test",
                "--",
                sys.executable,
                "-c",
                "print('hello-record')",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("passed", out)
        runs = list_runs(self.project)
        self.assertEqual(len(runs), 1)
        run = load_run(self.project, runs[0]["run_id"])
        self.assertEqual(run["project"], "单命令测试")
        self.assertEqual(run["labels"], {"env": "test"})
        step = run["steps"][0]
        self.assertEqual(step["id"], "command")
        self.assertEqual(step["status"], "passed")
        log_path = (
            self.project / ".retrace" / "runs" / run["run_id"] / step["stdout_path"]
        )
        self.assertIn("hello-record", log_path.read_text(encoding="utf-8"))

    def test_record_rejects_empty_command_and_supports_dry_run(self) -> None:
        code, _out, err = self._cli(["record", "--project", str(self.project)])
        self.assertEqual(code, 2)
        self.assertIn("provide a command", err)

        code, out, err = self._cli(
            [
                "record",
                "--project",
                str(self.project),
                "--dry-run",
                "--",
                "echo",
                "hi",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("dry run", out)
        self.assertEqual(list_runs(self.project), [])

    def test_verify_detects_changed_and_missing_output(self) -> None:
        manifest = self.project / "retrace.json"
        manifest.write_text(
            json.dumps(
                {
                    "name": "verify-demo",
                    "steps": [
                        {
                            "id": "write",
                            "run": quoted_python(
                                "from pathlib import Path; "
                                "Path('out.txt').write_text('version-1', encoding='utf-8')"
                            ),
                            "outputs": ["out.txt"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        run = run_manifest(manifest)
        run_id = run["run_id"]
        self.assertTrue(verify_run(self.project, run_id)["ok"])

        code, out, err = self._cli(
            ["verify", "--project", str(self.project), run_id, "--json"]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["ok"])

        (self.project / "out.txt").write_text("tampered", encoding="utf-8")
        result = verify_run(self.project, run_id)
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["reason"], "changed")
        code, out, err = self._cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1, err)
        self.assertIn("changed", out)

        (self.project / "out.txt").unlink()
        reasons = [
            item["reason"] for item in verify_runs(self.project, run_id)[0]["issues"]
        ]
        self.assertIn("missing", reasons)

    def test_verify_handles_empty_project_and_invalid_run(self) -> None:
        code, out, _err = self._cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 0)
        self.assertIn("No runs to verify", out)
        code, _out, err = self._cli(
            ["verify", "--project", str(self.project), "bad-run-id"]
        )
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_mcp_install_writes_and_merges_config(self) -> None:
        code, out, err = self._cli(["mcp", "--project", str(self.project), "--install"])
        self.assertEqual(code, 0, err)
        self.assertIn("已写入 MCP 配置", out)
        config_path = self.project / ".mcp.json"
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        entry = payload["mcpServers"]["retrace"]
        self.assertIn("mcp", entry["args"])
        self.assertIn(str(self.project.resolve()), entry["args"])

        config_path.write_text(
            json.dumps(
                {"mcpServers": {"other": {"command": "other-tool"}}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        code, _out, err = self._cli(
            ["mcp", "--project", str(self.project), "--install"]
        )
        self.assertEqual(code, 2)
        self.assertIn("--force", err)

        code, _out, err = self._cli(
            ["mcp", "--project", str(self.project), "--install", "--force"]
        )
        self.assertEqual(code, 0, err)
        merged = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(merged["mcpServers"]["other"], {"command": "other-tool"})
        self.assertIn("retrace", merged["mcpServers"])


if __name__ == "__main__":
    unittest.main()
