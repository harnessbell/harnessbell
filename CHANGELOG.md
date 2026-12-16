# Changelog

All notable changes to `harnessbell` are documented in this file.

## [0.1.0] - 2026-12-16

### Added
- Initial public release of `harnessbell` (Python ≥ 3.10, zero third-party runtime dependencies, PEP 639 packaging metadata).
- `harnessbell run`: supervised process wrapper with single-flight `fcntl.flock` task locking (`--task-id`), `SIGTERM`/`SIGHUP` forwarding, 16KB output tail capture, atomic `<run_id>.json` / `<run_id>.exit` receipts, and terminal status verification (`done` | `blocked` | `error`).
- `harnessbell ps`: lockless active-runs inspection (`--cwd`, `--all`, `--json`) with PID liveness checks.
- `harnessbell recover`: pull-based orphan recovery (`--cwd`, `--all`, `--dry-run`) for runs whose wrapper vanished while preserving runs whose child PID is still alive.
- `harnessbell hooks`: additive, timestamp-backed hook installer/uninstaller/status for Claude Code, OpenAI Codex CLI, Gemini CLI, Cursor CLI, and Antigravity (`agy`), including Codex custom `notify` preservation.
- `harnessbell _hook`: sub-10ms fast-exit gate when `HARNESSBELL_ACTIVE != "1"` and structured event mapping with 5-second deduplication.
- Native multi-target completion webhook parallel fanout (`auto`, `json`, `slack`, `discord`, `ntfy`):
  - Repeatable `--webhook-url` on `harnessbell run` (`argparse` `action="append"`), merged and deduplicated while preserving input order with global defaults from `HARNESSBELL_WEBHOOK_URL` and `HARNESSBELL_WEBHOOK_URLS` (comma- and newline-separated).
  - Concurrent thread-based delivery sharing a single 5s hard wall-clock deadline (`HARNESSBELL_WEBHOOK_TIMEOUT`) without multiplying wait time across targets.
  - Per-URL `detect_format` and loopback-only proxy bypass (`localhost`, `127.0.0.1`, `::1`), with isolated result status (`ok` | `partial` | `failed` | `skipped`) and zero impact on wrapped child exit codes.
  - Strict URL/secret redaction: webhook URLs and path tokens/keys are never persisted to `<run_id>.json` or `internal.log`, which records only sanitized fanout summaries (e.g. `webhook fanout: 2/2 ok`).
- Standalone executable zipapp builder (`scripts/build_pyz.py` → `dist/harnessbell.pyz`) and integration guides under `integrations/`.
- Agent-first documentation and CLI discovery: root `SKILL.md` and `harnessbell skill` subcommand (embedded `harnessbell.skill_doc`) with setup, verification, and safety instructions.
