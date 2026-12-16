# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in `harnessbell`, please report it privately via GitHub Security Advisories at:

- https://github.com/harnessbell/harnessbell/security/advisories/new

Please do not open a public GitHub issue for security vulnerabilities.

## Security Guarantees & Design Boundaries

`harnessbell` enforces strict isolation guarantees by design:

1. **Zero Credential Access**: `harnessbell` never reads, stores, intercepts, or proxies OAuth tokens, API keys, or CLI auth files (`~/.claude/`, `~/.codex/`, `~/.gemini/`, etc. are only touched for additive lifecycle hook registration via `harnessbell hooks install`).
2. **Zero Project Pollution**: All state files, locks, logs, and `.exit` receipts are written exclusively under `<STATE_HOME>` (`$HARNESSBELL_HOME`, `$XDG_STATE_HOME/harnessbell`, or `~/.local/state/harnessbell`), guarded by `realpath`-resolved `write_allowed(path, cwd)` checks that reject symlink traversal into `--cwd`.
3. **No Secret Logging**: Webhook URLs (which may contain bearer tokens) are never written to `internal.log` or state files.
4. **Zero Third-Party Dependencies**: `harnessbell` uses 100% Python standard library at runtime (`dependencies = []`).
