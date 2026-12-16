# n8n Webhook Integration

Trigger an **n8n** workflow whenever an AI coding agent run finishes, gets blocked waiting for approval, or exits with an error.

## 1. Create an n8n Webhook Trigger

1. Add a **Webhook** node in n8n with HTTP Method `POST`.
2. Copy the Production (or Test) Webhook URL.

## 2. Run Your Agent via `harnessbell`

```sh
export HARNESSBELL_WEBHOOK_URL="https://n8n.example.com/webhook/agent-complete"
export HARNESSBELL_WEBHOOK_FORMAT="json"

harnessbell run \
  --cwd /path/to/repo \
  --task-id "ISSUE-104" \
  --task-title "Refactor billing retries" \
  -- codex exec "Refactor retry backoff and run pytest"
```

## 3. Payload Received by n8n

```json
{
  "schema": 1,
  "run_id": "codex-1765863000-4219-a1b2c3",
  "task_id": "ISSUE-104",
  "task_title": "Refactor billing retries",
  "source": "codex",
  "status": "done",
  "exit_code": 0,
  "signal": null,
  "duration_sec": 42.1,
  "summary": "Refactor billing retries: done (exit 0)",
  "cwd": "/path/to/repo",
  "exit_file": "/home/user/.local/state/harnessbell/runs/repo-1234567890ab/codex-1765863000-4219-a1b2c3.exit",
  "finished_at": "2026-12-16T13:30:00.000+08:00"
}
```

Route on `{{$json.status}}` (`done`, `blocked`, or `error`) in an n8n **Switch** node.
