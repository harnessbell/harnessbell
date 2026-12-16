"""Additive lifecycle hook installer/uninstaller/status for AI coding CLIs."""
from __future__ import annotations

import contextlib
import copy
import difflib
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from typing import Any

from harnessbell.hooks import ADAPTERS

MARKER = "harnessbell"
TARGETS = ("claude", "codex", "gemini", "cursor", "agy")
CLAUDE_EVENTS = ("Stop", "Notification", "SessionEnd")
GEMINI_EVENTS = ("AfterAgent", "SessionEnd")


def resolve_harnessbell_cmd(explicit_cmd: list[str] | None = None) -> list[str]:
    """Return command tokens to invoke `harnessbell`, never hardcoding repo paths."""
    if explicit_cmd:
        return list(explicit_cmd)
    exe = shutil.which("harnessbell")
    if exe:
        return [exe]
    return [sys.executable, "-m", "harnessbell"]


def _shell_hook_cmd(base_cmd: list[str], source: str, empty_json: bool = False) -> str:
    quoted = " ".join(shlex.quote(part) for part in base_cmd)
    if empty_json:
        return f"{quoted} _hook --source {source} 2>/dev/null || echo '{{}}'"
    return f"{quoted} _hook --source {source} || true"


def _is_ours_cmd(command: Any) -> bool:
    return isinstance(command, str) and MARKER in command


# ---- JSON adapter transforms -----------------------------------------------
def _strip_nested_hooks(data: dict[str, Any]) -> dict[str, Any]:
    """Strip harnessbell commands from nested hooks.{Event}[].hooks[] structures.

    Only prunes empty event lists or an empty 'hooks' dict when at least one
    harnessbell-managed entry was actually removed, leaving unrelated configs untouched.
    """
    out = copy.deepcopy(data)
    hooks = out.get("hooks")
    if not isinstance(hooks, dict):
        return out
    removed = False
    for event in list(hooks.keys()):
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                orig_inner = group["hooks"]
                inner = [
                    h
                    for h in orig_inner
                    if not (isinstance(h, dict) and _is_ours_cmd(h.get("command")))
                ]
                if len(inner) != len(orig_inner):
                    removed = True
                if inner:
                    kept.append({**group, "hooks": inner})
            else:
                kept.append(group)
        if kept:
            hooks[event] = kept
        elif removed:
            del hooks[event]
    if removed:
        for event in list(hooks.keys()):
            if hooks[event] == []:
                del hooks[event]
        if not hooks:
            del out["hooks"]
    return out


def _claude_strip(data: dict[str, Any]) -> dict[str, Any]:
    return _strip_nested_hooks(data)


def _claude_add(data: dict[str, Any], cmd: str) -> dict[str, Any]:
    out = copy.deepcopy(data)
    hooks = out.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' must be a JSON object")
    for event in CLAUDE_EVENTS:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"'hooks.{event}' must be a JSON array")
        present = any(
            isinstance(h, dict) and _is_ours_cmd(h.get("command"))
            for g in groups
            if isinstance(g, dict)
            for h in (g.get("hooks") if isinstance(g.get("hooks"), list) else [])
        )
        if not present:
            groups.append({"hooks": [{"type": "command", "command": cmd, "timeout": 10}]})
    return out


def _gemini_strip(data: dict[str, Any]) -> dict[str, Any]:
    return _strip_nested_hooks(data)


def _gemini_add(data: dict[str, Any], cmd: str) -> dict[str, Any]:
    out = copy.deepcopy(data)
    hooks = out.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' must be a JSON object")
    for event in GEMINI_EVENTS:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"'hooks.{event}' must be a JSON array")
        present = any(
            isinstance(h, dict) and _is_ours_cmd(h.get("command"))
            for g in groups
            if isinstance(g, dict)
            for h in (g.get("hooks") if isinstance(g.get("hooks"), list) else [])
        )
        if not present:
            groups.append({"hooks": [{"type": "command", "command": cmd, "timeout": 10}]})
    return out


