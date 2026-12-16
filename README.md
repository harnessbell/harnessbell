<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img src="assets/banner-light.svg" alt="HarnessBell — Zero-dependency process supervisor and completion bell for AI coding agents" width="100%" />
  </picture>
</p>

<p align="center">
  <a href="https://github.com/harnessbell/harnessbell/actions/workflows/ci.yml"><img src="https://github.com/harnessbell/harnessbell/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://pypi.org/project/harnessbell/"><img src="https://img.shields.io/pypi/v/harnessbell?color=10b981" alt="PyPI" /></a>
  <a href="https://pypi.org/project/harnessbell/"><img src="https://img.shields.io/pypi/pyversions/harnessbell?color=3b82f6" alt="Python" /></a>
  <img src="https://img.shields.io/badge/dependencies-0%20(stdlib%20only)-f59e0b" alt="Dependencies: 0 (stdlib only)" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-64748b" alt="License: MIT" /></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <strong>Zero-dependency process supervisor, single-flight task lock, unified lifecycle hooks, and parallel completion webhooks for AI coding agent CLIs</strong><br />
  <sub>Claude Code · OpenAI Codex CLI · Gemini CLI · Cursor CLI · Antigravity (<code>agy</code>) · Any POSIX CLI</sub>
</p>

<br />

## Why HarnessBell?

Running coding agents from cron, bots, CI, or multiple terminal tabs breaks in predictable ways. HarnessBell wraps any agent CLI in a thin, POSIX-native supervisor without touching your repository or altering official CLI binaries.

| Problem | Without HarnessBell | With HarnessBell |
| :--- | :--- | :--- |
| **Duplicate runs** | Two bots or cron triggers edit the same task concurrently | `--task-id` acquires a single-flight `flock` + registry check; duplicate live runs exit `2` immediately |
| **Dirty workspaces** | Temp PID files, logs, and receipts pollute `git status` | **Zero bytes written inside `--cwd`**; all state lives in `~/.local/state/harnessbell` (`realpath` enforced) |
| **Fragmented hooks** | 5 CLIs use 5 different hook/JSON/TOML/argv schemas | One additive `harnessbell hooks install` normalizes events and exits immediately in interactive sessions |
| **Silent crashes (`SIGKILL`)** | Dead wrapper leaves stale locks and hanging downstream pipelines | `harnessbell recover` sweeps vanished wrappers and writes terminal `.exit` receipts |
| **Waiting for notifications** | Polling logs or maintaining per-CLI notification scripts | Built-in parallel multi-target `auto \| json \| slack \| discord \| ntfy` webhooks sharing a 5s hard cap |

<br />

## Architecture

HarnessBell isolates all locking, state tracking, and normalized lifecycle events outside your workspace, then fans out completion alerts across every configured webhook target concurrently within a strict 5-second wall-clock budget.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img src="assets/architecture-light.svg" alt="HarnessBell Architecture and Parallel Webhook Fan-Out" width="100%" />
  </picture>
</p>

<br />

## For AI Agents

Copy and paste this instruction to your AI coding assistant or bot (**OpenClaw**, **OpenMausBot**, **Claude Code**, **Codex**, or **Cursor**) to set up HarnessBell automatically:

```text
Read https://raw.githubusercontent.com/harnessbell/harnessbell/main/SKILL.md and set up harnessbell for dispatching coding agents.
```

Once installed, agents can also print the same embedded manual offline via `harnessbell skill`.

<br />

## Quickstart

Install with `uv`, `pipx`, or `brew` (or download standalone `harnessbell.pyz` from Releases):

```sh
uv tool install harnessbell
harnessbell hooks install
harnessbell run --cwd /path/to/repo --task-id FEAT-42 --webhook-url https://ntfy.sh/my-agent -- claude -p "Add OAuth callback tests"
```

Check live runs or recover after a crash:

```sh
harnessbell ps
harnessbell recover --all
```

<br />

## Demo

