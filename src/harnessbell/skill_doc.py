"""Embedded Agent Skill manual (synchronized with repository root SKILL.md)."""
from __future__ import annotations

SKILL_DOC = r"""---
name: harnessbell
description: Supervise AI coding agent CLIs (Claude Code, Codex CLI, Gemini CLI, Cursor CLI, Antigravity) with single-flight task locking, additive lifecycle hooks, zero project writes, crash recovery, and completion webhooks.
---

# harnessbell

Use `harnessbell` to dispatch and supervise AI coding agent CLIs from bots, cron, CI, or orchestrators without polluting target repositories or patching official CLI binaries.

## 1. Detect and Install

Check if `harnessbell` is already available:

```sh
command -v harnessbell && harnessbell --version
```

If missing, install using one of the supported package managers (Python >= 3.10, zero runtime dependencies):

```sh
# uv (recommended)
uv tool install harnessbell

# pipx
pipx install harnessbell

# Homebrew (macOS / Linux)
brew install harnessbell/tap/harnessbell
```

For ephemeral or single-file environments, you can also run `uvx harnessbell` or download the standalone `harnessbell.pyz` zipapp from GitHub Releases.

## 2. Install Unified Lifecycle Hooks

Inspect detected CLIs and install additive lifecycle hooks once per machine:

```sh
harnessbell hooks status --json
harnessbell hooks install
```

Useful flags:
- `--target claude,codex,gemini,cursor,agy` to limit targets
- `--dry-run` to preview diffs without writing files
- `harnessbell hooks uninstall` to remove only `harnessbell`-managed entries

Notes:
- Timestamped backups (`*.harnessbell-bak-<timestamp>`) are created before edits.
- Existing custom Codex `notify` settings are never overwritten; `harnessbell hooks install` prints a 3-line wrapper snippet if manual chaining is needed.

## 3. Dispatch a Supervised Run

Always wrap long-running or autonomous agent commands with `harnessbell run`:

```sh
harnessbell run \
  --cwd /path/to/repo \
  --task-id FEAT-42 \
  --task-title "Add OAuth callback tests" \
  --webhook-url https://ntfy.sh/my-agent \
  --webhook-url http://127.0.0.1:8787/hooks/harnessbell \
  -- claude -p "Add OAuth callback tests"
```

Key options:
- `--cwd <dir>`: target workspace (default: `.`)
- `--task-id <id>`: single-flight lock identifier (`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`, or `HARNESSBELL_TASK_ID`)
- `--source auto|claude|codex|gemini|cursor|agy|generic`: auto-detected from command basename by default
- `--webhook-url <url>` (repeatable) / `--webhook-format auto|json|slack|discord|ntfy`: parallel multi-target completion fanout sharing one 5s hard deadline (`HARNESSBELL_WEBHOOK_TIMEOUT`). Merges global defaults from `HARNESSBELL_WEBHOOK_URL` and `HARNESSBELL_WEBHOOK_URLS` (comma/newline-separated) with CLI `--webhook-url` flags (deduplicated, order preserved), applies format auto-detection and loopback proxy bypass per URL, records `"ok" | "partial" | "failed" | "skipped"`, and never writes URLs or secrets to state or logs.

## 4. Inspect Live Runs & Recover Orphans

List currently running supervised tasks (after live PID verification):

```sh
harnessbell ps --json
harnessbell ps --cwd /path/to/repo --json
```

Recover runs whose supervisor process died unexpectedly (`SIGKILL`, reboot, or OOM) without disturbing runs whose child PID is still alive:

```sh
harnessbell recover --cwd /path/to/repo
harnessbell recover --all
harnessbell recover --all --dry-run
```

`harnessbell recover` emits one NDJSON summary record per recovered run.

## 5. Handling `exit 2` and `blocked` Status

### `exit 2` (Single-Flight Lock or Invalid Invocation)

`harnessbell run` exits `2` when `--task-id` is already held by another live supervised run (or when CLI flags / state directory inside `--cwd` / duplicate `--run-id` checks fail).

- **Do not retry in a tight loop or force-kill processes blindly.**
- Run `harnessbell ps --json` to inspect the active holder (`run_id`, `pid`, `started_at`, `cwd`).
- Wait for the live run to finish, run `harnessbell recover --cwd <dir>` if its supervisor vanished, or assign a distinct `--task-id` if it is genuinely separate work.

### `blocked` Status (Even on Child Exit `0`)

`harnessbell` verifies terminal status from lifecycle hooks and the trailing 16 KB of process output. A run whose child exited `0` can still be classified as `"status": "blocked"` in its `.exit` receipt and webhook payload.

- **Never treat exit code `0` as `done` when `status == "blocked"`.**
- Inspect `status`, `terminal_verify_reason`, `summary`, and `output_summary` in the webhook payload or `~/.local/state/harnessbell/runs/project-<hash>/<run_id>.json` (`<run_id>.exit` is a compact 5-field receipt; also check `.log` if needed).
- Stop automated follow-ups and surface the blocker to a human operator or upstream planner before re-dispatching.
- Only use `--no-blocked-scan` (or `HARNESSBELL_BLOCKED_PATTERNS=off`) when a task intentionally prints blocker phrases as normal output.

### Exit Code Reference

| Code | Meaning |
| :--- | :--- |
| `0` | Wrapped command exited `0` (still check `.exit` receipt `status` for `done` vs `blocked`) |
| `2` | Duplicate live `--task-id` lock conflict or invalid CLI usage / state directory inside `--cwd` / duplicate `--run-id` |
| `127` | Wrapped command could not be spawned |
| `128 + N` | Wrapped child terminated by signal `N` |
| Other non-zero | Exact exit code propagated from wrapped child |

## 6. Zero Project Writes & ToS / Credential Safety

- **Zero bytes written inside `--cwd`**: All locks, `.json` state, `.log` tails, and `.exit` receipts live outside the repository under `$HARNESSBELL_HOME` (default: `$XDG_STATE_HOME/harnessbell` or `~/.local/state/harnessbell`). `realpath` containment checks refuse execution if state paths resolve inside `--cwd`.
- **No binary patching**: Official CLI binaries are never modified, wrapped with `LD_PRELOAD`, or replaced by shims.
- **No credential access**: `harnessbell` never reads, stores, intercepts, or proxies OAuth tokens or API keys.
- **Zero interactive interference**: Installed hooks check `HARNESSBELL_ACTIVE == "1"` first and exit immediately (`os._exit(0)`) when you run a coding CLI interactively outside `harnessbell run`.
"""
