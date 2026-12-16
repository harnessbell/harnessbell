"""Top-level CLI router for harnessbell."""
from __future__ import annotations

import os
import sys


def _hook_fast_path(argv: list[str]) -> None:
    """Fast path for `harnessbell _hook` before importing json, argparse, or state."""
    source = ""
    for i, arg in enumerate(argv):
        if arg == "--source" and i + 1 < len(argv):
            source = argv[i + 1]
            break
        if arg.startswith("--source="):
            source = arg.split("=", 1)[1]
            break
    if source in ("gemini", "agy"):
        try:
            sys.stdout.write("{}\n")
            sys.stdout.flush()
        except Exception:
            pass
    if os.environ.get("HARNESSBELL_ACTIVE") != "1":
        os._exit(0)


def _cmd_run(argv: list[str]) -> int:
    import argparse
    from harnessbell import runner, webhook

    parser = argparse.ArgumentParser(
        prog="harnessbell run",
        description="Run an AI coding CLI or shell command with supervision and single-flight locking.",
    )
    parser.add_argument("--cwd", default=".", help="Target project directory (default: .)")
    parser.add_argument("--run-id", default=None, help="Explicit unique run ID")
    parser.add_argument("--task-id", default=None, help="Single-flight task lock ID (or HARNESSBELL_TASK_ID)")
    parser.add_argument("--task-title", default=None, help="Human-readable task title")
    parser.add_argument("--source", default="auto", choices=runner.SOURCE_CHOICES, help="Harness source")
    parser.add_argument("--state-file", default=None, help="Explicit state JSON path (must be outside --cwd)")
    parser.add_argument(
        "--webhook-url",
        action="append",
        default=None,
        help="Completion webhook URL (repeatable; merges with env vars)",
    )
    parser.add_argument("--webhook-format", default=None, choices=webhook.WEBHOOK_FORMATS, help="Webhook payload format")
    parser.add_argument("--no-blocked-scan", action="store_true", help="Disable heuristic output blocked-phrase scan")

    if "--" not in argv:
        if any(a in ("-h", "--help") for a in argv):
            parser.print_help()
            return 0
        sys.stderr.write("harnessbell run: missing '--' before command\n")
        return 2

    split = argv.index("--")
    opts, cmd = argv[:split], argv[split + 1 :]
    if not cmd:
        sys.stderr.write("harnessbell run: missing command after '--'\n")
        return 2

    try:
        ns = parser.parse_args(opts)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    return runner.run_command(
        cmd,
        cwd=ns.cwd,
        run_id=ns.run_id,
        task_id=ns.task_id,
        task_title=ns.task_title,
        source=ns.source,
        state_file=ns.state_file,
        webhook_url=ns.webhook_url,
        webhook_format=ns.webhook_format,
        no_blocked_scan=ns.no_blocked_scan,
    )


