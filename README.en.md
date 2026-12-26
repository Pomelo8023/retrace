<div align="center">

<img src="docs/images/logo.svg" width="88" alt="Retrace logo">

# Retrace

**Local-first run recorder and trace viewer for shell scripts and cron jobs**

Wrap a script or scheduled job in a lightweight black box: every run records commands, durations, exit codes, stdout/stderr, declared inputs/outputs and SHA-256 hashes. See what happened, compare against a previous run, rerun from a failed step, and share a single-file HTML report.

<p>
  <a href="https://github.com/Pomelo8023/retrace/releases/latest">
    <img src="https://img.shields.io/github/v/release/Pomelo8023/retrace?style=flat-square&color=22c55e&label=Latest%20Release" alt="Latest Release">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/releases">
    <img src="https://img.shields.io/github/downloads/Pomelo8023/retrace/total?style=flat-square&color=3b82f6&label=Downloads" alt="Total Downloads">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/stargazers">
    <img src="https://img.shields.io/github/stars/Pomelo8023/retrace?style=flat-square&color=f59e0b&label=Stars" alt="GitHub Stars">
  </a>
  <a href="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml">
    <img src="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI">
  </a>
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20WSL-2d3748?style=flat-square" alt="Supported Platforms">
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/runtime%20dependencies-0-22c55e?style=flat-square" alt="Zero Runtime Dependencies">
  <img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="MIT License">
</p>

<p>
  <strong><a href="#installation">Install</a></strong>
  &nbsp;·&nbsp;
  <a href="#preview">Preview</a>
  &nbsp;·&nbsp;
  <a href="#features">Features</a>
  &nbsp;·&nbsp;
  <a href="#quick-start">Quick Start</a>
  &nbsp;·&nbsp;
  <a href="#faq">FAQ</a>
  &nbsp;·&nbsp;
  <a href="README.md">简体中文</a>
</p>

<br>

<img src="docs/images/showcase-hero.png" width="960" alt="Retrace hero: desktop Trace Viewer and responsive mobile UI">

</div>

---

## Features

One responsive, read-only interface for desktop and mobile, adapting to the screen width.

| Use case | What it does |
| :--- | :--- |
| **Record & trace** | `retrace run` executes steps in order and stops on first failure; records command, duration, exit code, stdout/stderr, declared inputs/outputs and SHA-256 under `.retrace/runs/<run-id>/`. |
| **Compare & rerun** | `retrace diff` compares two runs semantically; `retrace rerun --from` resumes from a chosen step and records rerun provenance; `retrace export` zips an entire run. |
| **Local Trace Viewer** | `retrace ui` serves a local read-only viewer: dark glass UI, search/status filters, summary cards, step timeline, logs/hashes/raw records, ZIP export, 5-second silent refresh, and keyboard shortcuts. |
| **Offline HTML report** | `retrace report` writes a single HTML file with run records and stdout/stderr logs embedded; no server or network needed, easy to attach to an issue or send to a teammate. |
| **Local-first & zero deps** | Runs on the Python 3.9+ standard library only; state stays in `.retrace/` inside your project and is never uploaded. |
| **Read-only by design** | The viewer exposes `GET` endpoints only and binds `127.0.0.1` by default; log paths are contained in the run directory, capped at 2 MiB per stream, with CSP, `nosniff`, `X-Frame-Options: DENY` and other safety headers. |

> [!NOTE]
> **Scope**: v0.3 targets linear shell steps and cron jobs, stopping on first failure. It is not a DAG workflow platform: no parallel scheduling, container isolation, accounts, or SaaS. Reruns are a convenience, not a hermetic replay — they do not restore missing inputs or undo side effects.

---

## Preview

### Desktop · failure context, four-step pipeline, rerun badge

<p align="center">
  <img src="docs/images/showcase-desktop.png" width="960" alt="Desktop Trace Viewer showing a failed run, a four-step pipeline and a rerun badge, with terminal rerun/report commands overlaid">
</p>

### Mobile · live viewer and offline report side by side

<p align="center">
  <img src="docs/images/showcase-mobile.png" width="960" alt="Two mobile screens: live Trace Viewer on the left, offline HTML report on the right">
</p>

<details>
<summary><strong>Expand: terminal demo and offline HTML report</strong> (run / diff / rerun / report)</summary>

<br>

<p align="center">
  <img src="docs/images/showcase-terminal.png" width="900" alt="Terminal demo showing real output of run, diff, rerun and report">
</p>

<p align="center">
  <img src="docs/images/showcase-report.png" width="900" alt="Offline HTML report: no server, run records and logs embedded">
