# Security Policy

## Supported versions

Retrace is an early-stage project. Security fixes target the latest released version.

## Reporting a vulnerability

Please do not open a public issue for a vulnerability. Use GitHub's private vulnerability reporting / Security Advisory for the repository, or contact the maintainers privately through the repository profile.

Include:

- affected version and operating system;
- a minimal reproduction or proof of concept;
- impact and any known workarounds.

## Threat model and known boundaries

Retrace is a local developer tool, not a sandbox or a hardened multi-tenant service.

- Commands in `retrace.json` execute with the current user's permissions; only run manifests you trust.
- `.retrace/runs/` may contain raw stdout/stderr and full command lines. Treat run directories, zip exports, and offline HTML reports as sensitive log archives.
- Since v0.6.0, built-in and custom (`redact` / `--redact`) patterns scrub commands, stdout/stderr, errors, `cwd`, artifact paths, project name, labels, branch reason, `run.json` and the saved `manifest.json` after each step exits. Logs are rewritten with byte-preserving handling so non-UTF-8 output (e.g. GBK) is not corrupted; files with no matches are left untouched, and logs above 8 MiB are streamed line by line to bound memory. Redaction is a best-effort post-processing safeguard, not a sandbox: logs are briefly raw while a command is running, unknown secret formats can slip through, and rerun/branch reuse the scrubbed saved manifest.
- `env_allowlist` records presence and SHA-256 hashes of selected environment variables. Do not list secrets; low-entropy values can be guessed.
- `retrace ui` binds to `127.0.0.1` by default and exposes only `GET` endpoints. Binding to another address prints a warning; do not expose it to untrusted networks.
- Log reads are restricted to paths inside the run directory and capped at 2 MiB per request.
- The offline HTML report embeds raw logs into the file. Review it before sharing.
- Default redaction is best-effort; review your own log output and rotate secrets if a real credential was exposed.
- Manifest paths, `cwd`, output globs, export targets, and report targets are checked against the project/run root, but local filesystem permissions remain the final boundary.

If you find a path escape, HTML/script injection, arbitrary file read via the UI, or unsafe archive/report write, please report it privately.