"""Claude Code lifecycle hook adapter (~/.claude/settings.json)."""
from __future__ import annotations

import os
from typing import Any

from harnessbell.hooks.base import HookAdapter, text_of, transcript_lines


def last_claude_text(path: str | None) -> str:
    """Extract the most recent assistant message from a Claude JSONL transcript."""
    try:
        for rec in transcript_lines(path):
            if rec.get("type") == "assistant":
                msg = rec.get("message")
                if isinstance(msg, dict):
                    text = text_of(msg.get("content"))
                    if text:
                        return text
    except Exception:
        pass
    return ""


class ClaudeAdapter(HookAdapter):
    source = "claude"
    binaries = ("claude",)

    def config_path(self, home: str) -> str:
        return os.path.join(home, ".claude", "settings.json")

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        name = payload.get("hook_event_name") or payload.get("hookEventName") or ""
        sid = str(payload.get("session_id") or payload.get("sessionId") or "")
        transcript = payload.get("transcript_path") or payload.get("transcriptPath")
        if name == "Notification":
            return name, "blocked", str(payload.get("message") or ""), sid
        if name == "Stop":
            text = (
                payload.get("last_assistant_message")
                or payload.get("lastAssistantMessage")
                or last_claude_text(transcript)
            )
            return name, "stopped", str(text or ""), sid
        if name == "SessionEnd":
            text = last_claude_text(transcript)
            reason = payload.get("reason")
            summary = text or (f"session ended: {reason}" if reason else "")
            return name, "ended", str(summary), sid
        return None
