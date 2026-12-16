# Contributing to `harnessbell`

Thank you for your interest in contributing to `harnessbell`!

## Core Principles

Before opening a pull request, please keep these project invariants in mind:

1. **Zero Runtime Dependencies**: `harnessbell` uses only the Python ≥ 3.10 standard library (`dependencies = []` in `pyproject.toml`). Do not add third-party packages.
2. **Zero Project Pollution**: Never write any file, lock, or log inside `--cwd`. All writes must pass `state.write_allowed(path, cwd)`.
3. **Side-Effect Isolation**: Bookkeeping, registry updates, webhook delivery, and `HARNESSBELL_HOOK_CMD` must never raise unhandled exceptions or alter the wrapped child's exit code.
4. **Additive Hook Safety**: Hook installation must back up existing config files, preserve user entries, and pass round-trip verification (`strip(new) == strip(old)`).

## Development & Testing

Run the full standard library test suite (no external test runner needed):

```sh
python3 -m unittest discover -s tests -v
```

Build and test the standalone `.pyz` zipapp:

```sh
python3 scripts/build_pyz.py
python3 dist/harnessbell.pyz --version
```

## Pull Request Checklist

- Include unit tests under `tests/` for new behavior or bug fixes.
- Verify compatibility with Python 3.10+ (e.g., avoid stdlib modules introduced in 3.11+ like `tomllib` unless gated).
- Confirm `python3 -m unittest discover -s tests -v` passes cleanly.
