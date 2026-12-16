"""Cursor Agent CLI lifecycle hook adapter (~/.cursor/hooks.json)."""
from __future__ import annotations

import os
from typing import Any

from harnessbell.hooks.base import HookAdapter, text_of, transcript_lines


def _last_cursor_text(path: str | None) -> str:
    try:
        for rec in transcript_lines(path):
            role = str(rec.get("role") or rec.get("type") or "").lower()
            if role in ("assistant", "model"):
                text = text_of(rec.get("content") or rec.get("text"))
                if text:
                    return text
    except Exception:
        pass
    return ""


class CursorAdapter(HookAdapter):
    source = "cursor"
    binaries = ("cursor-agent", "cursor")

    def config_path(self, home: str) -> str:
        return os.path.join(home, ".cursor", "hooks.json")

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        raw_name = str(
            payload.get("hook_event_name")
            or payload.get("hookEventName")
            or payload.get("event")
            or payload.get("type")
            or ""
        )
        if raw_name.lower() != "stop":
            return None
        sid = str(
            payload.get("conversation_id")
            or payload.get("conversationId")
            or payload.get("session_id")
            or payload.get("sessionId")
            or ""
        )
        transcript = payload.get("transcript_path") or payload.get("transcriptPath")
        text = (
            payload.get("last_assistant_message")
            or payload.get("lastAssistantMessage")
            or payload.get("summary")
            or payload.get("message")
            or payload.get("text")
            or _last_cursor_text(transcript)
            or payload.get("status")
        )
        return "stop", "stopped", str(text or ""), sid
