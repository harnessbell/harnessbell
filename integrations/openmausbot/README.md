# OpenMausBot Integration

`harnessbell` pairs with **OpenMausBot** as an external process supervisor for local AI coding agent CLIs without touching the target repository or modifying official CLI binaries.

## Setup

1. Install `harnessbell` and register additive CLI hooks:

```sh
uv tool install harnessbell
harnessbell hooks install
```

2. Wrap OpenMausBot worker invocations with `harnessbell run`:

```sh
# Optional: override harnessbell state root (must stay outside --cwd; defaults to $XDG_STATE_HOME/harnessbell or ~/.local/state/harnessbell)
# export HARNESSBELL_HOME="/var/lib/harnessbell"

# Optional: enable strict headless lead-guard enforcement for autonomous bot dispatch
# export LEAD_GUARD_STRICT=1

# Optional global notification endpoints (comma- or newline-separated)
export HARNESSBELL_WEBHOOK_URL="https://ntfy.sh/team-alerts"

# Per-dispatch callback URLs merge with env defaults and fan out in parallel
harnessbell run \
  --cwd /path/to/workspace \
  --task-id "${TASK_ID}" \
  --task-title "${TASK_TITLE}" \
  --webhook-url "http://127.0.0.1:8787/hooks/harnessbell" \
  --webhook-format auto \
  -- claude -p "${PROMPT}"
```

`harnessbell` deduplicates merged targets (`HARNESSBELL_WEBHOOK_URL`, `HARNESSBELL_WEBHOOK_URLS`, and repeatable `--webhook-url` flags), delivers them concurrently within one shared 5s deadline, applies format detection (`json`, `slack`, `discord`, `ntfy`) per URL, and bypasses `HTTP_PROXY` / `HTTPS_PROXY` for loopback receivers (`127.0.0.1`, `localhost`, `::1`). Optional `HARNESSBELL_HOME` relocates state files outside the workspace, and `LEAD_GUARD_STRICT=1` enforces strict non-interactive guardrails for headless orchestrators. Webhook URLs and tokens are never written to state files or logs.

## Live Inspection & Crash Recovery

```sh
# Machine-readable live run list for OpenMausBot status polling
harnessbell ps --json

# Sweep and finalize orphaned runs if a host rebooted mid-task
harnessbell recover --all
```
