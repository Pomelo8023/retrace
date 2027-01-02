<div align="center">

<img src="docs/images/banner-en.svg" width="100%" alt="Retrace — local-first run recorder and trace viewer for shell scripts and cron jobs">

<h2>Stop digging through terminal scrollback</h2>

**Retrace records what happened each time a script or scheduled task ran: whether it passed, which step failed, what it printed, and which files changed. When something breaks, find the failed step and rerun from there.**

**On Windows, download `Retrace.exe` and double-click — the desktop UI is Chinese-first, with no Python or command line needed. Runs stay on your machine, common secrets are redacted by default, and offline reports are one click away.**

<p>
  <a href="https://github.com/Pomelo8023/retrace/releases/latest/download/Retrace.exe">
    <img src="https://img.shields.io/badge/Windows%20portable-Download%20Retrace.exe-22c55e?style=for-the-badge&logo=windows&logoColor=white" alt="Download Retrace.exe for Windows">
  </a>
  <a href="#windows-desktop-quick-start">
    <img src="https://img.shields.io/badge/Quick%20start-4%20steps-3b82f6?style=for-the-badge" alt="Windows quick start">
  </a>
</p>

<p>
  <a href="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml">
    <img src="https://github.com/Pomelo8023/retrace/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI">
  </a>
  <img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="MIT License">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-2d3748?style=flat-square" alt="Supported Platforms">
  <img src="https://img.shields.io/badge/runtime%20dependencies-0-22c55e?style=flat-square" alt="Zero Runtime Dependencies">
</p>

**Built for:** people already running scripts, cron jobs, scheduled tasks or nightly backups who want to know “why did this run fail” and “what changed since the last run” without wiring up a platform.

<p>
  <strong><a href="#windows-desktop-quick-start">Windows quick start</a></strong>
  &nbsp;·&nbsp;
  <a href="#mobile-read-only-viewer">Mobile</a>
  &nbsp;·&nbsp;
  <a href="#installation">Install</a>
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

Records commands, timing, exit codes, logs and SHA-256 hashes; supports run comparison, rerunning from a failed step, run-bundle import/export, secret scanning and redaction, and a single-file offline report, on Windows / macOS / Linux. The Windows desktop UI is Chinese-first; the CLI remains available in English.

<br>

<img src="docs/images/showcase-hero.png" width="100%" alt="Retrace Chinese desktop console and mobile read-only viewer">

</div>

---

<a id="windows-desktop-quick-start"></a>

## Windows desktop quick start (4 steps)

> Windows 10 / 11 (64-bit). Python and all runtime dependencies are bundled inside the executable.

