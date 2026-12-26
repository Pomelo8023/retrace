# Contributing to Retrace

Thanks for taking a look. Retrace is intentionally small: a local-first recorder for linear shell tasks, with a read-only trace viewer. Please keep changes focused on that core.

## Development setup

Requirements: Python 3.9+ (3.12 is used in development), no runtime dependencies.

```bash
python3 -m pip install -e .
python3 -m pip install ruff
python3 -m unittest discover -s tests -v
python3 -m ruff check .
python3 -m ruff format --check .
```

Useful manual checks:

```bash
python3 -m retrace run examples/hello/retrace.json
python3 -m retrace ui --project examples/hello --no-open
python3 -m retrace report <run-id> --project examples/hello -o /tmp/report.html
```

## Code guidelines

- Keep the runtime dependency-free: Python standard library only.
- Keep `.retrace/runs/<run-id>/` files readable and portable; avoid binary formats for core run records.
- Never let a manifest path, `cwd`, output glob, log path, export path, or report path escape its allowed root.
- Treat `run.json` and `manifest.json` as untrusted input when reading them back.
- All subprocess calls stay linear and fail-fast; do not add DAG scheduling or hidden parallelism.
- New CLI behavior needs tests in `tests/`; UI/API changes need integration tests and a Chromium smoke check when relevant.
- Keep the viewer read-only. Do not add endpoints that start, stop, edit, or delete runs.
- Run Ruff before opening a pull request.

## Commit and PR style

- Keep commits scoped and explain the user-visible reason.
- PR description should include: what changed, how it was tested, and any behavior/format compatibility notes.
- If you change the run schema or CLI output, update `README.md`, `README.zh-CN.md`, `CHANGELOG.md`, and tests.

## Release checklist

1. Update `RETRACE_VERSION` in `retrace/core.py` and `version` in `pyproject.toml`.
2. Update `CHANGELOG.md` with a concise user-facing entry.
3. Run the full test suite and Ruff checks.
4. Build a wheel and confirm `retrace/web/index.html` is included:
   `python3 -m pip wheel . --no-deps --no-build-isolation -w /tmp/retrace-wheel`
5. Build a source zip without `.retrace/`, `build/`, caches, or `*.egg-info/`.
6. Extract the zip into a clean directory and rerun the test suite plus `python3 -m retrace --version`.
7. Tag the release and publish the GitHub release notes.

## Security reports

Do not open public issues for vulnerabilities. Follow [SECURITY.md](SECURITY.md).