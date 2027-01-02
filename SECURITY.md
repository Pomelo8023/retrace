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
- Privacy mode (`retrace run --no-logs`, manifest `"record_logs": false`, `rerun` / `branch --no-logs`, desktop checkbox) redirects child stdout/stderr to the null device, so output is never written to the run directory; commands, exit codes, timing, input/output hashes and step status are still recorded and redacted. Viewer, offline report and MCP state that logs were omitted. This controls output capture, not command side effects or other files the command writes.
- Since v0.6.0, built-in and custom (`redact` / `--redact`) patterns scrub commands, stdout/stderr, errors, `cwd`, artifact paths, project name, labels, branch reason, `run.json` and the saved `manifest.json`. Since v0.7.0, normal-mode child stdout/stderr is piped through a streaming redactor: complete lines/chunks are redacted before being written to disk, and a full post-step scan runs as a safety net. Byte-preserving `surrogateescape` handling keeps non-UTF-8 output (e.g. GBK) intact; files with no matches are left untouched. Redaction remains best-effort, not a sandbox: multi-line custom rules and very long newline-free chunks may appear briefly before the final scan, unknown secret formats can slip through, and rerun/branch reuse the scrubbed saved manifest.
- `env_allowlist` records presence and SHA-256 hashes of selected environment variables. Do not list secrets; low-entropy values can be guessed.
- `retrace ui` binds to `127.0.0.1` by default and exposes only `GET` endpoints. Binding beyond loopback prints a warning and automatically generates an access token; the printed URL includes `?token=...`. The token is accepted once via the link to set an `HttpOnly`, `SameSite=Strict` session cookie (12-hour max age), or via the `X-Retrace-Access-Token` header for API clients. Repeated failed attempts (20 within 60 seconds) trigger a 60-second block. The LAN viewer uses plain HTTP inside the local network, so use it only on trusted Wi-Fi and do not forward the token link. The desktop app generates a fresh token every time mobile access is enabled and clears it when disabled.
- Both the viewer and the desktop console validate the HTTP `Host` header: only `localhost` (including `*.localhost`) and IP literals are accepted. Requests with other hostnames are rejected with 403 to prevent DNS-rebinding attacks. Access through a custom hostname or reverse proxy is intentionally unsupported; use `http://127.0.0.1:<port>/` or the LAN IP link shown by the desktop app.
- Log reads are restricted to paths inside the run directory and capped at 2 MiB per request; `?tail=1` returns the last 2 MiB instead of the first 2 MiB, with `X-Retrace-Mode` / `X-Retrace-Truncated` / `X-Retrace-Size` response headers. Both modes use the same containment checks and read at most 2 MiB.
- The offline HTML report embeds raw logs into the file. For logs over 2 MiB it embeds both the first and last 2 MiB windows (up to 4 MiB of log text per stream, plus JSON escaping), so report files can be larger and contain more raw log content than the viewer shows at once. Review reports before sharing.
- `retrace doctor` is read-only by default; `--fix` creates `.retrace/.gitignore` (to keep run state out of Git) and tightens POSIX `.retrace` / `.retrace/runs` directory permissions to 0700; it never edits manifests, commands, logs, or server ports.
- `retrace prune` previews and asks for confirmation before permanent deletion; non-interactive use requires `--yes`. The desktop UI has no delete endpoint; run cleanup is CLI-only.
- `retrace verify` and the desktop integrity check validate recorded input/output hashes, manifest and log hashes, and the per-run `.seal.json` content seal. The seal is an internal consistency record, not a cryptographic signature: it catches accidental edits, partial copies and mixed archives, but someone who can rewrite every file in a run can also rewrite the seal.
- The desktop “校验完整性” action exposes `verify` through the token-protected loopback control API and reports Chinese issue summaries; it is read-only and does not modify runs.
- Desktop “Recent runs” exposes only run summaries already readable from the current project; links point at the loopback-only viewer and do not add any write or delete capability.
- Default redaction is best-effort; review your own log output and rotate secrets if a real credential was exposed.
- Failure/recovery/stale notifications are strictly opt-in (`--notify`, manifest `"notify"`, `guard --notify`). Retrace then makes outbound HTTP(S) POST requests only to the targets you configure, containing project name, run id, status, failed step and a short error summary — never stdout/stderr logs. Network failures are ignored and never change a run result. Notification URLs (for example Slack/Discord webhook URLs containing secrets) are stored in the saved `manifest.json` copy inside the run directory, so treat exported run directories/reports as sensitive and remove or rotate webhook URLs before sharing.
- Manifest paths, `cwd`, output globs, export targets, and report targets are checked against the project/run root, but local filesystem permissions remain the final boundary.

Run directories must be real directories: `load_run`, `list_runs`, `verify`, `export` and `import` reject or skip symbolic-link run directories and symbolic-link `run.json` files so a crafted project tree cannot redirect reads outside `.retrace/runs/`.

If you find a path escape, HTML/script injection, arbitrary file read via the UI, or unsafe archive/report write, please report it privately.
## Auditing existing runs

Run `retrace scan --project .` to check existing `.retrace/runs/` records for likely secrets without printing secret values; `retrace scan --fix` redacts findings in place. `retrace import` validates shared run archives and rejects traversal, absolute paths, symlinks, encrypted entries, duplicates and oversized archives.
