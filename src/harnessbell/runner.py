"""Process wrapper, stdout/stderr tee, signal forwarding, and terminal verification."""
from __future__ import annotations

import collections
import contextlib
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Sequence

from harnessbell import registry as reg
from harnessbell import state as st
from harnessbell import webhook

TAIL_BYTES = 16384
SOURCE_CHOICES = ("auto",) + reg.SOURCES
_AUTO_SOURCE_MAP = {
    "claude": "claude",
    "codex": "codex",
    "gemini": "gemini",
    "cursor": "cursor",
    "cursor-agent": "cursor",
    "agy": "agy",
}


def detect_source(cmd: list[str], requested: str = "auto") -> str:
    """Resolve harness source name from explicit flag or executable basename."""
    if requested != "auto":
        return requested
    exe = os.path.basename(cmd[0]).lower()
    # Strip common script suffixes like .cmd / .exe / .sh if any
    stem = re.sub(r"\.(exe|cmd|bat|sh)$", "", exe)
    return _AUTO_SOURCE_MAP.get(exe) or _AUTO_SOURCE_MAP.get(stem) or "generic"


def clean_title(value: str | None) -> str | None:
    """Normalize task title to a single clean line up to TITLE_MAX chars."""
    if not value:
        return None
    text = value.encode("utf-8", "replace").decode("utf-8")
    cleaned = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    cleaned = cleaned[: reg.TITLE_MAX].strip()
    return cleaned or None