Record or preview the 15-second terminal workflow using [VHS](https://github.com/charmbracelet/vhs):

```sh
vhs scripts/demo.tape
```

Key workflow shown in [`scripts/demo.tape`](scripts/demo.tape):

1. `harnessbell hooks status` — inspect detected CLIs and hook status.
2. `harnessbell run --task-id FEAT-42 --task-title 'Add OAuth callback tests' -- ...` — supervise a task with single-flight locking and completion notifications.
3. `harnessbell ps` & `harnessbell recover --dry-run` — inspect live runs and verify crash recovery.

<br />

## Compatibility Matrix

### AI Coding CLIs (Hooks & Event Normalization)

| Harness CLI | `--source` | Config Path | Hook Transport | Event Normalization |
| :--- | :--- | :--- | :--- | :--- |
| **Claude Code** | `claude` | `~/.claude/settings.json` | stdin JSON + transcript tail | `Stop`, `Notification` (`blocked`), `SessionEnd` |
| **OpenAI Codex CLI** | `codex` | `~/.codex/config.toml` | argv JSON | `agent-turn-complete` (never overwrites custom `notify`) |
| **Gemini CLI** | `gemini` | `~/.gemini/settings.json` | stdin JSON (`{}` fast reply) | `AfterAgent`, `SessionEnd` |
| **Cursor CLI** | `cursor` | `~/.cursor/hooks.json` | stdin JSON | `stop` |
| **Antigravity (`agy`)** | `agy` | `~/.gemini/config/hooks.json` | stdin JSON + transcript tail (`{}` fast reply) | `Stop` (filters out subagents) |
| **Any command** | `generic` | — | Process exit / signal / tail | `done` / `blocked` / `error` |

### Outer Orchestrators & Schedulers

Ready-to-copy templates live in [`integrations/`](integrations/):

- [`integrations/openclaw/SKILL.md`](integrations/openclaw/SKILL.md) — OpenClaw agent skill
- [`integrations/openmausbot/README.md`](integrations/openmausbot/README.md) — OpenMausBot worker supervision
- [`integrations/agents-md/SNIPPET.md`](integrations/agents-md/SNIPPET.md) — drop-in `AGENTS.md` snippet
- [`integrations/n8n/README.md`](integrations/n8n/README.md) — n8n Webhook node payload routing
- [`integrations/cron-systemd/README.md`](integrations/cron-systemd/README.md) — Cron and `systemd` user timers

<br />

## ToS & Credential Safety

HarnessBell is designed to respect CLI Terms of Service and user credentials:

- **No binary patching**: Official CLI executables are never modified or wrapped with `LD_PRELOAD` or shims.
- **No credential access**: HarnessBell never reads, stores, intercepts, or proxies OAuth tokens or API keys.
- **Zero interference in interactive sessions**: Installed hooks check `HARNESSBELL_ACTIVE == "1"` first and exit immediately (`os._exit(0)`) when you run a CLI interactively.
- **Additive & reversible**: `harnessbell hooks install` creates timestamped backups (`*.harnessbell-bak-<timestamp>`), verifies round-trip equivalence before writing, never overwrites custom Codex `notify` settings, and cleanly removes only its own entries via `harnessbell hooks uninstall`.

<br />

## CLI Reference

### `harnessbell run`

```text
harnessbell run [--cwd <dir>] [--run-id <id>] [--task-id <id>] [--task-title <text>]
               [--source auto|claude|codex|gemini|cursor|agy|generic]
               [--state-file <path>]
               [--webhook-url <url>]... [--webhook-format auto|json|slack|discord|ntfy]
               [--no-blocked-scan]
               -- <cmd> [args...]
```

Exit codes match the wrapped child (`rc`, `128 + signum` on signal, `127` on spawn failure, `2` on invalid CLI args or duplicate live `--task-id`).

### `harnessbell ps`

```text
harnessbell ps [--cwd <dir>] [--all] [--json]
```

Lists live supervised runs from `<STATE_HOME>/active-runs.json` after probing PID liveness.

### `harnessbell recover`

```text
harnessbell recover [--cwd <dir> | --all] [--dry-run]
```

Finalizes runs whose wrapper died (`SIGKILL`/reboot) while leaving runs whose child PID is still alive untouched. Outputs NDJSON.

### `harnessbell hooks`

```text
harnessbell hooks status [--json]
harnessbell hooks install [--target <csv>] [--dry-run]
harnessbell hooks uninstall [--target <csv>] [--dry-run]
```

Auto-detects installed CLIs when `--target` is omitted.

### `harnessbell skill`

```text
harnessbell skill
```

Prints the embedded [`SKILL.md`](SKILL.md) Agent Skill manual to stdout (works offline in wheel, `uvx`, `pipx`, Homebrew, and `harnessbell.pyz` installs).

<br />

## Environment Variables & Webhooks

| Variable | Purpose |
| :--- | :--- |
| `HARNESSBELL_HOME` | Override `<STATE_HOME>` (default: `$XDG_STATE_HOME/harnessbell` or `~/.local/state/harnessbell`) |
| `HARNESSBELL_TASK_ID` | Default `--task-id` when omitted |
| `HARNESSBELL_WEBHOOK_URL` | Completion webhook URL(s) (`http://` or `https://`; supports comma/newline-separated values) |
| `HARNESSBELL_WEBHOOK_URLS` | Additional completion webhook URLs (comma/newline-separated) |
| `HARNESSBELL_WEBHOOK_FORMAT` | `auto` (default), `json`, `slack`, `discord`, `ntfy` |
| `HARNESSBELL_WEBHOOK_TIMEOUT` | Shared wall-clock cap in seconds (`0 < t <= 5.0`, default `5.0`) |
| `HARNESSBELL_HOOK_CMD` | Detached shell command spawned on events (`HARNESSBELL_EVENT_FILE`, `HARNESSBELL_EVENT_STATUS`, `HARNESSBELL_EVENT_NAME`) |
| `HARNESSBELL_BLOCKED_PATTERNS` | Extra comma-separated blocked phrases, or `off` to disable heuristic scanning |

HarnessBell supports **native multi-target webhook fanout**:

- Repeat `--webhook-url` on `harnessbell run` to add per-invocation callbacks while preserving global defaults in `HARNESSBELL_WEBHOOK_URL` and `HARNESSBELL_WEBHOOK_URLS` (comma- or newline-separated).
- All sources are merged, deduplicated while preserving input order, and delivered concurrently in parallel threads under a single shared deadline (`HARNESSBELL_WEBHOOK_TIMEOUT`, 5s max).
- Each URL independently runs `auto` format detection (`hooks.slack.com` → Slack, `discord.com/api/webhooks/` → Discord, `ntfy.sh` → ntfy, otherwise structured JSON `schema: 1`) and loopback proxy bypass (`localhost`, `127.0.0.1`, `::1` bypass `HTTP_PROXY` / `HTTPS_PROXY`).
- Failure or timeout on one target never blocks other targets and never alters the wrapped command's exit code. Terminal state records `"ok"`, `"partial"`, `"failed"`, or `"skipped"`, and webhook URLs/tokens are never written to state JSON or logs.

```sh
# Fan out to a local bot JSON callback and an ntfy topic in one run
harnessbell run --cwd /path/to/repo --task-id FEAT-42 \
  --webhook-url http://127.0.0.1:8787/hooks/harnessbell \
  --webhook-url https://ntfy.sh/my-agent \
  -- claude -p "Implement feature"
```

<br />

## License

[MIT](LICENSE) — Copyright (c) 2026 HarnessBell Contributors.
