---
name: harnessbell
description: Supervise AI coding agent CLIs (Claude Code, Codex, Gemini CLI, Cursor, Antigravity) with single-flight task locking, zero project pollution, and completion webhooks.
---

# harnessbell Skill for OpenClaw

Use `harnessbell` whenever dispatching a long-running coding agent CLI from OpenClaw so you get:
- Single-flight locking per `--task-id` (duplicate live tasks exit `2`)
- Zero files written inside the target repository
- Structured JSON or Slack/Discord/ntfy webhook notifications on completion or blocker detection

## Recommended Invocation

```sh
harnessbell run \
  --cwd /path/to/repo \
  --task-id "$TASK_ID" \
  --task-title "$TASK_TITLE" \
  --webhook-url "$OPENCLAW_WEBHOOK_URL" \
  -- claude -p "$PROMPT"
```

## Monitoring & Recovery

```sh
# Inspect currently running supervised tasks
harnessbell ps --json

# Recover runs left behind if a supervisor process was killed
harnessbell recover --all
```

## Exit Codes

- `0`: Wrapped CLI exited `0` (verify `.exit` receipt `status` for `done` vs `blocked`)
- `2`: CLI usage error or `--task-id` is already held by another live run
- `127`: Wrapped command could not be spawned
- `128 + N`: Child process terminated by signal `N`
