"""Shared utilities and base adapter interface for CLI lifecycle hooks."""
from __future__ import annotations

import json
import os
import shutil
import sys
from typing import Any

DEDUPE_WINDOW_SEC = 5.0
TRANSCRIPT_TAIL_BYTES = 262144


def read_stdin_json() -> dict[str, Any]:
    """Read a JSON object from stdin, returning {} on EOF, TTY, or parse error."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        raw = sys.stdin.read()
        if not raw or not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def last_argv_json(args: list[str]) -> dict[str, Any]:
    """Return the last CLI argument that parses as a JSON object."""
    for arg in reversed(args):
        try:
            data = json.loads(arg)
        except Exception:
            continue
        if isinstance(data, dict):
            return data
    return {}


def transcript_lines(path: str | None) -> list[dict[str, Any]]:
    """Read JSONL records from the trailing 256KB of a transcript file (newest first)."""
    if not path or not os.path.isfile(path):
        return []
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > TRANSCRIPT_TAIL_BYTES:
                f.seek(size - TRANSCRIPT_TAIL_BYTES)
            chunk = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in reversed(chunk.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            rec = json.loads(stripped)
        except Exception:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def text_of(content: Any) -> str:
    """Extract readable plain text from string/list/dict message content."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type", "text") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p).strip()
    if isinstance(content, dict):
        return text_of(content.get("text") or content.get("content"))
    return ""


class HookAdapter:
    """Base interface for CLI-specific hook event adapters."""

    source: str = ""
    binaries: tuple[str, ...] = ()
    outputs_empty_json: bool = False

    def config_path(self, home: str) -> str:
        raise NotImplementedError

    def detect(self, home: str) -> bool:
        """Return True if the harness config exists or any binary is on PATH."""
        if os.path.exists(self.config_path(home)):
            return True
        return any(shutil.which(b) is not None for b in self.binaries)

    def read_payload(self, argv: list[str]) -> dict[str, Any]:
        return read_stdin_json()

    def parse(self, payload: dict[str, Any]) -> tuple[str, str, str, str] | None:
        """Return (event_name, hook_status, summary, session_id) or None to ignore."""
        raise NotImplementedError
