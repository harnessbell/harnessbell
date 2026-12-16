"""Core state home, path safety, atomic JSON, locking, and event helpers.

All state files, logs, locks, and registry data live strictly inside
<STATE_HOME> and never inside --cwd. Standard library only.
"""
from __future__ import annotations

import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from typing import Any, Callable

SCHEMA_VERSION = 1
SUMMARY_MAX = 1000
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")

ENV_HOME = "HARNESSBELL_HOME"
ENV_TASK_ID = "HARNESSBELL_TASK_ID"
ENV_WEBHOOK_URL = "HARNESSBELL_WEBHOOK_URL"
ENV_WEBHOOK_URLS = "HARNESSBELL_WEBHOOK_URLS"
ENV_WEBHOOK_FORMAT = "HARNESSBELL_WEBHOOK_FORMAT"
ENV_WEBHOOK_TIMEOUT = "HARNESSBELL_WEBHOOK_TIMEOUT"
ENV_HOOK_CMD = "HARNESSBELL_HOOK_CMD"
ENV_BLOCKED_PATTERNS = "HARNESSBELL_BLOCKED_PATTERNS"
ENV_ACTIVE = "HARNESSBELL_ACTIVE"
ENV_RUN_ID = "HARNESSBELL_RUN_ID"
ENV_STATE_FILE = "HARNESSBELL_STATE_FILE"
ENV_PROJECT_DIR = "HARNESSBELL_PROJECT_DIR"
ENV_RECORD_DIR = "HARNESSBELL_RECORD_DIR"

ENV_EVENT_FILE = "HARNESSBELL_EVENT_FILE"
ENV_EVENT_STATUS = "HARNESSBELL_EVENT_STATUS"
ENV_EVENT_NAME = "HARNESSBELL_EVENT_NAME"

INTERNAL_LOG = "internal.log"
LAST_EVENT = "last_event.json"
EVENTS = "events.jsonl"
ACTIVE_RUNS_FILE = "active-runs.json"
LOCKS_DIR = "locks"
RUNS_DIR = "runs"

DEFAULT_BLOCKED_PHRASES = (
    "waiting for approval",
    "awaiting approval",
    "approval required",
    "needs approval",
    "action required",
)


def now_iso() -> str:
    """Return current local timestamp in ISO-8601 format with millisecond precision."""
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def snip(text: Any, limit: int = SUMMARY_MAX) -> str:
    """Strip ANSI escapes and truncate from the start."""
    if not text:
        return ""
    cleaned = _ANSI_RE.sub("", str(text)).replace("\r", "").strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def tail_snip(text: Any, limit: int = SUMMARY_MAX) -> str:
    """Strip ANSI escapes and keep the trailing output up to limit."""
    if not text:
        return ""
    cleaned = _ANSI_RE.sub("", str(text)).replace("\r", "").strip()
    return cleaned if len(cleaned) <= limit else "…" + cleaned[-(limit - 1) :]


def real(path: str) -> str:
    """Return canonicalized realpath for an absolute or relative path."""
    return os.path.realpath(os.path.abspath(path))


def is_inside(path: str, root: str) -> bool:
    """Return True if real(path) equals or is nested under real(root)."""
    r_path = real(path)
    r_root = real(root)
    if r_root == os.sep:
        return True
    return r_path == r_root or r_path.startswith(r_root.rstrip(os.sep) + os.sep)


def write_allowed(path: str, cwd: str | None) -> bool:
    """Enforce zero project pollution: True only when path resolves outside cwd."""
    if not path or not cwd:
        return False
    return not is_inside(path, cwd)


def _default_state_home() -> str:
    return real(os.path.join(os.path.expanduser("~"), ".local", "state", "harnessbell"))


def state_home(
    cwd: str | None = None,
    warn: Callable[[str], None] | None = None,
) -> str:
    """Resolve <STATE_HOME> according to the 3-tier contract:
    1. $HARNESSBELL_HOME (if set, absolute, and outside cwd)
    2. $XDG_STATE_HOME/harnessbell (if XDG_STATE_HOME is set, absolute, and outside cwd)
    3. ~/.local/state/harnessbell
    """
    def _warn(msg: str) -> None:
        if warn is not None:
            with contextlib.suppress(Exception):
                warn(msg)

    env_home = (os.environ.get(ENV_HOME) or "").strip()
    if env_home:
        if not os.path.isabs(env_home):
            _warn(f"Ignoring relative {ENV_HOME}={env_home!r}; falling back")
        elif cwd is not None and not write_allowed(env_home, cwd):
            _warn(f"Ignoring {ENV_HOME}={env_home!r} inside --cwd; falling back")
        else:
            return real(env_home)

    xdg = (os.environ.get("XDG_STATE_HOME") or "").strip()
    if xdg:
        if not os.path.isabs(xdg):
            _warn(f"Ignoring relative XDG_STATE_HOME={xdg!r}; falling back")
        else:
            candidate = os.path.join(xdg, "harnessbell")
            if cwd is not None and not write_allowed(candidate, cwd):
                _warn(f"Ignoring XDG_STATE_HOME={xdg!r} inside --cwd; falling back")
            else:
                return real(candidate)

    return _default_state_home()