1. **Download** `Retrace.exe` from the [latest GitHub Release](https://github.com/Pomelo8023/retrace/releases/latest) (direct link: <https://github.com/Pomelo8023/retrace/releases/latest/download/Retrace.exe>).
2. **Double-click it.** Your browser opens the Chinese desktop console at `http://127.0.0.1:xxxxx/`. On first launch a dismissible “第一次用？三步就够” (three steps to get started) guide appears at the top; click **知道了** to hide it permanently. If SmartScreen says “Windows protected your PC”, choose **More info → Run anyway** — normal for an unsigned open-source executable. Double-clicking again while the desktop app is running reopens the existing page instead of starting duplicate background services.
3. **Look at the sample first.** Click **打开示例运行记录**: three bundled runs (passed, failed, fixed by rerun) open in the Chinese record viewer with steps, logs, exit codes, hashes and rerun lineage.
4. **Run your own task.** Back on the home page, type one command per line (for example `echo hello > hello.txt`) and click **开始运行并查看**, or click **选择文件夹并打开** in card 3 (Windows opens the native folder picker), or paste an existing project folder path. Card 5, **最近的运行**, then lists the most recent runs; click one to open its details directly. Finishing a task opens that exact run, and a failed run jumps straight to the failed step with its error shown; edit the command and click again to retry. The next launch reopens the last project automatically. Click **退出桌面版** in the top-right corner when finished.

Data stays in `%LOCALAPPDATA%\Retrace\workspace` on your PC. Closing the browser tab does not stop the program; double-click `Retrace.exe` again to reopen the console (and return to the last project), or use the exit button to stop both the viewer and mobile access. If Retrace is still running, a second double-click opens the existing page instead of starting a duplicate instance.

<a id="self-use"></a>
### 🎯 A useful first task for yourself: back up your Documents once a day

No script writing needed. The repo ships [`examples/daily-backup`](examples/daily-backup/README.md): it copies files changed in the last 24 hours from your Documents folder to `%USERPROFILE%\RetraceBackups` and leaves a backup report in the run record.

Fastest try on the Windows desktop app:

1. In **写两行命令，立即运行**, set the task name to `每日文档备份`.
2. Paste this command:
   ```bat
   powershell -NoProfile -ExecutionPolicy Bypass -File "<your Retrace project folder>\examples\daily-backup\scripts\daily-backup.ps1"
   ```
3. Click **开始运行并查看**. Open the run record to see how many files were copied, which large files were skipped, and where the timestamped backup folder is; if it fails, the failed step is highlighted.
4. Run it manually each day if you like; see [`examples/daily-backup/README.md`](examples/daily-backup/README.md) for a one-time Windows Task Scheduler setup.

<a id="mobile-read-only-viewer"></a>

### Mobile: read-only viewer over the same Wi-Fi

No app, no account, no install:

1. Connect the phone and the PC to the **same Wi-Fi**.
2. In card 4 (**手机上也看一眼**) of the desktop console, click **开启手机访问**; a link with a temporary access token (like `http://192.168.x.x:xxxxx/?token=...`) is copied automatically.
3. Send the link to the phone and open it in the phone browser; the first visit stores a session cookie, and you can then inspect runs, step logs and details.

The link is LAN-only and exists only while the desktop app is open with mobile access enabled; it is read-only and cannot start tasks. **Treat the link like a temporary password: send it only to trusted devices and do not forward or post it.** Turning mobile access off or exiting the app invalidates the link and existing sessions; re-enabling creates a new link. Turn it off when done, and allow Retrace on private networks if Windows Firewall asks. If the phone cannot connect, check that you used the latest link including `?token=...`, check AP isolation on public Wi-Fi, or use a phone hotspot.

---

## Features

A Chinese-first desktop console, responsive record viewer and mobile read-only view share one interface.

| Use case | What it does |
| :--- | :--- |
| **Beginner desktop app** | Double-click `Retrace.exe` for the Chinese console: bundled demo runs, a form to run multi-step tasks without a terminal, a native folder picker on Windows with last-project memory, and one-click read-only mobile access. A **schedule & failure alert** card generates Linux cron / Windows Task Scheduler commands (with an optional notification URL) without using the CLI. A **Recent runs** list on the home page shows up to 50 recent runs, supports keyword search (task name / run ID / failed step), status filtering (passed / failed / running), manual refresh, one-click integrity verification and one-click open, shows a compact summary (run count, pass rate, failures and top failed step), marks failed steps clearly, and lets you edit the command and retry. A second double-click reuses the running instance. |
| **Record & trace** | `retrace run` executes steps in order and stops on first failure; records command, duration, exit code, stdout/stderr, declared inputs/outputs and SHA-256 under `.retrace/runs/<run-id>/`. For a quick one-off command without a manifest, use `retrace record -- <command>` (`--name` / `--label` / `--redact` / `--no-logs` / `--dry-run`). |
| **Compare & rerun** | The viewer has an in-page **Compare** dialog for side-by-side run comparison, with a **导出对比报告** button that downloads an offline comparison report; the desktop **Recent runs** card also offers one-click **导出报告**, **校验完整性** (integrity check) per run and **加入对比** on two runs to download an offline comparison report; `retrace report A --compare B` generates the same report from the CLI and opens with the diff dialog already displayed; `retrace diff` compares two runs semantically; `retrace rerun --from` resumes from a chosen step; `retrace export` zips a run and `retrace import` safely imports a shared run zip (the desktop Recent runs card also has **导入运行包…**). |
| **Integrity verification** | `retrace verify [run-id] [--json]` recomputes declared input/output SHA-256 hashes and sizes, checks manifest and stdout/stderr hashes and the `.seal.json` content seal; exits 0 when everything matches, or lists changed/missing/extra/unsafe paths and exits 1. Legacy runs without a seal remain verifiable. |
| **Sharing & secret audit** | `retrace import` validates archive structure and rejects traversal, absolute paths, symlinks, encrypted or duplicate entries and oversized archives; existing run ids require explicit `--replace`. `retrace scan` scans existing records for likely secrets (prints only files, match counts and rule names — never secret values), and `--fix` redacts in place; terminal `retrace export` warns before exporting when possible secrets are found; `retrace report` writes a single-file offline report. |
| **Labels & branches** | `retrace run --label KEY=VALUE` tags runs; `retrace branch <run-id> --reason "..."` forks a new run with inherited labels plus `parent_run_id` / `branch_reason`; `retrace list/search --label` filters; `diff` reports `label_changes`. |
| **Log redaction & privacy mode** | Common secret shapes (GitHub/AWS/Slack/OpenAI-style tokens, `Bearer`, URL credentials and `password=` / `token=` / `secret=` assignments) are replaced with `[REDACTED]`; in normal mode, complete lines/chunks are redacted before being written to disk while the command runs, followed by a full post-step scan as a safety net; add custom regexes via `--redact` or manifest `"redact"`. For stricter privacy, use `retrace run --no-logs`, manifest `"record_logs": false`, or the desktop **Privacy mode** checkbox: stdout/stderr are not saved, while command, exit code, timing, input/output hashes and comparisons remain. Viewer, offline report and MCP clearly state that logs were omitted. |
| **Watch & completion** | `retrace watch retrace.json` polls the manifest, declared step `inputs` and `--path` files and reruns on change; `retrace completion bash\|zsh\|fish\|powershell` prints shell completions. |
| **Search & cleanup** | `retrace search` searches run IDs, commands, stdout and stderr across the full log in bounded memory chunks (no 256 KiB tail blind spot; status/since filters and JSON output); `retrace list --status/--limit/--json` filters runs; `retrace stats` summarizes pass rate, failed steps, recorded duration and state size (`--json` for scripts); `retrace prune --keep N --max-size 500MB` removes old runs by count or total size after confirmation (`--yes` for scripts, `--dry-run` to preview); `retrace run --dry-run` prints the plan without executing anything. |
| **Failure triage, alerts & watchdog** | `retrace last-good <run-id>` finds the previous passed run of the same task and shows what changed; the viewer adds a **compare with last success** button on failed runs; `retrace report <run-id> --last-good --format md` writes an issue-ready Markdown incident report with failed step, command, error, log tail, baseline diff and fix hints. `retrace run/record/rerun/branch --notify URL` or top-level manifest `"notify"` sends failure/recovery notifications (generic HTTP webhooks, Slack, Discord, ntfy); `retrace guard retrace.json --max-age 26h --notify URL` alerts when a scheduled task has no fresh success; `retrace schedule retrace.json --at 03:00 --notify URL` prints ready-to-paste Linux cron and Windows Task Scheduler commands. |
| **Local Trace Viewer** | `retrace ui` serves a local read-only viewer: dark glass UI, keyword search plus status and label filters, summary cards, step timeline, logs/hashes/raw records. Logs support highlighted search, copy, wrap toggle, and a **head / tail 2 MiB** switch for logs over 2 MiB; ZIP export, 5-second silent refresh, and keyboard shortcuts. |
| **Offline HTML report & comparison** | `retrace report <run-id>` writes a single HTML file with run records and stdout/stderr logs embedded (large logs include both head and tail windows with the same switch); `retrace report <run-a> --compare <run-b>` embeds both runs and the semantic diff, opening straight into the comparison dialog while still letting you inspect either run’s full logs; no server or network needed, easy to attach to an issue or send to a teammate. |
| **Local-first & zero deps** | Runs on the Python 3.9+ standard library only; state stays in `.retrace/` inside your project and is never uploaded. |
| **Beginner diagnostics** | `retrace doctor` performs read-only checks of Python, project write access, `retrace.json` validity, `.retrace` / `.gitignore` state, POSIX `.retrace` directory permissions and viewer port availability; exits 0 when there are no failures, 1 otherwise, with `--json` support. `--fix` only creates the safe `.retrace/.gitignore` file and tightens overly open `.retrace` / `.retrace/runs` permissions to 0700; it never edits manifests, commands or ports. |
| **Read-only by design** | The viewer exposes `GET` endpoints only and binds `127.0.0.1` by default; log paths are contained in the run directory, capped at 2 MiB per stream, with CSP, `nosniff`, `X-Frame-Options: DENY` and other safety headers. The viewer and desktop console only accept `localhost` or IP-literal `Host` headers, rejecting unknown hostnames to block DNS rebinding. |

> [!NOTE]
> **Scope**: v0.12 targets linear shell steps and cron jobs, stopping on first failure. It is not a DAG workflow platform: no parallel scheduling, container isolation, accounts, or SaaS. Reruns and branches are a convenience, not a hermetic replay — they do not restore missing inputs or undo side effects. Normal redaction streams complete lines/chunks to disk and performs a full post-step scan as a safety net; multi-line custom patterns or very long newline-free chunks may still appear briefly before that final scan, so it is not a sandbox. For highly sensitive output, use `--no-logs` / `"record_logs": false` instead.

---

## Preview

### Desktop console · Chinese home page with six cards

<p align="center">
  <img src="docs/images/desktop-hub.png" width="960" alt="Retrace Chinese desktop console: demo runs, task form, open project and mobile access card">
</p>

### Record viewer · steps, logs and Chinese detail panel

<p align="center">
  <img src="docs/images/desktop-viewer.png" width="960" alt="Retrace Chinese record viewer: run list, steps, command, exit code and stdout">
</p>

### Mobile · read-only over the same Wi-Fi

<p align="center">
  <img src="docs/images/showcase-mobile.png" width="960" alt="Mobile Chinese read-only viewer and desktop console">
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
python3 -m retrace list --project examples/hello --status passed --limit 5
python3 -m retrace run examples/hello/retrace.json --dry-run
python3 -m retrace search "hello" --project examples/hello --since 7d
python3 -m retrace doctor --project examples/hello
python3 -m retrace stats --project examples/hello
python3 -m retrace prune --project examples/hello --keep 20 --dry-run
python3 -m retrace run examples/hello/retrace.json --label stage=first --tag team=core
python3 -m retrace list --project examples/hello --label stage=first
source <(python3 -m retrace completion bash)   # optional: enable bash completion in this shell
python3 -m retrace ui --project examples/hello
```

Read-only MCP server for AI coding agents (v0.5.0):

```json
{
  "mcpServers": {
    "retrace": {
      "command": "retrace",
      "args": ["mcp", "--project", "/path/to/your/project"]
    }
  }
}
```

Tools: `retrace_list_runs`, `retrace_get_run`, `retrace_read_log`, `retrace_diff_runs`, `retrace_search_runs`, `retrace_failure_context`, `retrace_verify_run`, `retrace_stats`. `retrace_read_log` reads stdout/stderr by step id or 1-based position with `offset` / `max_chars` paging and a `tail` mode for long logs; `retrace_failure_context` returns the failed step, log tails, last successful baseline and diff highlights in one read-only call. On Windows use `retrace-cli.exe` (or `python -m retrace` with `args: ["mcp", "--project", "..."]`); MCP needs stdio, so use the console build rather than the windowed `Retrace.exe`.

The local read-only Trace Viewer opens at `http://127.0.0.1:8765/` by default.

A full `diff → rerun → report` pass:

```bash
python3 -m retrace run examples/hello/retrace.json
RUN_A=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace run examples/hello/retrace.json
RUN_B=$(python3 -m retrace list --project examples/hello | awk 'NR==2 {print $1}')
python3 -m retrace diff "$RUN_B" "$RUN_A" --project examples/hello || true
python3 -m retrace rerun "$RUN_A" --from summarize --project examples/hello
python3 -m retrace report "$RUN_A" --project examples/hello -o retrace-report.html
python3 -m retrace report "$RUN_A" --compare "$RUN_B" --project examples/hello -o retrace-compare.html
python3 -m retrace export "$RUN_A" --project examples/hello -o run.zip
mkdir -p /tmp/hello-imported && python3 -m retrace import run.zip --project /tmp/hello-imported
python3 -m retrace scan --project examples/hello
```

### Failure triage, notifications and scheduled watchdog

```bash
retrace last-good <run-id>
retrace report <run-id> --last-good --format md -o incident.md
retrace run retrace.json --notify https://ntfy.sh/my-topic
retrace guard retrace.json --max-age 26h --notify https://ntfy.sh/my-topic
retrace schedule retrace.json --at 03:00 --notify https://ntfy.sh/my-topic
```

Notifications send only project name, run id, status, failed step and error summary — never logs — and network failures never change the recorded run status. Targets may be `http://`, `https://` or `ntfy://host/topic`; Slack and Discord webhooks receive their native message shape. On POSIX, `.retrace/` is kept at mode 0700 and run JSON, logs and manifest copies at 0600.

### Labels, branches and viewer comparison

```bash
retrace run retrace.json --label stage=first --tag team=core
retrace branch <run-id> --reason "try a safer flag" --label stage=second
retrace list --label stage=second
retrace search "error" --label env=dev
retrace diff <left-run-id> <right-run-id>
```

Manifest-level labels are supported via top-level `"labels": {"env": "dev"}`. Branch runs record `parent_run_id`, `branch_reason` and inherited labels; `rerun` also accepts `--reason` and `--label/--tag`. Label differences appear in `label_changes` without affecting semantic `identical` status.

### Log redaction

```bash
retrace run retrace.json --redact "CUSTOM_[A-Z0-9]{16}"
```

Or put `"redact": ["CUSTOM_[A-Z0-9]{16}"]` at the top level of `retrace.json`. Redaction applies to commands, stdout/stderr logs, errors, `cwd`, input/output paths, project name, labels, branch reason, `run.json` and the saved manifest copy; non-UTF-8 log bytes (such as GBK output) are preserved untouched. **Boundary**: scrubbing happens after a step exits (the log file is briefly raw while the command runs), and rerun/branch reuse the scrubbed saved manifest, so rerunning a command that embedded a secret will see `[REDACTED]` there. Treat this as protection against accidental commits/shares, not a secrets vault.

### Watch and shell completion

```bash
retrace watch retrace.json --interval 2 --run-immediately
retrace watch retrace.json --path src --path config.toml
retrace completion bash >> ~/.bashrc
retrace completion zsh >> ~/.zshrc
retrace completion fish > ~/.config/fish/completions/retrace.fish
retrace completion powershell | Out-File -Append $PROFILE
```

`watch` ignores `.git/`, `.retrace/`, `.venv/`, `node_modules/`, `build/`, `dist/` and similar folders; declared `inputs` that do not exist yet are tracked too and trigger a rerun once created. Transient errors such as a half-saved invalid manifest are printed while the watcher keeps running. `--max-runs N` is handy for scripted runs, Ctrl+C exits.

One-shot command without a manifest:

```bash
retrace record --project . -- echo "hello retrace"
retrace verify --project .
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

### Option 1: Windows one-click app (recommended for beginners)

Open the [latest GitHub Release](https://github.com/Pomelo8023/retrace/releases/latest), download **`Retrace.exe`** (available from v0.4.0), and double-click it. No Python installation is required. From v0.5.0 the same release also ships **`retrace-cli.exe`** for PowerShell, Task Scheduler, scripts and MCP clients.

- Single portable executable (about 9 MB) with Python runtime and UI assets bundled; a separate console `retrace-cli.exe` covers scripts and MCP;
- On first launch it prepares sample runs in `%LOCALAPPDATA%\Retrace\workspace`;
- To remove it completely, exit the desktop app and delete `Retrace.exe` and `%LOCALAPPDATA%\Retrace`.

### Option 2: Python package (Linux / macOS / WSL, or CLI users)

Open the [latest GitHub Release](https://github.com/Pomelo8023/retrace/releases/latest) and grab:

- `retrace_local-0.12.0-py3-none-any.whl` — installable wheel
- `retrace_local-0.12.0.tar.gz` — source archive

Install and verify:

```bash
python3 -m pip install retrace_local-0.12.0-py3-none-any.whl
retrace --version
retrace init ./demo
retrace run ./demo/retrace.json
retrace ui --project ./demo
```

### Option 3: run from source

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
| **Windows 10/11** | CI-built and smoke-tested | Download `Retrace.exe` and double-click; `retrace-cli.exe` covers CLI / Task Scheduler / MCP. CI runs desktop tests on `windows-latest`, builds both exes and smoke-tests them. WSL + the Python package still works. |
| **Linux** | Official CI | Ubuntu 24.04 × Python 3.9 / 3.10 / 3.11 / 3.12, all green. |
| **macOS** | Works, separate smoke | POSIX shell; `retrace ui` works; the repo includes an independent macOS Python 3.12 smoke workflow (manual / weekly). |
| **Android / iOS** | Read-only viewing | No app needed: open the LAN link from the desktop console in a mobile browser. Phones cannot record runs themselves. |

> [!TIP]
> **Verify checksums after downloading**: download only from [GitHub Releases](https://github.com/Pomelo8023/retrace/releases). Every release ships a `SHA256SUMS.txt`; on Windows PowerShell verify with `Get-FileHash .\Retrace.exe -Algorithm SHA256`. `retrace-local` is not on PyPI yet — install from Releases or source. On first launch, SmartScreen may show “Windows protected your PC” / an unknown publisher because the free open-source executable is not code-signed; verify the official download, then choose **More info → Run anyway** and do not disable system security.

---

## FAQ

<details>
<summary><strong>Nothing happens after double-clicking Retrace.exe, or the browser does not open.</strong></summary>

<br>

Confirm you downloaded `Retrace.exe` (desktop GUI) from the official Releases page and verify it with `Get-FileHash .\Retrace.exe -Algorithm SHA256` against `SHA256SUMS.txt`. If an older desktop instance is still running, close it from its page or Task Manager and try again. For diagnostics, run `retrace-cli.exe desktop --no-open --port 8765` from the same Release in a terminal: it prints the local URL (for example `http://127.0.0.1:8765/`) and any startup error so you can open the URL manually. If local addresses fail in every browser, check whether security software blocks loopback or port 8765.

</details>

<details>
<summary><strong>Why does a log over 2 MiB show only one section? Where is the full log?</strong></summary>

<br>

To avoid loading huge files into the browser at once, the viewer reads at most 2 MiB per request and offers a **head / tail** switch above the log; offline reports embed both windows too. The complete log always stays in `.retrace/runs/<run-id>/steps/.../stdout.log` and `stderr.log` inside the run directory, ready for a text editor, `tail`, or `Get-Content -Tail`. Use the in-log search box to highlight matches in the currently displayed window.

</details>

<details>
<summary><strong>Will one corrupt run.json hide all my other runs?</strong></summary>

<br>

No. Lists, the desktop home page and offline reports skip any single `run.json` that cannot be parsed or validated, while every other run still appears. The detail endpoint for the damaged run returns an error without taking down the viewer or console. To repair it, inspect `.retrace/runs/<run-id>/run.json` for broken JSON; if you no longer need it, exit the desktop app and remove that run folder manually (back it up first).

</details>

<details>
<summary><strong>How do I clean up old runs safely?</strong></summary>

<br>

Use `retrace prune --keep 20 --dry-run` to preview what would be removed, then `retrace prune --keep 20`; it prints how many runs will be permanently deleted and asks you to type `yes`. Scripts can pass `--yes` to skip the prompt. Without a TTY and without `--yes`, prune refuses and explains how to confirm, so automation cannot wipe runs accidentally. The desktop UI has no delete button; use the CLI, or back up and remove folders under `%LOCALAPPDATA%\Retrace\workspace\projects\<name>\.retrace\runs\` manually.

</details>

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

Not by default. Runs live in `.retrace/runs/<run-id>/`, the Trace Viewer binds `127.0.0.1` by default, and the offline report is one HTML file. Retrace sends an outbound HTTP(S) request only when you explicitly configure `--notify URL`, manifest `"notify"`, or `guard --notify`; it sends only a short run metadata summary (project name, run id, status, failed step, error summary — never logs). The notification URL is kept in that run's saved manifest copy, so inspect and remove webhook secrets before sharing a run directory. Note that the commands you run may access the network themselves — that is the script's own behavior.

</details>

<details>
<summary><strong>Can it continue from a failed step?</strong></summary>

<br>

Yes: `retrace rerun <run-id> --from <step-id-or-1-based-number>` reuses the saved `manifest.json`, skips earlier steps, continues from the chosen step, and records `rerun_of`, `rerun_from` and `rerun_from_index`. It is a convenience rerun, **not a hermetic replay**: files, installed tools and external services from earlier steps are assumed to still be valid.

</details>

<details>
<summary><strong>Logs may contain secrets — what should I do?</strong></summary>

<br>

Since v0.6.0 Retrace ships built-in redaction for common token/password patterns, plus custom rules via `--redact` or manifest `"redact"`. Since v0.7.0 normal mode redacts complete lines/chunks while the command is running, writes only redacted data to the log file, and performs a full post-step scan as a safety net; it covers commands, stdout/stderr, errors, `cwd`, input/output paths, project name, labels, branch reason, `run.json` and the saved manifest, preserving non-UTF-8 log bytes (e.g. GBK) untouched. Multi-line custom patterns or very long newline-free chunks may still appear briefly before the final scan, so it is not a sandbox or a secrets vault — unusual secret formats need your own regex, and highly sensitive output should use the privacy mode (`--no-logs` / `"record_logs": false`). `env_allowlist` records only presence and SHA-256 of values (low-entropy values can be guessed) — **never put secrets there**. v0.7.0 adds a privacy mode: `retrace run --no-logs`, manifest `"record_logs": false`, `rerun` / `branch --no-logs`, or the desktop **Privacy mode** checkbox discards child stdout/stderr so raw output is never written to disk, while commands, exit codes, timing, input/output hashes and step status remain. Review run directories and `report.html` before sharing; use `retrace scan --fix` to audit and redact existing runs in place (v0.9.0+).

</details>

<details>
<summary><strong>Why is the Trace Viewer read-only?</strong></summary>

<br>

The viewer exists to inspect and debug, not to start, edit or delete runs. Read-only keeps the attack surface small and prevents accidental changes to the evidence. Starting, rerunning and deleting stay in the CLI, where they are auditable and scriptable.

</details>

<details>
<summary><strong>Is Windows supported?</strong></summary>

<br>

Yes, since v0.4.0: download `Retrace.exe` from Releases and double-click it; Python is bundled and the interface is Chinese. Windows CI runs desktop tests, builds the executable and smoke-tests it. Since v0.5.0, `retrace-cli.exe` is also shipped for PowerShell, Task Scheduler and MCP clients; WSL + the Python package still works.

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
| `record_logs` | No | Default `true`; set to `false` to discard stdout/stderr while keeping command, exit code, timing and input/output hashes. `retrace run --no-logs` overrides it for one run. |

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
- **Contributing**: issues, doc fixes, tests and PRs are welcome; CI runs the unit tests (including desktop tests), builds and smoke-tests the Windows executable, and runs Ruff.
- **Stay up to date**: see [Releases](https://github.com/Pomelo8023/retrace/releases) and [CHANGELOG.md](CHANGELOG.md). If this tool helps you, a **Star** is appreciated.

---

## Disclaimer

- Retrace is **not a sandbox**: commands run with your user's permissions; use it only with trusted scripts.
- Default redaction is best-effort; raw logs while a command runs, uncovered secret formats and original logs may still contain sensitive data — review run directories, LAN links and `report.html` before sharing.
- `rerun` is a convenience rerun; it does not restore missing inputs, roll back files or undo external side effects.
- Provided under the MIT License "as is", without a guarantee of 100% cross-machine reproducibility or liability for damages.

## License

[MIT](LICENSE)