def _cmd_ps(argv: list[str]) -> int:
    import argparse
    import json
    from harnessbell import registry as reg
    from harnessbell import state as st

    parser = argparse.ArgumentParser(prog="harnessbell ps", description="List active supervised runs.")
    parser.add_argument("--cwd", default=None, help="Filter runs by project directory")
    parser.add_argument("--all", action="store_true", dest="show_all", help="Include stale dead entries")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    runs = reg.list_runs(cwd=ns.cwd, show_all=ns.show_all)
    if ns.as_json:
        sys.stdout.write(json.dumps({"schema": st.SCHEMA_VERSION, "runs": runs}, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(reg.render_ps_table(runs, show_all=ns.show_all))
    return 0


def _cmd_recover(argv: list[str]) -> int:
    import argparse
    import json
    from harnessbell import registry as reg

    parser = argparse.ArgumentParser(prog="harnessbell recover", description="Recover orphaned runs.")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--cwd", default=None, help="Project directory to recover (default: .)")
    scope.add_argument("--all", action="store_true", dest="sweep_all", help="Sweep all projects in <STATE_HOME>")
    parser.add_argument("--dry-run", action="store_true", help="Report recoverable runs without modifying state")
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if ns.sweep_all:
        items = reg.recover_all(dry_run=ns.dry_run)
    else:
        target_cwd = ns.cwd or "."
        if not os.path.isdir(target_cwd):
            sys.stderr.write(f"harnessbell recover: --cwd is not a directory: {target_cwd}\n")
            return 2
        items = reg.recover_project(target_cwd, dry_run=ns.dry_run)

    for item in items:
        sys.stdout.write(json.dumps(item, ensure_ascii=False) + "\n")
    return 0


def _cmd_hooks(argv: list[str]) -> int:
    import argparse
    import json
    from harnessbell import installer

    parser = argparse.ArgumentParser(prog="harnessbell hooks", description="Manage additive CLI lifecycle hooks.")
    sub = parser.add_subparsers(dest="action")

    p_status = sub.add_parser("status", help="Show detection and hook installation status")
    p_status.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    p_install = sub.add_parser("install", help="Install additive hooks for detected or targeted CLIs")
    p_install.add_argument("--target", default=None, help="Comma-separated targets (claude,codex,gemini,cursor,agy)")
    p_install.add_argument("--dry-run", action="store_true", help="Preview diffs without writing")

    p_uninstall = sub.add_parser("uninstall", help="Remove only harnessbell-managed hook entries")
    p_uninstall.add_argument("--target", default=None, help="Comma-separated targets (claude,codex,gemini,cursor,agy)")
    p_uninstall.add_argument("--dry-run", action="store_true", help="Preview diffs without writing")

    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if not ns.action:
        parser.print_help()
        return 2

    if ns.action == "status":
        rows = installer.hooks_status()
        if ns.as_json:
            sys.stdout.write(json.dumps({"targets": rows}, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stdout.write(installer.render_status_table(rows))
        return 0

    try:
        report = installer.apply_hooks(
            ns.action,
            target_csv=ns.target,
            dry_run=ns.dry_run,
        )
    except ValueError as exc:
        sys.stderr.write(f"harnessbell hooks {ns.action}: {exc}\n")
        return 2
    except Exception as exc:
        sys.stderr.write(f"harnessbell hooks {ns.action}: {exc}\n")
        return 1

    if not report["targets"]:
        sys.stdout.write("No supported AI coding CLI targets detected.\n")
        return 0

    for item in report["results"]:
        target = item["target"]
        action = item["action"]
        cfg = item["config_path"]
        if action == "manual_snippet_needed":
            sys.stdout.write(
                f"! {target}: existing custom notify in {cfg} preserved (manual_snippet_needed).\n"
                "  Add this 3-line wrapper to chain harnessbell with your existing notifier:\n\n"
            )
            for line in item["snippet"].splitlines():
                sys.stdout.write(f"    {line}\n")
            sys.stdout.write("\n")
        elif action == "noop":
            sys.stdout.write(f"= {target}: no change ({cfg})\n")
        else:
            if item.get("diff"):
                sys.stdout.write(item["diff"])
            if ns.dry_run:
                sys.stdout.write(f"~ {target}: dry-run ({cfg})\n")
            else:
                sys.stdout.write(f"+ {target}: {action}ed ({cfg})\n")
                if item.get("backup"):
                    sys.stdout.write(f"  backup: {item['backup']}\n")
    return 0


def _cmd_skill(argv: list[str]) -> int:
    import argparse
    from harnessbell.skill_doc import SKILL_DOC

    parser = argparse.ArgumentParser(
        prog="harnessbell skill",
        description="Print the embedded Agent Skill manual (SKILL.md) to stdout.",
    )
    try:
        parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    sys.stdout.write(SKILL_DOC)
    if not SKILL_DOC.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def _print_top_help() -> None:
    from harnessbell import __version__

    sys.stdout.write(
        f"harnessbell {__version__}\n"
        "Usage: harnessbell <command> [options]\n\n"
        "Commands:\n"
        "  run       Supervise a coding agent CLI or command with single-flight locking\n"
        "  ps        List active supervised runs\n"
        "  recover   Recover orphaned runs whose wrapper vanished\n"
        "  hooks     Install, uninstall, or inspect additive CLI lifecycle hooks\n"
        "  skill     Print the embedded Agent Skill manual (SKILL.md) to stdout\n"
        "  version   Print harnessbell version\n"
    )


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if args and args[0] == "_hook":
        _hook_fast_path(args[1:])
        from harnessbell.hooks import handle_hook

        return handle_hook(args[1:], fast_exit_on_inactive=False, emit_empty_json=False)

    if not args or args[0] in ("-h", "--help"):
        _print_top_help()
        return 0

    if args[0] in ("--version", "-V", "version"):
        from harnessbell import __version__

        sys.stdout.write(f"harnessbell {__version__}\n")
        return 0

    cmd, rest = args[0], args[1:]
    if cmd == "run":
        return _cmd_run(rest)
    if cmd == "ps":
        return _cmd_ps(rest)
    if cmd == "recover":
        return _cmd_recover(rest)
    if cmd == "hooks":
        return _cmd_hooks(rest)
    if cmd == "skill":
        return _cmd_skill(rest)

    sys.stderr.write(f"harnessbell: unknown command {cmd!r}\n")
    return 2