</p>

</details>

<sub>*These previews were rendered in Chromium from local sample runs (`nightly-report`, 3 runs); they are not native device photos. The installed version is the source of truth.*</sub>

---

## Quick Start

Requirements: **Python 3.9+** and a POSIX shell (Linux / macOS / WSL). Zero third-party runtime dependencies.

From the repository root:

```bash
python3 -m retrace --version
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace list --project examples/hello
python3 -m retrace ui --project examples/hello
```

The local read-only Trace Viewer opens at `http://127.0.0.1:8765/` by default.

A full `diff → rerun → report` pass:

```bash
RUN_A=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace run examples/hello/retrace.json
RUN_B=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
python3 -m retrace rerun "$RUN_A" --from summarize --project examples/hello
python3 -m retrace report "$RUN_A" --project examples/hello -o retrace-report.html
```

Minimal `retrace.json`:

```json
{
  "name": "nightly-report",
  "env_allowlist": ["LANG"],
  "steps": [
    {
      "id": "collect",
      "run": "mkdir -p build && cp input.txt build/raw.txt",
      "inputs": ["input.txt"],
      "outputs": ["build/raw.txt"]
    },
    {
      "id": "summarize",
      "run": "wc -l < build/raw.txt > build/summary.txt",
      "inputs": ["build/raw.txt"],
      "outputs": ["build/summary.txt"]
    }
  ]
}
```

---

## Installation

### Option 1: download a Release package (recommended)

