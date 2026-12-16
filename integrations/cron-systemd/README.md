# Cron & systemd Timer Integration

Use `harnessbell` inside scheduled `cron` jobs or `systemd` user timers to prevent overlapping agent runs (`--task-id` single-flight locking) and recover orphaned state automatically.

## Cron Example

```cron
# Run nightly maintenance at 02:00; exit 2 silently if previous run is still live
0 2 * * * HARNESSBELL_WEBHOOK_URL="https://ntfy.sh/my-nightly-agent" /usr/local/bin/harnessbell run --cwd /srv/app --task-id nightly-lint -- claude -p "Fix lint warnings" >/dev/null 2>&1
```

## systemd User Service & Timer

`~/.config/systemd/user/harnessbell-nightly.service`:

```ini
[Unit]
Description=Supervised nightly coding agent run

[Service]
Type=oneshot
Environment=HARNESSBELL_WEBHOOK_URL=https://hooks.slack.com/services/T00/B00/XXX
ExecStartPre=/usr/local/bin/harnessbell recover --cwd /srv/app
ExecStart=/usr/local/bin/harnessbell run --cwd /srv/app --task-id nightly-audit -- gemini -p "Audit dependency CVEs"
```

`~/.config/systemd/user/harnessbell-nightly.timer`:

```ini
[Unit]
Description=Run nightly coding agent audit

[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
```

Enable with:

```sh
systemctl --user daemon-reload
systemctl --user enable --now harnessbell-nightly.timer
```
