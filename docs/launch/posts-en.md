# English launch copy

## 1. Show HN

**Title:**

Show HN: Retrace – Local-first run recorder and viewer for scripts and cron jobs

**Body:**

Hi HN,

I kept running into the same annoyance: a nightly script or cron job fails, and by the time I notice, the terminal is gone and the logs are scattered. I wanted something between “just use cron logs” and “set up a full workflow platform”.

Retrace records each run as structured local data:

- every step’s command, duration, exit code, stdout/stderr;
- declared input/output files with SHA-256 hashes;
- a manifest copy and a content seal you can re-verify later;
- run comparison, rerun from a chosen step, and run-bundle import/export;
- single-file offline HTML reports;
- secret-pattern redaction and a privacy mode that skips storing logs;
- a read-only local viewer (localhost only by default), plus a read-only MCP server for AI coding agents.

It does not try to replace cron, systemd timers, Make, just, or Task. It is intentionally small: linear steps, stop on first failure, zero third-party runtime dependencies, state stored under `.retrace/` in your own project, no telemetry.

There is a portable Windows exe (`Retrace.exe`) with a Chinese-first desktop UI and bundled sample runs. CLI and Python package work on Windows/macOS/Linux/WSL. Note: the Windows desktop UI is Chinese-first; the CLI is English-compatible.

It is not a DAG platform, scheduler, container sandbox, or secrets vault. Redaction is best-effort; highly sensitive runs should use privacy mode.

I’d really appreciate feedback from people who actually run scripts or scheduled jobs:

1. Does the “run record” model match how you debug failed tasks?
2. What would stop you from using it on a real project?
3. Which integration would matter most: cron wrapper, systemd, GitHub Actions, or MCP?

Repo: https://github.com/Pomelo8023/retrace
Release: https://github.com/Pomelo8023/retrace/releases/latest

---

## 2. Reddit · r/selfhosted

**Title:**

I built Retrace, a local-first run logbook for scripts and cron jobs (no daemon, data stays in `.retrace/`)

**Body:**

I run a bunch of small scripts and scheduled jobs and got tired of digging through terminal scrollback when something failed. So I built Retrace: it wraps a command or a small `retrace.json` manifest and records each run locally.

What it does:

- captures per-step command, timing, exit code, stdout/stderr;
- hashes declared inputs/outputs and can verify a run later;
- diffs two runs and lets you rerun from a failed step;
- exports a single offline HTML report or a portable run bundle;
- redacts common token/password patterns by default, with a no-log privacy mode;
- serves a read-only viewer on `127.0.0.1` by default, with host-header checks;
- has a read-only MCP server for AI coding assistants.

No daemon, no account, no cloud, no third-party runtime dependencies. State lives in `.retrace/` inside your project. Windows has a portable exe with bundled sample runs (desktop UI is Chinese-first); Linux/macOS/WSL can use the CLI.

It is not a scheduler or workflow engine — it sits next to cron/systemd timers and leaves a readable record of what happened.

Repo: https://github.com/Pomelo8023/retrace

Curious what this community thinks: is “structured run history next to cron” useful to you, or would you rather have a cron wrapper / systemd integration first?

---

## 3. Reddit · r/devtools (short version)

**Title:**

Retrace: local-first run records for scripts — compare runs, rerun from a failed step, export offline reports

**Body:**

I made a small developer tool called Retrace. It records each script/manifest run locally (commands, exit codes, logs, input/output SHA-256 hashes), then lets you browse, diff, rerun from a failed step, and export an offline HTML report or run bundle.

- zero third-party runtime deps (Python 3.9+ stdlib);
- state stays in `.retrace/` in your project;
- read-only local viewer and read-only MCP server;
- portable Windows exe with a Chinese-first desktop UI; CLI for Linux/macOS/WSL;
- intentionally not a DAG platform or scheduler.

Repo and release:
https://github.com/Pomelo8023/retrace

I’m looking for honest feedback on the workflow and the README — especially if anything is unclear before trying it.

---

## 4. Product Hunt / directory blurb

**Tagline:**

A local-first run logbook for scripts and cron jobs.

**Short description:**

Retrace records every run of your scripts and scheduled tasks — commands, exit codes, logs, and input/output hashes — so you can find the failed step, compare runs, rerun from that step, and export a single-file offline report. Data stays on your machine; no daemon or account required.

**Categories:** Developer Tools, Open Source, Productivity, Privacy.

**First comment:**

Hi Product Hunt! Retrace started from a simple annoyance: a scheduled script fails and there is no clean record of what happened. It is intentionally small — linear steps, local files, zero runtime dependencies — and sits next to cron or your existing task runner rather than replacing it. Windows has a portable exe with sample runs; CLI works on Linux/macOS/WSL. Feedback welcome!
