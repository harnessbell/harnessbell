"""Antigravity (agy) lifecycle hook adapter (~/.gemini/config/hooks.json)."""
from __future__ import annotations

import os
from typing import Any

from harnessbell.hooks.base import HookAdapter, text_of, transcript_lines


def agy_is_subagent(payload: dict[str, Any]) -> bool:
    """Return True if the hook payload originates from a subagent rather than root run."""
    if payload.get("isSubagent") or payload.get("is_subagent") or payload.get("subagent"):
        return True
    for key in (
        "parentConversationId",
        "parent_conversation_id",
        "parentTrajectoryId",
        "parentCascadeId",
    ):
        if payload.get(key):
            return True
    agent_type = str(payload.get("agentType") or payload.get("agent_type") or "").lower()
    return agent_type == "subagent"


def last_agy_text(path: str | None) -> str:
    """Extract the most recent MODEL PLANNER_RESPONSE from an Antigravity transcript."""
    try:
        for rec in transcript_lines(path):
            if rec.get("source") == "MODEL" and rec.get("type") == "PLANNER_RESPONSE":
                text = text_of(rec.get("content"))
                if text:
                    return text
    except Exception:
        pass
    return ""


class AntigravityAdapter(HookAdapter):
    source = "agy"
    binaries = ("agy",)
    outputs_empty_json = True

    def config_path(self, home: str) -> str:
        return os.path.join(home, ".gemini", "config", "hooks.json")

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        if not payload:
            return None
        raw_name = payload.get("hookEventName") or payload.get("hook_event_name")
        if raw_name is None:
            # Require at least one substantive event field when hookEventName is omitted
            # so malformed/empty stdin ({}) never emits a spurious Stop event.
            has_event_fields = any(
                payload.get(k) is not None
                for k in (
                    "terminationReason",
                    "transcriptPath",
                    "transcript_path",
                    "conversationId",
                    "conversation_id",
                    "error",
                )
            )
            if not has_event_fields:
                return None
            name = "Stop"
        else:
            name = str(raw_name)
        if name != "Stop" or agy_is_subagent(payload):
            return None
        reason = str(payload.get("terminationReason") or "")
        transcript = payload.get("transcriptPath") or payload.get("transcript_path")
        text = last_agy_text(transcript)
        if not text and payload.get("error"):
            text = f"error: {payload.get('error')}"
        summary = f"[{reason}] {text}".strip() if reason else text
        sid = str(payload.get("conversationId") or payload.get("conversation_id") or "")
        return name, "stopped", summary, sid
