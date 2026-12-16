"""Adapter registry and `_hook` runtime entrypoint."""
from __future__ import annotations

import os
import sys
import time
from typing import Any

from harnessbell.hooks.antigravity import AntigravityAdapter
from harnessbell.hooks.base import DEDUPE_WINDOW_SEC, HookAdapter
from harnessbell.hooks.claude import ClaudeAdapter
from harnessbell.hooks.codex import CodexAdapter
from harnessbell.hooks.cursor import CursorAdapter
from harnessbell.hooks.gemini import GeminiAdapter

ADAPTERS: dict[str, HookAdapter] = {
    "claude": ClaudeAdapter(),
    "codex": CodexAdapter(),
    "gemini": GeminiAdapter(),
    "cursor": CursorAdapter(),
    "agy": AntigravityAdapter(),
}

EMPTY_JSON_SOURCES = frozenset({"gemini", "agy"})


def extract_source(argv: list[str]) -> str:
    """Fast-parse `--source <val>` or `--source=<val>` without importing argparse."""
    for i, arg in enumerate(argv):
        if arg == "--source" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--source="):
            return arg.split("=", 1)[1]
    return ""


def handle_hook(
    argv: list[str],
    *,
    fast_exit_on_inactive: bool = True,
    emit_empty_json: bool = True,
) -> int:
    """Process a hook event from an AI coding CLI. Always returns 0."""
    source = extract_source(argv)
    if emit_empty_json and source in EMPTY_JSON_SOURCES:
        try:
            sys.stdout.write("{}\n")
            sys.stdout.flush()
        except Exception:
            pass
    if os.environ.get("HARNESSBELL_ACTIVE") != "1":
        if fast_exit_on_inactive:
            os._exit(0)
        return 0

    from harnessbell import state as st

    try:
        adapter = ADAPTERS.get(source)
        if adapter is None:
            return 0
        state_file = os.environ.get(st.ENV_STATE_FILE, "")
        run_id = os.environ.get(st.ENV_RUN_ID, "")
        if not state_file or not os.path.isabs(state_file):
            return 0
        project_dir = os.environ.get(st.ENV_PROJECT_DIR) or ""
        rec_dir = os.environ.get(st.ENV_RECORD_DIR) or os.path.dirname(state_file)
        if (
            not project_dir
            or not os.path.isabs(rec_dir)
            or not st.write_allowed(state_file, project_dir)
            or not st.write_allowed(rec_dir, project_dir)
        ):
            if project_dir:
                st.internal_log(
                    st.record_dir(project_dir),
                    f"hook: state or record path inside project ignored run={run_id}",
                    cwd=project_dir,
                )
            return 0

        payload = adapter.read_payload(argv)
        parsed = adapter.parse(payload)
        if parsed is None:
            return 0
        event_name, hook_status, summary, session_id = parsed
        clean_summary = st.snip(summary)
        now = st.now_iso()

        with st.state_lock(state_file, cwd=project_dir):
            state_data: dict[str, Any] = st.read_json(state_file)
            key = f"{source}:{event_name}"
            dedupe = state_data.get("_dedupe") if isinstance(state_data.get("_dedupe"), dict) else {}
            last_ts = dedupe.get(key)
            wall = time.time()
            if isinstance(last_ts, (int, float)) and 0 <= wall - last_ts < DEDUPE_WINDOW_SEC:
                st.internal_log(rec_dir, f"dedupe: run={run_id} event={key}", cwd=project_dir)
                return 0
            dedupe[key] = wall
            state_data.setdefault("run_id", run_id)
            state_data.setdefault("source", source)
            state_data.update({
                "_dedupe": dedupe,
                "last_hook_event": event_name,
                "hook_status": hook_status,
                "summary": clean_summary,
                "session_id": session_id,
                "updated_at": now,
            })
            if hook_status == "blocked" and not state_data.get("finished_at"):
                state_data["status"] = "blocked"
            st.atomic_write_json(state_file, state_data, cwd=project_dir)

            event = {
                "ts": now,
                "run_id": state_data.get("run_id") or run_id,
                "source": source,
                "origin": "harnessbell-hook",
                "event": event_name,
                "status": state_data.get("status"),
                "hook_status": hook_status,
                "summary": clean_summary,
                "session_id": session_id,
                "state_file": state_file,
                "cwd": project_dir,
            }
            st.publish_event(rec_dir, event, cwd=project_dir)
    except Exception as exc:
        try:
            proj = os.environ.get(st.ENV_PROJECT_DIR) or ""
            rdir = os.environ.get(st.ENV_RECORD_DIR) or (st.record_dir(proj) if proj else "")
            if rdir:
                st.internal_log(rdir, f"hook error: {type(exc).__name__}: {exc}", cwd=proj or None)
        except Exception:
            pass
    return 0
