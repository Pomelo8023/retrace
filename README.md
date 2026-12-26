# Retrace

**Local-first run recorder and trace viewer for shell scripts and cron jobs.**

English | [简体中文](README.zh-CN.md)

[![CI](https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml)
[![GitHub release](https://img.shields.io/github/v/release/Pomelo8023/retrace?include_prereleases&sort=semver)](https://github.com/Pomelo8023/retrace/releases)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://github.com/Pomelo8023/retrace)
[![Runtime dependencies: 0](https://img.shields.io/badge/runtime%20dependencies-0-22c55e)](https://github.com/Pomelo8023/retrace)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Retrace wraps a script or scheduled job in a lightweight black box: every run records the command, duration, exit code, stdout/stderr, declared inputs/outputs and SHA-256 hashes. When something breaks, you can see what happened, compare it with a previous run, rerun from a failed step, or share a self-contained HTML report.

Current version: **v0.3.0** (early alpha). Zero runtime dependencies; Python 3.9+ standard library only.

[Repository](https://github.com/Pomelo8023/retrace) · [Issues](https://github.com/Pomelo8023/retrace/issues) · [Releases](https://github.com/Pomelo8023/retrace/releases)

![Retrace Trace Viewer preview](docs/preview.svg)

## What it does

- `retrace init` — create a starter `retrace.json`.
- `retrace run <manifest>` — execute steps linearly, stop on first failure, persist the run under `.retrace/runs/<run-id>/`.
- `retrace list` — list recorded runs.
- `retrace show <run-id>` — inspect steps, durations, exit codes, logs, and input/output hashes.
- `retrace diff <left> <right>` — compare two runs semantically (commands, status, logs, artifacts, environment); timing differences are reported separately.
- `retrace rerun <run-id> --from <step>` — rerun the saved manifest from a recorded step.
- `retrace export <run-id>` — package a run directory as a zip for sharing.
- `retrace report <run-id>` — write a single-file offline HTML report that opens directly in a browser.
- `retrace ui` — start a local, read-only trace viewer with a dark glass UI, search/filter, step timeline, logs, hashes, and zip export.

The viewer is intentionally read-only: it never starts, edits, or deletes runs.

## Quick start

Requirements: Python 3.9+ and a POSIX shell. No third-party runtime dependencies.

```bash
git clone https://github.com/Pomelo8023/retrace.git
cd retrace
python3 -m retrace --version
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace list --project examples/hello
python3 -m retrace ui --project examples/hello
```

Or install the `retrace` command in editable mode:

```bash
pip install -e .
retrace init /tmp/retrace-demo
retrace run /tmp/retrace-demo/retrace.json
retrace list --project /tmp/retrace-demo
```

`retrace-local` is not yet published on PyPI; install from this repository for now.

Run the demo workflow end to end:

```bash
RUN_A=$(retrace list --project examples/hello | awk 'NR==2 {print $1}')
retrace run examples/hello/retrace.json
RUN_B=$(retrace list --project examples/hello | awk 'NR==2 {print $1}')
retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
retrace report "$RUN_A" --project examples/hello -o retrace-report.html
retrace rerun "$RUN_A" --from summarize --project examples/hello
```

## Manifest

`retrace.json` is a small JSON file at the project root:

```json
{
  "name": "hello-retrace",
  "env_allowlist": ["LANG"],
  "steps": [
    {
      "id": "prepare",
      "run": "mkdir -p build && cp input.txt build/input.txt",
      "inputs": ["input.txt"],
      "outputs": ["build/input.txt"],
      "cwd": ".",
      "timeout_seconds": 60
    }
  ]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | yes | Project/task name stored in every run record. |
| `steps` | yes | Linear list of steps; v0.3 runs sequentially and stops at the first failure. |
| `steps[].id` | yes | Unique step ID (letters, digits, `.`, `_`, `-`). |
| `steps[].run` | yes | Shell command string. |
| `steps[].inputs` | no | Files hashed before the command runs, relative to the project root. |
| `steps[].outputs` | no | Glob patterns matched and hashed after the command runs. |
| `steps[].cwd` | no | Working directory relative to project root; must not escape it. |
| `steps[].timeout_seconds` | no | Positive per-step timeout. On POSIX the whole process group is terminated. |
| `env_allowlist` | no | Only these environment variables are recorded, and only as presence + SHA-256. Never put secrets here. |

Conventions:

- Project root = the directory containing `retrace.json`; state lives in `.retrace/`.
- `inputs`, `outputs`, and `cwd` cannot escape the project root.
- Missing declared outputs are warnings recorded in `missing_outputs`, not run failures.
- Output matching always excludes `.retrace/` itself.
- Commands run through the platform shell, so pipes, redirects, and `&&` work.

## Run directory layout

```text
<project>/.retrace/runs/<run-id>/
├── run.json              # run status, environment summary, steps, rerun metadata
├── manifest.json         # copy of the manifest used by this run
└── steps/
    └── 00-prepare/
        ├── meta.json     # full step record
        ├── stdout.log
        └── stderr.log
```

Each step records timestamps, duration, status, exit code, error, stdout/stderr paths, input/output file records (path, size, SHA-256), and `missing_outputs`.

## Diff

```bash
retrace diff <left-run-id> <right-run-id> [--project DIR] [--json]
```

`retrace diff` compares:

- run status, project name, and Retrace version;
- environment summary (`platform`, `system`, `python_version`, `shell`, allowlisted env hashes);
- added/removed steps;
- for matching step IDs: status, command, cwd, exit code, error, stdout/stderr digests, declared inputs/outputs, and missing output patterns.

Duration differences are listed under `timing` but do **not** make two runs non-identical; everything else does.

Exit codes: `0` identical, `1` differences found, `2` error.

## Rerun from a step

```bash
retrace rerun <run-id> --from <step-id-or-1-based-number> [--project DIR]
```

Retrace copies the original run's saved `manifest.json`, skips earlier steps, and executes the selected step and everything after it as a new run. The new `run.json` records:

- `rerun_of`: original run ID;
- `rerun_from`: starting step ID;
- `rerun_from_index`: zero-based manifest index.

This is a convenience replay, **not a hermetic replay**: files produced by earlier steps, installed tools, and external services are assumed to still be valid. It does not restore missing inputs or undo side effects.

## Offline HTML report

```bash
retrace report <run-id> [--project DIR] [-o report.html]
```

Writes one self-contained HTML file with the run record and stdout/stderr logs embedded. It opens with `file://` and needs no server or network. Logs are capped at 2 MiB per stream; the rest remains in the run directory.

The report contains raw command output. Treat it like a log archive: inspect it before sharing.

## Local UI

```bash
retrace ui --project examples/hello
```

Opens `http://127.0.0.1:8765/` by default.

| Option | Default | Meaning |
| --- | --- | --- |
| `--project` | `.` | Project root to read `.retrace/runs/` from. |
| `--host` | `127.0.0.1` | Bind address; loopback by default. |
| `--port` | `8765` | Bind port (`0` picks an available port). |
| `--no-open` | off | Do not open a browser automatically. |
| `--verbose` | off | Log HTTP requests. |

The UI provides run search/status filters, summary cards, a step timeline, stdout/stderr tabs, input/output hashes, raw step JSON, zip export, 5-second silent refresh, hash routing, `/` search focus, and `Esc` to leave search. Rerun records show a small origin badge.

The UI server only exposes `GET` endpoints. Log paths are restricted to the run directory and capped at 2 MiB per request. Responses carry CSP, `nosniff`, `X-Frame-Options: DENY`, `no-referrer`, and `no-store` headers.

## Security and privacy

- Retrace is not a sandbox: commands execute with your user's permissions.
- Logs and commands may contain secrets. Retrace does not redact them automatically.
- `env_allowlist` stores only presence and a SHA-256 of allowed variables, but small or low-entropy values can be guessed; do not allowlist secrets.
- The UI defaults to `127.0.0.1`. Binding to a non-loopback address prints a warning; do not expose it to untrusted networks.
- Offline reports embed raw logs; share them only with people who should see those logs.

## Testing

```bash
python3 -m unittest discover -s tests -v
python3 -m ruff check .
python3 -m ruff format --check .
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and release steps.

## How is it different?

- **just / Task / Make**: excellent command runners, but they do not keep a per-run trace of stdout/stderr, exit codes, artifact hashes, and a browsable run history.
- **Snakemake / Nextflow / DVC / Dagster**: workflow platforms with DAGs, caching, environments, and schedulers. Retrace is deliberately much smaller: linear steps, no scheduler, no container runtime.
- **AI-agent flight recorders**: capture prompts, HTTP/MCP calls, signed evidence, and replay. Retrace stays focused on ordinary shell scripts and cron jobs.

Retrace is for the case where you want a small, readable local black box without adopting a workflow platform.

## Status and non-goals

Retrace is an early-stage project. It is not a workflow platform, a container runtime, an AI-agent observability suite, or an audit-grade evidence system.

Non-goals:

- no drag-and-drop workflow editing or a state-mutating web console;
- no DAG scheduling, parallel execution, retry policies, or distributed workers;
- no container isolation or complete environment snapshot;
- no accounts, SaaS, teams, or permissions backend;
- no built-in LLM/agent runtime;
- no promise of 100% cross-machine reproducibility.

See [docs/non-goals.md](docs/non-goals.md).

## Roadmap

Near-term candidates:

1. Secret scanning/redaction before export and report generation.
2. Input/output snapshots or content-addressed storage.
3. UI diff view for two runs.
4. Better Windows/macOS coverage and a portable single binary.
5. Published PyPI package and signed releases.

## License

[MIT](LICENSE)