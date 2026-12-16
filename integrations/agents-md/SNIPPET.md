# AGENTS.md Snippet

Drop the following section into your project's `AGENTS.md` to standardize supervised CLI runs:

```markdown
## Supervised Agent Runs (`harnessbell`)

- Wrap autonomous coding CLI invocations with `harnessbell run --cwd . --task-id <ID> -- <cmd> ...` so duplicate runs are blocked (`exit 2`) and state stays outside the repository (`~/.local/state/harnessbell/`).
- Check active runs with `harnessbell ps`.
- Clean up stale runs after an abrupt host crash with `harnessbell recover --cwd .`.
```