Open the [latest GitHub Release](https://github.com/Pomelo8023/retrace/releases/latest) and grab an asset:

- `retrace_local-0.3.0-py3-none-any.whl` — installable wheel (38.7 KB)
- `retrace_local-0.3.0.tar.gz` — source archive (56.7 KB)

Install and verify:

```bash
python3 -m pip install retrace_local-0.3.0-py3-none-any.whl
retrace --version
retrace init ./demo
retrace run ./demo/retrace.json
retrace ui --project ./demo
```

Or install directly from the latest download URL:

```bash
python3 -m pip install "https://github.com/Pomelo8023/retrace/releases/latest/download/retrace_local-0.3.0-py3-none-any.whl"
```

### Option 2: run from source

```bash
git clone https://github.com/Pomelo8023/retrace.git
cd retrace
python3 -m retrace --version
```

Or install an editable CLI entry point:

```bash
python3 -m pip install -e .
retrace --version
```

| Platform | Status | Notes |
| :--- | :--- | :--- |
| **Linux** | Official CI | Ubuntu 24.04 × Python 3.9 / 3.10 / 3.11 / 3.12, all green. |
| **macOS** | Works, separate smoke | POSIX shell; `retrace ui` works; the repo includes an independent macOS Python 3.12 smoke workflow (manual / weekly). |
| **Windows** | Use WSL | Native Windows is not in CI yet; use Retrace inside WSL as on Linux. |
| **Android / iOS** | Not supported | The Trace Viewer is responsive, but recording runs needs a local Python runtime; mobile cannot collect runs directly. |

> [!TIP]
> **Verify SHA256 after downloading**: download only from [GitHub Releases](https://github.com/Pomelo8023/retrace/releases); each asset lists its SHA256 on the release page. Verify with `sha256sum retrace_local-0.3.0-py3-none-any.whl` (macOS: `shasum -a 256 retrace_local-0.3.0-py3-none-any.whl`). `retrace-local` is not on PyPI yet — install from Releases or source.

---

## FAQ

<details>
<summary><strong>How is this different from Make / just / Task / cron logs?</strong></summary>

<br>

Make, just and Task are task runners: they focus on getting commands executed. Cron leaves scattered logs or emails. Retrace does not replace them; it leaves a structured scene for every run: each step's command, duration, exit code, stdout/stderr, declared input/output SHA-256, plus a history you can browse, compare, rerun and export.

</details>

<details>
<summary><strong>How is this different from Snakemake / Nextflow / DVC / Dagster?</strong></summary>

<br>

Those are workflow platforms with DAGs, caching, environment management and schedulers. Retrace is intentionally small: linear steps, stop on first failure, zero dependencies, state kept inside the project — for people who do not want a platform and just need a readable local black box for their scripts.

</details>

<details>
<summary><strong>Does it connect to the network or upload my data?</strong></summary>

<br>

No. Retrace makes no network requests: runs live in `.retrace/runs/<run-id>/`, the Trace Viewer binds `127.0.0.1` by default, and the offline report is one HTML file. Note that the commands you run may access the network themselves — that is the script's own behavior.

</details>

<details>
<summary><strong>Can it continue from a failed step?</strong></summary>

<br>

Yes: `retrace rerun <run-id> --from <step-id-or-1-based-number>` reuses the saved `manifest.json`, skips earlier steps, continues from the chosen step, and records `rerun_of`, `rerun_from` and `rerun_from_index`. It is a convenience rerun, **not a hermetic replay**: files, installed tools and external services from earlier steps are assumed to still be valid.

</details>

<details>
<summary><strong>Logs may contain secrets — what should I do?</strong></summary>

<br>

Retrace does not redact automatically. Logs, commands and offline reports may contain raw output. `env_allowlist` records only presence and the SHA-256 of a variable's value, but low-entropy values can still be guessed — **never put secrets there**. Review run directories and `report.html` before sharing; filter output in your script if you need strict redaction.

</details>

<details>
<summary><strong>Why is the Trace Viewer read-only?</strong></summary>

<br>

The viewer exists to inspect and debug, not to start, edit or delete runs. Read-only keeps the attack surface small and prevents accidental changes to the evidence. Starting, rerunning and deleting stay in the CLI, where they are auditable and scriptable.

</details>

<details>
<summary><strong>Is Windows supported?</strong></summary>

<br>

Linux is the officially tested platform; macOS has a separate smoke workflow; native Windows is not in CI yet. Windows users should use WSL and follow the Linux instructions. Since the runtime is pure Python standard library, any environment with a POSIX shell is worth a try.

</details>

<details>
<summary><strong>Why no drag-and-drop editing, DAGs, parallelism or containers?</strong></summary>

<br>

That boundary is intentional: Retrace only records, inspects, compares, reruns and reports. Workflow complexity belongs to dedicated tools such as Snakemake, Nextflow and Dagster. See [docs/non-goals.md](docs/non-goals.md).

</details>

<details>
<summary><strong>Advanced: manifest fields and run directory layout</strong></summary>

<br>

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
| :--- | :--- | :--- |
| `name` | Yes | Project/job name written into run records. |
| `steps` | Yes | Linear step list; executed in order, stopping at first failure. |
| `steps[].id` | Yes | Unique step ID; letters, digits, `.`, `_`, `-` only. |
| `steps[].run` | Yes | Shell command executed with the system shell. |
| `steps[].inputs` | No | Files hashed before the step, relative to the project root. |
| `steps[].outputs` | No | Glob patterns matched and hashed after the step. |
| `steps[].cwd` | No | Working directory, default `.`, must stay inside the project root. |
| `steps[].timeout_seconds` | No | Positive per-step timeout; kills the whole process group on POSIX. |
| `env_allowlist` | No | Records only presence and SHA-256 of the named env vars. |

Run directory layout:

```text
<project>/.retrace/runs/<run-id>/
├── run.json              # status, environment summary, steps, rerun metadata
├── manifest.json         # copy of the manifest used by this run
└── steps/
    └── 00-prepare/
        ├── meta.json     # full record for this step
        ├── stdout.log
        └── stderr.log
```

`inputs`, `outputs` and `cwd` cannot escape the project root; an unmatched declared output only records a warning in `missing_outputs` and does not fail the run; output matching skips `.retrace/` itself.

</details>

---

## Feedback & Security

- **Questions or feature ideas**: open an [Issue](https://github.com/Pomelo8023/retrace/issues/new/choose) with a template. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/non-goals.md](docs/non-goals.md) first.
- **For bugs, attach the scene**: prefer the `report.html` from `retrace report <run-id>` (redact secrets first), or the relevant `run.json` / `meta.json`, plus version, OS and reproduction steps. Reports without context are hard to act on.
- **Security vulnerabilities**: use [GitHub private vulnerability reporting](https://github.com/Pomelo8023/retrace/security/advisories/new); do not disclose details in a public issue. See [SECURITY.md](SECURITY.md) first.
- **Contributing**: issues, doc fixes, tests and PRs are welcome; CI runs 31 unit tests and Ruff.
- **Stay up to date**: see [Releases](https://github.com/Pomelo8023/retrace/releases) and [CHANGELOG.md](CHANGELOG.md). If this tool helps you, a **Star** is appreciated.

---

## Disclaimer

- Retrace is **not a sandbox**: commands run with your user's permissions; use it only with trusted scripts.
- Logs, commands and offline reports may contain raw output and sensitive data; review and redact before sharing.
- `rerun` is a convenience rerun; it does not restore missing inputs, roll back files or undo external side effects.
- Provided under the MIT License "as is", without a guarantee of 100% cross-machine reproducibility or liability for damages.

## License

[MIT](LICENSE)