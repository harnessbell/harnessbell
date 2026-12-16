"""OpenAI Codex CLI lifecycle hook adapter (~/.codex/config.toml)."""
from __future__ import annotations

import os
from typing import Any

from harnessbell.hooks.base import HookAdapter, last_argv_json


class CodexAdapter(HookAdapter):
    source = "codex"
    binaries = ("codex",)

    def config_path(self, home: str) -> str:
        return os.path.join(home, ".codex", "config.toml")

    def read_payload(self, argv: list[str]) -> dict[str, Any]:
        return last_argv_json(argv)

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        name = payload.get("type") or ""
        if name != "agent-turn-complete":
            return None
        sid = str(payload.get("thread-id") or payload.get("thread_id") or payload.get("threadId") or "")
        msg = payload.get("last-assistant-message") or payload.get("last_assistant_message") or ""
        return name, "stopped", str(msg), sid