def project_key(cwd: str) -> str:
    """Return <sanitized-basename[:40]>-<sha256(realpath(cwd))[:12]>."""
    path = real(cwd)
    base = os.path.basename(path) or "root"
    name = re.sub(r"[^A-Za-z0-9._-]", "_", base)[:40].lstrip(".") or "p"
    digest = hashlib.sha256(path.encode("utf-8", "surrogateescape")).hexdigest()[:12]
    return f"{name}-{digest}"


def record_dir(cwd: str, home: str | None = None) -> str:
    """Return <STATE_HOME>/runs/<project-key> for cwd."""
    base = home or state_home(cwd)
    return os.path.join(base, RUNS_DIR, project_key(cwd))


def active_runs_path(cwd: str | None = None, home: str | None = None) -> str:
    """Return <STATE_HOME>/active-runs.json."""
    base = home or state_home(cwd)
    return os.path.join(base, ACTIVE_RUNS_FILE)


def locks_dir(cwd: str | None = None, home: str | None = None) -> str:
    """Return <STATE_HOME>/locks."""
    base = home or state_home(cwd)
    return os.path.join(base, LOCKS_DIR)


def _check_write_target(path: str, cwd: str | None) -> None:
    if cwd is not None and not write_allowed(path, cwd):
        raise PermissionError(f"Refusing to write inside project directory: {path}")


