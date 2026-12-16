"""Gemini CLI lifecycle hook adapter (~/.gemini/settings.json)."""
from __future__ import annotations

import os
from typing import Any

from harnessbell.hooks.base import HookAdapter, text_of, transcript_lines


def _last_gemini_text(path: str | None) -> str:
    try:
        for rec in transcript_lines(path):
            role = str(rec.get("role") or rec.get("type") or "").lower()
            if role in ("model", "assistant", "gemini"):
                text = text_of(rec.get("content") or rec.get("parts") or rec.get("text"))
                if text:
                    return text
    except Exception:
        pass
    return ""


class GeminiAdapter(HookAdapter):
    source = "gemini"
    binaries = ("gemini",)
    outputs_empty_json = True

    def config_path(self, home: str) -> str:
        return os.path.join(home, ".gemini", "settings.json")

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        name = str(
            payload.get("hook_event_name")
            or payload.get("hookEventName")
            or payload.get("event")
            or ""
        )
        sid = str(payload.get("session_id") or payload.get("sessionId") or "")
        transcript = payload.get("transcript_path") or payload.get("transcriptPath")
        text = (
            payload.get("prompt_response")
            or payload.get("promptResponse")
            or payload.get("last_assistant_message")
            or payload.get("lastAssistantMessage")
            or payload.get("response")
            or payload.get("message")
            or payload.get("text")
            or _last_gemini_text(transcript)
        )
        if name == "AfterAgent":
            return name, "stopped", str(text or ""), sid
        if name == "SessionEnd":
            reason = payload.get("reason")
            summary = text or (f"session ended: {reason}" if reason else "")
            return name, "ended", str(summary), sid
        return None