def _cursor_strip(data: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(data)
    hooks = out.get("hooks")
    removed = False
    if isinstance(hooks, dict):
        stop = hooks.get("stop")
        if isinstance(stop, list):
            kept = [
                h
                for h in stop
                if not (isinstance(h, dict) and _is_ours_cmd(h.get("command")))
            ]
            if len(kept) != len(stop):
                removed = True
            if kept:
                hooks["stop"] = kept
            elif removed:
                del hooks["stop"]
        if removed and not hooks:
            del out["hooks"]
    if removed and out == {"version": 1}:
        return {}
    return out


def _canonical_hooks_obj(target: str, data: dict[str, Any]) -> dict[str, Any]:
    """Normalize empty hook containers only for round-trip equivalence checks."""
    out = copy.deepcopy(data)
    hooks = out.get("hooks")
    if isinstance(hooks, dict):
        for event in list(hooks.keys()):
            if hooks[event] == []:
                del hooks[event]
        if not hooks:
            del out["hooks"]
    if target == "cursor" and out == {"version": 1}:
        return {}
    return out


def _cursor_add(data: dict[str, Any], cmd: str) -> dict[str, Any]:
    out = copy.deepcopy(data)
    if not out:
        out["version"] = 1
    hooks = out.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("'hooks' must be a JSON object")
    stop = hooks.setdefault("stop", [])
    if not isinstance(stop, list):
        raise ValueError("'hooks.stop' must be a JSON array")
    present = any(isinstance(h, dict) and _is_ours_cmd(h.get("command")) for h in stop)
    if not present:
        stop.append({"command": cmd})
    return out


def _agy_strip(data: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(data)
    out.pop(MARKER, None)
    return out


def _agy_add(data: dict[str, Any], cmd: str) -> dict[str, Any]:
    out = copy.deepcopy(data)
    if MARKER not in out:
        out[MARKER] = {"Stop": [{"type": "command", "command": cmd, "timeout": 10}]}
    return out


# ---- Codex ~/.codex/config.toml helpers ------------------------------------
_SECTION_RE = re.compile(r"^\s*\[[^\]]+\]")
_NOTIFY_RE = re.compile(r"^\s*notify\s*=")


def _codex_find_top_level_notify(lines: list[str]) -> tuple[int, int] | None:
    """Find (start_idx, end_idx_inclusive) of top-level `notify = ...` before first [section]."""
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _SECTION_RE.match(line):
            return None
        if _NOTIFY_RE.match(line):
            # Track bracket balance in case `notify = [...]` spans multiple lines.
            rhs = line.split("=", 1)[1]
            depth = rhs.count("[") - rhs.count("]")
            end = idx
            while depth > 0 and end + 1 < len(lines):
                end += 1
                depth += lines[end].count("[") - lines[end].count("]")
            return idx, end
    return None


def _codex_notify_line(base_cmd: list[str]) -> str:
    arr = json.dumps(base_cmd + ["_hook", "--source", "codex"], ensure_ascii=False)
    return f"notify = {arr} # {MARKER}\n"


def _codex_strip(text: str) -> str:
    lines = text.splitlines(keepends=True)
    span = _codex_find_top_level_notify(lines)
    if span is None:
        return text
    start, end = span
    block = "".join(lines[start : end + 1])
    if MARKER not in block:
        return text
    new_lines = lines[:start] + lines[end + 1 :]
    return "".join(new_lines)


def _codex_inspect(text: str) -> str:
    """Return 'installed' | 'conflict' | 'absent'."""
    lines = text.splitlines(keepends=True)
    span = _codex_find_top_level_notify(lines)
    if span is None:
        return "absent"
    start, end = span
    block = "".join(lines[start : end + 1])
    return "installed" if MARKER in block else "conflict"


def _codex_add(text: str, base_cmd: list[str]) -> tuple[str, str]:
    """Return (new_text, status) where status is 'ok' | 'noop' | 'manual_snippet_needed'."""
    status = _codex_inspect(text)
    if status == "installed":
        return text, "noop"
    if status == "conflict":
        return text, "manual_snippet_needed"
    notify_line = _codex_notify_line(base_cmd)
    lines = text.splitlines(keepends=True)
    insert_at = len(lines)
    for idx, line in enumerate(lines):
        if _SECTION_RE.match(line):
            insert_at = idx
            break
    if insert_at > 0 and not lines[insert_at - 1].endswith("\n"):
        lines[insert_at - 1] += "\n"
    new_lines = lines[:insert_at] + [notify_line] + lines[insert_at:]
    return "".join(new_lines), "ok"


def codex_manual_snippet(base_cmd: list[str]) -> str:
    """3-line wrapper snippet when user already has a custom Codex `notify`."""
    cmd_str = " ".join(shlex.quote(p) for p in base_cmd)
    return (
        "#!/bin/sh\n"
        f"{cmd_str} _hook --source codex \"$1\" >/dev/null 2>&1 || true\n"
        "exec /path/to/your-existing-notifier \"$@\""
    )


# ---- Generic plan / atomic write -------------------------------------------
def _dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _atomic_write_text(path: str, text: str, mode: int | None = None) -> None:
    real_path = os.path.realpath(os.path.abspath(path))
    parent = os.path.dirname(real_path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".harnessbell-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode & 0o7777)
        else:
            os.chmod(tmp, 0o644)
        os.replace(tmp, real_path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _resolve_targets(target_csv: str | None, home: str, mode: str) -> list[str]:
    if target_csv is not None:
        selected = [t.strip().lower() for t in target_csv.split(",") if t.strip()]
        invalid = [t for t in selected if t not in TARGETS]
        if invalid:
            raise ValueError(f"unknown target(s): {', '.join(invalid)} (valid: {', '.join(TARGETS)})")
        if not selected:
            raise ValueError("--target cannot be empty")
        # Preserve order without duplicates
        return list(dict.fromkeys(selected))
    detected: list[str] = []
    for t in TARGETS:
        adapter = ADAPTERS[t]
        if mode == "uninstall":
            if os.path.exists(adapter.config_path(home)):
                detected.append(t)
        elif adapter.detect(home):
            detected.append(t)
    return detected


def hooks_status(
    *,
    home: str | None = None,
    base_cmd: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Inspect detection and installation status for all 5 supported CLIs."""
    resolved_home = os.path.expanduser(home or "~")
    out: list[dict[str, Any]] = []
    for target in TARGETS:
        adapter = ADAPTERS[target]
        cfg_path = adapter.config_path(resolved_home)
        exists = os.path.isfile(cfg_path)
        detected = adapter.detect(resolved_home)
        installed_state = "not_installed"
        if exists:
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    raw = f.read()
                if target == "codex":
                    st_val = _codex_inspect(raw)
                    if st_val == "installed":
                        installed_state = "installed"
                    elif st_val == "conflict":
                        installed_state = "manual_snippet_needed"
                else:
                    data = json.loads(raw or "{}")
                    if isinstance(data, dict):
                        strip_fn = {
                            "claude": _claude_strip,
                            "gemini": _gemini_strip,
                            "cursor": _cursor_strip,
                            "agy": _agy_strip,
                        }[target]
                        if strip_fn(data) != data:
                            installed_state = "installed"
            except Exception:
                installed_state = "invalid_config"
        out.append({
            "target": target,
            "detected": detected,
            "config_path": cfg_path,
            "config_exists": exists,
            "status": installed_state,
            "installed": installed_state == "installed",
        })
    return out


def render_status_table(rows: list[dict[str, Any]]) -> str:
    headers = ("TARGET", "DETECTED", "STATUS", "CONFIG_PATH")
    table_rows = [
        (
            r["target"],
            "yes" if r["detected"] else "no",
            r["status"],
            r["config_path"],
        )
        for r in rows
    ]
    widths = [max(len(h), *(len(row[i]) for row in table_rows)) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))]
    for row in table_rows:
        lines.append("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))
    return "\n".join(lines) + "\n"


def apply_hooks(
    mode: str,
    *,
    target_csv: str | None = None,
    dry_run: bool = False,
    home: str | None = None,
    base_cmd: list[str] | None = None,
) -> dict[str, Any]:
    """Install or uninstall hooks additively with backup and round-trip checks."""
    resolved_home = os.path.expanduser(home or "~")
    cmd_tokens = resolve_harnessbell_cmd(base_cmd)
    targets = _resolve_targets(target_csv, resolved_home, mode)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    results: list[dict[str, Any]] = []

    for target in targets:
        adapter = ADAPTERS[target]
        cfg_path = adapter.config_path(resolved_home)
        existed = os.path.isfile(cfg_path)
        old_text = ""
        old_mode: int | None = None
        if existed:
            old_mode = os.stat(cfg_path).st_mode
            with open(cfg_path, "r", encoding="utf-8") as f:
                old_text = f.read()

        if target == "codex":
            if mode == "install":
                new_text, status = _codex_add(old_text, cmd_tokens)
                if status == "manual_snippet_needed":
                    results.append({
                        "target": target,
                        "config_path": cfg_path,
                        "action": "manual_snippet_needed",
                        "changed": False,
                        "snippet": codex_manual_snippet(cmd_tokens),
                    })
                    continue
            else:
                if not existed:
                    results.append({
                        "target": target,
                        "config_path": cfg_path,
                        "action": "noop",
                        "changed": False,
                    })
                    continue
                new_text = _codex_strip(old_text)
            if _codex_strip(new_text).rstrip("\n") != _codex_strip(old_text).rstrip("\n"):
                raise RuntimeError(f"{cfg_path}: round-trip verification failed")
        else:
            if mode == "uninstall" and not existed:
                results.append({
                    "target": target,
                    "config_path": cfg_path,
                    "action": "noop",
                    "changed": False,
                })
                continue
            raw_obj = json.loads(old_text) if old_text.strip() else {}
            if not isinstance(raw_obj, dict):
                raise RuntimeError(f"{cfg_path}: top-level JSON must be an object")
            cmd_str = _shell_hook_cmd(cmd_tokens, target, empty_json=adapter.outputs_empty_json)
            add_fn, strip_fn = {
                "claude": (_claude_add, _claude_strip),
                "gemini": (_gemini_add, _gemini_strip),
                "cursor": (_cursor_add, _cursor_strip),
                "agy": (_agy_add, _agy_strip),
            }[target]
            new_obj = add_fn(raw_obj, cmd_str) if mode == "install" else strip_fn(raw_obj)
            if _canonical_hooks_obj(target, strip_fn(new_obj)) != _canonical_hooks_obj(
                target, strip_fn(raw_obj)
            ):
                raise RuntimeError(f"{cfg_path}: round-trip verification failed")
            new_text = old_text if new_obj == raw_obj else _dump_json(new_obj)

        changed = new_text != old_text
        diff_text = "".join(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=cfg_path,
                tofile=f"{cfg_path} (new)",
            )
        )
        backup_path: str | None = None
        if changed and not dry_run:
            real_cfg = os.path.realpath(os.path.abspath(cfg_path))
            if existed:
                backup_path = f"{real_cfg}.harnessbell-bak-{stamp}"
                shutil.copy2(real_cfg, backup_path)
            _atomic_write_text(real_cfg, new_text, mode=old_mode)

        results.append({
            "target": target,
            "config_path": cfg_path,
            "action": ("dry_run" if dry_run else mode) if changed else "noop",
            "changed": changed,
            "backup": backup_path,
            "diff": diff_text,
        })

    return {
        "mode": mode,
        "dry_run": dry_run,
        "targets": targets,
        "results": results,
    }