def atomic_write_json(
    path: str,
    data: Any,
    compact: bool = False,
    cwd: str | None = None,
) -> None:
    """Atomically write JSON via same-directory temp file, fsync, and os.replace."""
    _check_write_target(path, cwd)
    directory = os.path.realpath(os.path.dirname(os.path.abspath(path)) or ".")
    if cwd is not None and is_inside(directory, cwd):
        raise PermissionError(f"Refusing to write inside project directory: {directory}")
    target = os.path.join(directory, os.path.basename(path))
    _check_write_target(target, cwd)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".harnessbell-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if compact:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            else:
                json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def read_json(path: str) -> dict[str, Any]:
    """Read a JSON object from path; return {} on error or non-dict JSON."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def append_jsonl(path: str, record: dict[str, Any], cwd: str | None = None) -> None:
    """Append a single compact JSON line to path."""
    _check_write_target(path, cwd)
    directory = os.path.realpath(os.path.dirname(os.path.abspath(path)) or ".")
    if cwd is not None and is_inside(directory, cwd):
        raise PermissionError(f"Refusing to write inside project directory: {directory}")
    target = os.path.join(directory, os.path.basename(path))
    _check_write_target(target, cwd)
    os.makedirs(directory, exist_ok=True)
    line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


@contextlib.contextmanager
def state_lock(state_file: str, cwd: str | None = None):
    """Exclusive fcntl.flock lock on <state_file>.lock."""
    lock_file = f"{state_file}.lock"
    _check_write_target(lock_file, cwd)
    directory = os.path.realpath(os.path.dirname(os.path.abspath(lock_file)) or ".")
    if cwd is not None and is_inside(directory, cwd):
        raise PermissionError(f"Refusing to create lock inside project directory: {directory}")
    target_lock = os.path.join(directory, os.path.basename(lock_file))
    _check_write_target(target_lock, cwd)
    os.makedirs(directory, exist_ok=True)
    fd = os.open(target_lock, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def internal_log(rec_dir: str, message: str, cwd: str | None = None) -> None:
    """Append a diagnostic line to <rec_dir>/internal.log. Never raises."""
    try:
        log_path = os.path.join(rec_dir, INTERNAL_LOG)
        if cwd is not None and not write_allowed(log_path, cwd):
            return
        os.makedirs(rec_dir, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"{now_iso()} {message}\n")
    except Exception:
        pass


def exit_path(rec_dir: str, run_id: str) -> str:
    """Return <rec_dir>/<run_id>.exit."""
    return os.path.join(rec_dir, f"{run_id}.exit")


def write_exit_file(
    rec_dir: str,
    run_id: str,
    record: dict[str, Any],
    cwd: str | None = None,
) -> bool:
    """Write atomic single-line JSON <run_id>.exit receipt. Never raises."""
    try:
        atomic_write_json(exit_path(rec_dir, run_id), record, compact=True, cwd=cwd)
        return True
    except Exception as exc:
        internal_log(rec_dir, f"exit file write failed run={run_id}: {type(exc).__name__}: {exc}", cwd=cwd)
        return False


def fire_hook_cmd(rec_dir: str, event: dict[str, Any], cwd: str | None = None) -> None:
    """Spawn HARNESSBELL_HOOK_CMD detached on an event. Never raises."""
    cmd = (os.environ.get(ENV_HOOK_CMD) or "").strip()
    if not cmd:
        return
    try:
        env = dict(os.environ)
        env[ENV_EVENT_FILE] = os.path.join(rec_dir, LAST_EVENT)
        env[ENV_EVENT_STATUS] = str(event.get("status") or "")
        env[ENV_EVENT_NAME] = str(event.get("event") or "")
        log_path = os.path.join(rec_dir, INTERNAL_LOG)
        if cwd is not None and not write_allowed(log_path, cwd):
            return
        os.makedirs(rec_dir, exist_ok=True)
        spawn_cwd = cwd if cwd and os.path.isdir(cwd) else rec_dir
        with open(log_path, "a", encoding="utf-8") as log:
            subprocess.Popen(
                ["/bin/sh", "-c", cmd],
                cwd=spawn_cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                close_fds=True,
            )
    except Exception as exc:
        internal_log(rec_dir, f"{ENV_HOOK_CMD} spawn failed: {type(exc).__name__}: {exc}", cwd=cwd)


def publish_event(rec_dir: str, event: dict[str, Any], cwd: str | None = None) -> None:
    """Update last_event.json, append to events.jsonl, and trigger HARNESSBELL_HOOK_CMD.

    Never raises so side-effect failures cannot alter wrapped child exit codes.
    """
    try:
        atomic_write_json(os.path.join(rec_dir, LAST_EVENT), event, cwd=cwd)
        append_jsonl(os.path.join(rec_dir, EVENTS), event, cwd=cwd)
    except Exception as exc:
        internal_log(rec_dir, f"publish_event failed: {type(exc).__name__}: {exc}", cwd=cwd)
        return
    fire_hook_cmd(rec_dir, event, cwd=cwd)


def blocked_phrases_from_env() -> tuple[str, ...] | None:
    """Return tuple of blocked phrases, or None if heuristic scanning is disabled."""
    raw = os.environ.get(ENV_BLOCKED_PATTERNS)
    if raw is None:
        return DEFAULT_BLOCKED_PHRASES
    stripped = raw.strip()
    if stripped.lower() == "off":
        return None
    if not stripped:
        return DEFAULT_BLOCKED_PHRASES
    extras = tuple(p.strip().lower() for p in stripped.split(",") if p.strip())
    return DEFAULT_BLOCKED_PHRASES + extras


def verify_terminal_status(
    status: str,
    exit_code: int | None,
    signame: str | None = None,
    hook_status: str | None = None,
    summary: str = "",
    output_summary: str = "",
    orphan: bool = False,
    no_blocked_scan: bool = False,
) -> tuple[str, str | None]:
    """Return (verified_status, reason) per §4.1 terminal verification rules."""
    if orphan:
        return "error", "orphan"
    if signame or exit_code != 0 or status not in ("done", "blocked"):
        if hook_status == "blocked":
            return "blocked", "hook_status=blocked"
        return "error", None
    if hook_status == "blocked":
        return "blocked", "hook_status=blocked_on_exit_0"
    if not no_blocked_scan:
        phrases = blocked_phrases_from_env()
        if phrases is not None:
            text = f"{summary or ''}\n{output_summary or ''}".lower()
            for phrase in phrases:
                if phrase in text:
                    return "blocked", f"summary_blocked:{phrase}"
    return "done", None


def notify_status(
    status: str | None,
    hook_status: str | None = None,
    orphan: bool = False,
) -> str:
    """Normalize terminal status for webhook and .exit receipt: done | blocked | error."""
    if orphan:
        return "error"
    if status == "blocked" or hook_status == "blocked":
        return "blocked"
    if status == "done":
        return "done"
    return "error"