def run_command(
    cmd: list[str],
    *,
    cwd: str = ".",
    run_id: str | None = None,
    task_id: str | None = None,
    task_title: str | None = None,
    source: str = "auto",
    state_file: str | None = None,
    webhook_url: str | Sequence[str] | None = None,
    webhook_format: str | None = None,
    no_blocked_scan: bool = False,
) -> int:
    """Supervise `cmd` under `cwd` and return its exact exit code (or 128+sig / 127 / 2)."""
    if not cmd:
        sys.stderr.write("harnessbell run: missing command after '--'\n")
        return 2

    if source not in SOURCE_CHOICES:
        sys.stderr.write(f"harnessbell run: invalid --source {source!r}\n")
        return 2

    if webhook_format is not None and webhook_format not in webhook.WEBHOOK_FORMATS:
        sys.stderr.write(f"harnessbell run: invalid --webhook-format {webhook_format!r}\n")
        return 2

    if not os.path.isdir(cwd):
        sys.stderr.write(f"harnessbell run: --cwd is not a directory: {cwd}\n")
        return 2

    real_cwd = st.real(cwd)
    resolved_source = detect_source(cmd, source)

    if run_id is not None and not reg.valid_id(run_id):
        sys.stderr.write("harnessbell run: --run-id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$\n")
        return 2

    resolved_task_id = task_id if task_id is not None else (os.environ.get(st.ENV_TASK_ID) or "").strip() or None
    if resolved_task_id is not None and not reg.valid_id(resolved_task_id):
        sys.stderr.write("harnessbell run: --task-id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$\n")
        return 2

    resolved_title = clean_title(task_title)
    resolved_run_id = run_id or f"{resolved_source}-{int(time.time())}-{os.getpid()}-{secrets.token_hex(3)}"

    warnings: list[str] = []
    base_home = st.state_home(real_cwd, warn=warnings.append)
    rec_dir = st.record_dir(real_cwd, home=base_home)

    if not st.write_allowed(rec_dir, real_cwd):
        for w in warnings:
            sys.stderr.write(f"harnessbell run: warning: {w}\n")
        sys.stderr.write(
            f"harnessbell run: state directory resolves inside --cwd ({rec_dir}); "
            "set HARNESSBELL_HOME outside --cwd\n"
        )
        return 2

    target_state_file = os.path.join(rec_dir, f"{resolved_run_id}.json")
    state_file_warning: str | None = None
    if state_file:
        candidate = st.real(state_file)
        if st.write_allowed(candidate, real_cwd):
            target_state_file = candidate
        else:
            state_file_warning = f"ignoring --state-file inside --cwd ({state_file}); using {target_state_file}"

    log_path = os.path.join(rec_dir, f"{resolved_run_id}.log")
    if (
        not st.write_allowed(target_state_file, real_cwd)
        or not st.write_allowed(f"{target_state_file}.lock", real_cwd)
        or not st.write_allowed(log_path, real_cwd)
    ):
        for w in warnings:
            sys.stderr.write(f"harnessbell run: warning: {w}\n")
        sys.stderr.write(
            f"harnessbell run: refusing to write state or log inside --cwd: {target_state_file}\n"
        )
        return 2

    # Best-effort pull-based orphan recovery before starting new work.
    with contextlib.suppress(Exception):
        registry_recover_deadline = time.monotonic() + 20.0
        reg.recover_project(real_cwd, deadline=registry_recover_deadline, home=base_home)

    os.makedirs(rec_dir, exist_ok=True)
    for w in warnings:
        sys.stderr.write(f"harnessbell run: warning: {w}\n")
        st.internal_log(rec_dir, f"warning: {w}", cwd=real_cwd)
    if state_file_warning:
        sys.stderr.write(f"harnessbell run: warning: {state_file_warning}\n")
        st.internal_log(rec_dir, f"warning: {state_file_warning}", cwd=real_cwd)

    if os.path.exists(target_state_file):
        sys.stderr.write(f"harnessbell run: state file already exists for run_id={resolved_run_id}: {target_state_file}\n")
        return 2

    ctx: dict[str, Any] = {
        "run_id": resolved_run_id,
        "task_id": resolved_task_id,
        "task_title": resolved_title,
        "source": resolved_source,
        "cwd": real_cwd,
        "record_dir": rec_dir,
        "state_home": base_home,
        "state_file": target_state_file,
        "webhook_url": webhook_url,
        "webhook_format": webhook_format,
    }

    lock_status, existing, lock_fd = reg.acquire_task_lock(ctx)
    if lock_status == "duplicate":
        holder = f"run_id={existing.get('run_id')} pid={existing.get('pid')}" if existing else "active lock"
        sys.stderr.write(f"harnessbell run: task_id={resolved_task_id!r} already held by live run ({holder})\n")
        return 2

    started_at = st.now_iso()
    ctx["started_at"] = started_at
    t0 = time.monotonic()
    wrapper_pid = os.getpid()

    base_state: dict[str, Any] = {
        "schema": st.SCHEMA_VERSION,
        "run_id": resolved_run_id,
        "task_id": resolved_task_id,
        "task_title": resolved_title,
        "source": resolved_source,
        "cwd": real_cwd,
        "status": "running",
        "pid": None,
        "wrapper_pid": wrapper_pid,
        "started_at": started_at,
        "updated_at": started_at,
        "finished_at": None,
        "duration_sec": None,
        "exit_code": None,
        "signal": None,
        "hook_status": None,
        "last_hook_event": None,
        "summary": "",
        "output_summary": "",
        "session_id": None,
        "bridge": {},
    }

    try:
        with st.state_lock(target_state_file, cwd=real_cwd):
            st.atomic_write_json(target_state_file, base_state, cwd=real_cwd)

        env = dict(os.environ)
        env[st.ENV_ACTIVE] = "1"
        env[st.ENV_RUN_ID] = resolved_run_id
        env[st.ENV_STATE_FILE] = target_state_file
        env[st.ENV_PROJECT_DIR] = real_cwd
        env[st.ENV_RECORD_DIR] = rec_dir

        log_file = open(log_path, "wb")
        log_lock = threading.Lock()
        tail: collections.deque[bytes] = collections.deque()
        tail_size = [0]

        def _pump(stream: Any, out: Any) -> None:
            try:
                read_fn = getattr(stream, "read1", None) or (lambda n: stream.read(n))
                while True:
                    chunk = read_fn(65536)
                    if not chunk:
                        break
                    with contextlib.suppress(OSError, ValueError):
                        out.write(chunk)
                        out.flush()
                    with log_lock:
                        with contextlib.suppress(OSError, ValueError):
                            log_file.write(chunk)
                        tail.append(chunk)
                        tail_size[0] += len(chunk)
                        while tail_size[0] - len(tail[0]) > TAIL_BYTES and len(tail) > 1:
                            tail_size[0] -= len(tail.popleft())
            finally:
                with contextlib.suppress(OSError):
                    stream.close()

        error_message: str | None = None
        proc: subprocess.Popen[bytes] | None = None
        prev_sigterm = signal.getsignal(signal.SIGTERM)
        prev_sighup = signal.getsignal(signal.SIGHUP)
        prev_sigint = signal.getsignal(signal.SIGINT)

        try:
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=real_cwd,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                error_message = f"{type(exc).__name__}: {exc}"
                msg = f"harnessbell run: failed to start command: {error_message}\n".encode("utf-8")
                sys.stderr.buffer.write(msg)
                sys.stderr.buffer.flush()
                log_file.write(msg)

            if proc is not None:
                try:
                    with st.state_lock(target_state_file, cwd=real_cwd):
                        current = st.read_json(target_state_file)
                        current.update({"pid": proc.pid, "updated_at": st.now_iso()})
                        st.atomic_write_json(target_state_file, current, cwd=real_cwd)
                except Exception as exc:
                    st.internal_log(
                        rec_dir,
                        f"pid state update failed: {type(exc).__name__}: {exc}",
                        cwd=real_cwd,
                    )

                def _forward(signum: int, _frame: Any) -> None:
                    with contextlib.suppress(OSError):
                        proc.send_signal(signum)

                signal.signal(signal.SIGTERM, _forward)
                signal.signal(signal.SIGHUP, _forward)
                signal.signal(signal.SIGINT, lambda *_: None)

                threads = [
                    threading.Thread(target=_pump, args=(proc.stdout, sys.stdout.buffer), daemon=True),
                    threading.Thread(target=_pump, args=(proc.stderr, sys.stderr.buffer), daemon=True),
                ]
                for t in threads:
                    t.start()

                ctx["pid"] = proc.pid
                with contextlib.suppress(Exception):
                    reg.start(ctx)

                rc = proc.wait()
                for t in threads:
                    t.join(timeout=5.0)
            else:
                rc = 127
        finally:
            with contextlib.suppress(Exception):
                signal.signal(signal.SIGTERM, prev_sigterm)
                signal.signal(signal.SIGHUP, prev_sighup)
                signal.signal(signal.SIGINT, prev_sigint)
            with log_lock:
                with contextlib.suppress(OSError, ValueError):
                    log_file.flush()
                    log_file.close()

        signame: str | None = None
        if rc < 0:
            try:
                signame = signal.Signals(-rc).name
            except ValueError:
                signame = f"SIG{-rc}"
            exit_code: int | None = None
            wrapper_rc = 128 + (-rc)
            raw_status = "error"
        else:
            exit_code = rc
            wrapper_rc = rc
            raw_status = "done" if rc == 0 and error_message is None else "error"

        with log_lock:
            output_text = b"".join(tail).decode("utf-8", "replace")

        finished_at = st.now_iso()
        duration_sec = round(time.monotonic() - t0, 3)
        output_summary = st.tail_snip(output_text)

        try:
            with st.state_lock(target_state_file, cwd=real_cwd):
                current = st.read_json(target_state_file) or dict(base_state)
                verified_status, verify_reason = st.verify_terminal_status(
                    raw_status,
                    exit_code,
                    signame=signame,
                    hook_status=current.get("hook_status"),
                    summary=str(current.get("summary") or ""),
                    output_summary=output_summary,
                    no_blocked_scan=no_blocked_scan,
                )
                final_fields: dict[str, Any] = {
                    "status": verified_status,
                    "exit_code": exit_code,
                    "signal": signame,
                    "finished_at": finished_at,
                    "duration_sec": duration_sec,
                    "output_summary": output_summary,
                    "updated_at": finished_at,
                }
                if error_message:
                    final_fields["error"] = error_message
                if verify_reason:
                    final_fields["terminal_verify_reason"] = verify_reason
                    st.internal_log(
                        rec_dir,
                        f"terminal verify: run={resolved_run_id} status={verified_status} reason={verify_reason}",
                        cwd=real_cwd,
                    )
                current.update(final_fields)
                st.atomic_write_json(target_state_file, current, cwd=real_cwd)
                st.write_exit_file(rec_dir, resolved_run_id, reg.exit_record(current), cwd=real_cwd)
                st.publish_event(
                    rec_dir,
                    {
                        "ts": finished_at,
                        "run_id": resolved_run_id,
                        "source": resolved_source,
                        "origin": "harnessbell-run",
                        "event": "exit",
                        "status": verified_status,
                        "exit_code": exit_code,
                        "signal": signame,
                        "duration_sec": duration_sec,
                        "summary": output_summary,
                        "hook_status": current.get("hook_status"),
                        "state_file": target_state_file,
                        "cwd": real_cwd,
                        "task_id": resolved_task_id,
                    },
                    cwd=real_cwd,
                )
        except Exception as exc:
            st.internal_log(rec_dir, f"terminal state update failed: {type(exc).__name__}: {exc}", cwd=real_cwd)
            verified_status = raw_status

        with contextlib.suppress(Exception):
            reg.terminal(ctx, verified_status, exit_code, signame)

        return wrapper_rc
    finally:
        reg.release_task_lock(lock_fd)
