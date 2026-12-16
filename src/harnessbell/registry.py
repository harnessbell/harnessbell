"""Active-runs registry, single-flight task locking, `ps`, and orphan recovery."""
from __future__ import annotations

import contextlib
import datetime
import errno
import fcntl
import json
import os
import re
import time
from typing import Any, Callable

from harnessbell import state as st
from harnessbell import webhook

SOURCES = ("claude", "codex", "gemini", "cursor", "agy", "generic")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
UNKNOWN_PID_GRACE_SEC = 60
NOT_RUN_FILES = frozenset({st.LAST_EVENT})
NOTE_MAX = 200
TITLE_MAX = 200


def valid_pid(pid: Any) -> bool:
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0


def pid_alive(pid: Any) -> bool:
    """Probe process liveness via os.kill(pid, 0)."""
    if not valid_pid(pid):
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return False
    except OSError:
        return True
    return True


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and ID_RE.fullmatch(value) is not None


def _valid_title(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _rec_dir(ctx: dict[str, Any]) -> str:
    return ctx.get("record_dir") or st.record_dir(ctx["cwd"], home=ctx.get("state_home"))


def _claim_phase(ctx: dict[str, Any], phase: str, by: str) -> bool:
    """Atomically claim a lifecycle phase marker so side effects run at most once."""
    state_file = ctx["state_file"]
    cwd = ctx["cwd"]
    with st.state_lock(state_file, cwd=cwd):
        data = st.read_json(state_file)
        if not data:
            st.internal_log(_rec_dir(ctx), f"registry: {phase} skipped, missing state run={ctx['run_id']}", cwd=cwd)
            return False
        markers = data.get("bridge") if isinstance(data.get("bridge"), dict) else {}
        if phase in markers:
            st.internal_log(_rec_dir(ctx), f"registry: {phase} already handled run={ctx['run_id']}", cwd=cwd)
            return False
        markers[phase] = {"at": st.now_iso(), "by": by}
        data["bridge"] = markers
        st.atomic_write_json(state_file, data, cwd=cwd)
    return True


def _record_phase(ctx: dict[str, Any], phase: str, results: dict[str, Any]) -> None:
    state_file = ctx["state_file"]
    cwd = ctx["cwd"]
    with st.state_lock(state_file, cwd=cwd):
        data = st.read_json(state_file)
        markers = data.get("bridge")
        if not isinstance(markers, dict) or not isinstance(markers.get(phase), dict):
            return
        markers[phase].update(results)
        st.atomic_write_json(state_file, data, cwd=cwd)


def _run_phase(
    ctx: dict[str, Any],
    phase: str,
    by: str,
    effects: tuple[tuple[str, Callable[[], Any]], ...] = (),
) -> bool:
    if not _claim_phase(ctx, phase, by):
        return False
    results: dict[str, Any] = {}
    for name, effect in effects:
        try:
            results[name] = effect()
        except Exception as exc:
            results[name] = "failed"
            st.internal_log(_rec_dir(ctx), f"registry: {name} error: {type(exc).__name__}: {exc}", cwd=ctx["cwd"])
    if results:
        _record_phase(ctx, phase, results)
    return True


def _read_active_runs_raw(path: str, rec_dir: str | None = None, cwd: str | None = None) -> list[dict[str, Any]]:
    """Locklessly read active-runs.json (writer replaces atomically)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
            raise ValueError("unexpected active-runs.json shape")
        return [r for r in data["runs"] if isinstance(r, dict)]
    except FileNotFoundError:
        return []
    except Exception as exc:
        if rec_dir:
            st.internal_log(rec_dir, f"WARNING: active-runs.json read failed: {type(exc).__name__}", cwd=cwd)
        return []


def live_task_entry(ctx: dict[str, Any]) -> dict[str, Any] | None:
    """Return live registry entry for another run holding ctx['task_id'], else None."""
    task_id = ctx.get("task_id")
    if not task_id:
        return None
    path = st.active_runs_path(ctx["cwd"], home=ctx.get("state_home"))
    runs = _read_active_runs_raw(path, _rec_dir(ctx), ctx["cwd"])
    return next(
        (
            r
            for r in runs
            if r.get("task_id") == task_id
            and r.get("run_id") != ctx["run_id"]
            and (pid_alive(r.get("pid")) or pid_alive(r.get("wrapper_pid")))
        ),
        None,
    )


def _open_task_lock(ctx: dict[str, Any]) -> tuple[bool, int | None]:
    """Acquire non-blocking exclusive flock on <STATE_HOME>/locks/<task-id>.lock."""
    task_id = ctx.get("task_id")
    cwd = ctx["cwd"]
    try:
        ldir = os.path.realpath(st.locks_dir(cwd, home=ctx.get("state_home")))
        lock_path = os.path.join(ldir, f"{task_id}.lock")
        if st.is_inside(ldir, cwd) or not st.write_allowed(lock_path, cwd):
            st.internal_log(_rec_dir(ctx), "WARNING: task lock path inside --cwd, skipped", cwd=cwd)
            return False, None
        os.makedirs(ldir, exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return True, None
            raise
        return False, fd
    except OSError as exc:
        st.internal_log(_rec_dir(ctx), f"WARNING: task lock unavailable: {type(exc).__name__}", cwd=cwd)
        return False, None


def acquire_task_lock(ctx: dict[str, Any]) -> tuple[str, dict[str, Any] | None, int | None]:
    """Return ('ok'|'duplicate'|'skipped', existing_entry, lock_fd)."""
    if not ctx.get("task_id"):
        return "skipped", None, None
    held, fd = _open_task_lock(ctx)
    existing = live_task_entry(ctx)
    if held or existing:
        release_task_lock(fd)
        return "duplicate", existing, None
    return "ok", None, fd


def release_task_lock(fd: int | None) -> None:
    """Close descriptor to release flock. Never raises."""
    if fd is None:
        return
    with contextlib.suppress(OSError):
        os.close(fd)


def _update_active_runs(ctx: dict[str, Any], entry: dict[str, Any] | None) -> str:
    """Add/replace or remove entry in active-runs.json. Never raises."""
    cwd = ctx["cwd"]
    try:
        path = st.active_runs_path(cwd, home=ctx.get("state_home"))
        if entry is None and not os.path.exists(path):
            return "skipped"
        directory = os.path.realpath(os.path.dirname(os.path.abspath(path)))
        target = os.path.join(directory, os.path.basename(path))
        lock_path = os.path.realpath(target + ".lock")
        if (
            st.is_inside(directory, cwd)
            or st.is_inside(lock_path, cwd)
            or not st.write_allowed(os.path.realpath(target), cwd)
        ):
            st.internal_log(_rec_dir(ctx), "WARNING: active-runs.json inside --cwd, not written", cwd=cwd)
            return "skipped"
        with st.state_lock(target, cwd=cwd):
            try:
                with open(target, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except FileNotFoundError:
                if entry is None:
                    return "skipped"
                data = {"schema": st.SCHEMA_VERSION, "runs": []}
            if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
                raise ValueError("unexpected active-runs.json shape")
            kept = [
                r
                for r in data["runs"]
                if not (isinstance(r, dict) and r.get("run_id") == ctx["run_id"])
            ]
            if entry is None and len(kept) == len(data["runs"]):
                return "skipped"
            new_data = {
                "schema": st.SCHEMA_VERSION,
                "runs": kept if entry is None else kept + [entry],
            }
            st.atomic_write_json(target, new_data, cwd=cwd)
        return "ok"
    except Exception as exc:
        st.internal_log(_rec_dir(ctx), f"WARNING: active-runs.json update failed: {type(exc).__name__}", cwd=cwd)
        return "failed"


def _register_active_run(ctx: dict[str, Any]) -> str:
    if not valid_pid(ctx.get("pid")):
        return "skipped"
    now = st.now_iso()
    source = ctx.get("source")
    return _update_active_runs(
        ctx,
        {
            "run_id": ctx["run_id"],
            "task_id": ctx.get("task_id"),
            "task_title": ctx.get("task_title"),
            "source": source if source in SOURCES else "generic",
            "pid": ctx["pid"],
            "wrapper_pid": os.getpid(),
            "started_at": ctx.get("started_at") or now,
            "updated_at": now,
            "status": "running",
            "cwd": ctx["cwd"],
            "state_file": ctx["state_file"],
        },
    )


def _unregister_active_run(ctx: dict[str, Any]) -> str:
    return _update_active_runs(ctx, None)


def start(ctx: dict[str, Any], by: str = "harnessbell-run") -> bool:
    """Register active run at launch (idempotent)."""
    return _run_phase(ctx, "start", by, (("active_runs", lambda: _register_active_run(ctx)),))


def _reason(ctx: dict[str, Any], exit_code: int | None, signame: str | None) -> str:
    if ctx.get("orphan"):
        return "orphan recovered"
    if signame:
        return f"signal {signame}"
    return f"exit {exit_code}"


def exit_record(state_data: dict[str, Any], orphan: bool = False) -> dict[str, Any]:
    """Build single-line <run_id>.exit JSON receipt from state."""
    return {
        "run_id": state_data.get("run_id"),
        "status": st.notify_status(state_data.get("status"), state_data.get("hook_status"), orphan=orphan),
        "exit_code": state_data.get("exit_code"),
        "signal": state_data.get("signal"),
        "finished_at": state_data.get("finished_at"),
    }


def notify_payload(
    ctx: dict[str, Any],
    status: str | None,
    exit_code: int | None,
    signame: str | None,
) -> dict[str, Any]:
    """Build §5 structured JSON payload for webhook delivery."""
    state_data = st.read_json(ctx["state_file"])
    source = state_data.get("source") or ctx.get("source")
    duration = state_data.get("duration_sec")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        duration = None
    hook_status = state_data.get("hook_status")
    final = st.notify_status(status, hook_status, orphan=bool(ctx.get("orphan")))
    label = ctx.get("task_title") or ctx.get("task_id") or ctx["run_id"]
    finished_at = state_data.get("finished_at") or st.now_iso()
    return {
        "schema": st.SCHEMA_VERSION,
        "run_id": ctx["run_id"],
        "task_id": ctx.get("task_id"),
        "task_title": ctx.get("task_title"),
        "source": source if source in SOURCES else "generic",
        "status": final,
        "exit_code": exit_code,
        "signal": signame,
        "duration_sec": duration,
        "summary": st.snip(f"{label}: {final} ({_reason(ctx, exit_code, signame)})", NOTE_MAX),
        "cwd": ctx["cwd"],
        "exit_file": st.exit_path(_rec_dir(ctx), ctx["run_id"]),
        "finished_at": finished_at,
    }


def _send_webhook(
    ctx: dict[str, Any],
    status: str | None,
    exit_code: int | None,
    signame: str | None,
) -> str:
    targets = webhook.resolve_webhook_urls(urls=ctx.get("webhook_url"), include_env=True)
    if not targets:
        return "skipped"
    payload = notify_payload(ctx, status, exit_code, signame)
    return webhook.send_webhook(
        _rec_dir(ctx),
        payload,
        urls=targets,
        fmt=ctx.get("webhook_format"),
        cwd=ctx["cwd"],
        include_env=False,
    )


def terminal(
    ctx: dict[str, Any],
    status: str | None,
    exit_code: int | None,
    signame: str | None,
    by: str = "harnessbell-run",
) -> bool:
    """Unregister active run and fire completion webhook once (idempotent)."""
    effects = (
        ("active_runs", lambda: _unregister_active_run(ctx)),
        ("webhook", lambda: _send_webhook(ctx, status, exit_code, signame)),
    )
    return _run_phase(ctx, "terminal", by, effects)


# ---- `ps` ------------------------------------------------------------------
def _uptime_sec(started_at: Any) -> float | None:
    if not isinstance(started_at, str) or not started_at:
        return None
    try:
        started = datetime.datetime.fromisoformat(started_at)
        now = datetime.datetime.now(started.tzinfo)
        return max(0.0, round((now - started).total_seconds(), 1))
    except ValueError:
        return None


def _format_uptime(sec: float | None) -> str:
    if sec is None:
        return "-"
    total = int(sec)
    if total < 60:
        return f"{total}s"
    mins, s = divmod(total, 60)
    if mins < 60:
        return f"{mins}m{s:02d}s"
    hrs, m = divmod(mins, 60)
    return f"{hrs}h{m:02d}m"


def list_runs(
    cwd: str | None = None,
    show_all: bool = False,
    home: str | None = None,
) -> list[dict[str, Any]]:
    """Read active-runs.json locklessly and probe PID liveness."""
    path = st.active_runs_path(cwd, home=home)
    raw_runs = _read_active_runs_raw(path)
    filter_cwd = st.real(cwd) if cwd else None
    results: list[dict[str, Any]] = []
    for entry in raw_runs:
        entry_cwd = entry.get("cwd")
        if filter_cwd and (not isinstance(entry_cwd, str) or st.real(entry_cwd) != filter_cwd):
            continue
        alive = pid_alive(entry.get("pid")) or pid_alive(entry.get("wrapper_pid"))
        if not show_all and not alive:
            continue
        item = dict(entry)
        item["alive"] = alive
        item["uptime_sec"] = _uptime_sec(entry.get("started_at"))
        results.append(item)
    return results


def render_ps_table(runs: list[dict[str, Any]], show_all: bool = False) -> str:
    """Format runs as an aligned table for `harnessbell ps`."""
    if not runs:
        return "No active runs.\n"
    headers = ("RUN_ID", "TASK_ID", "SOURCE", "PID", "UPTIME", "STATUS", "CWD")
    rows: list[tuple[str, ...]] = []
    has_dead = False
    for r in runs:
        alive = bool(r.get("alive"))
        if not alive:
            has_dead = True
        status = str(r.get("status") or "running")
        if not alive:
            status = f"{status}(stale)"
        rows.append((
            str(r.get("run_id") or "-"),
            str(r.get("task_id") or "-"),
            str(r.get("source") or "-"),
            str(r.get("pid") if r.get("pid") is not None else "-"),
            _format_uptime(r.get("uptime_sec")),
            status,
            str(r.get("cwd") or "-"),
        ))
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))]
    for row in rows:
        lines.append("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))
    if show_all and has_dead:
        lines.append("")
        lines.append("Stale entries detected; run `harnessbell recover` to clean up.")
    return "\n".join(lines) + "\n"


# ---- Orphan recovery -------------------------------------------------------
def _wrapper_gone(state_data: dict[str, Any]) -> bool:
    return (
        valid_id(state_data.get("run_id"))
        and valid_pid(state_data.get("wrapper_pid"))
        and not pid_alive(state_data.get("wrapper_pid"))
    )


def _is_orphan(state_data: dict[str, Any]) -> bool:
    return (
        state_data.get("status") in ("running", "blocked")
        and not state_data.get("finished_at")
        and _wrapper_gone(state_data)
    )


def _is_unterminated(state_data: dict[str, Any]) -> bool:
    markers = state_data.get("bridge")
    return (
        bool(state_data.get("finished_at"))
        and isinstance(markers, dict)
        and "terminal" not in markers
        and _wrapper_gone(state_data)
    )


def _is_recent(started_at: Any) -> bool:
    try:
        started = datetime.datetime.fromisoformat(started_at)
        age = datetime.datetime.now(started.tzinfo) - started
    except (TypeError, ValueError):
        return False
    return age.total_seconds() < UNKNOWN_PID_GRACE_SEC


def _ctx_from_state(
    project_dir: str,
    rec_dir: str,
    state_file: str,
    state_data: dict[str, Any],
    home: str | None = None,
) -> dict[str, Any]:
    task_id = state_data.get("task_id")
    title = state_data.get("task_title")
    return {
        "run_id": state_data["run_id"],
        "source": state_data.get("source") or "generic",
        "cwd": project_dir,
        "record_dir": rec_dir,
        "state_home": home,
        "task_id": task_id if valid_id(task_id) else None,
        "task_title": title if _valid_title(title) else None,
        "state_file": state_file,
    }


def _finish_terminal(
    project_dir: str,
    rec_dir: str,
    state_file: str,
    state_data: dict[str, Any],
    dry_run: bool,
    home: str | None = None,
) -> str | None:
    if dry_run:
        return state_data["run_id"]
    ctx = _ctx_from_state(project_dir, rec_dir, state_file, state_data, home=home)
    ctx["orphan"] = state_data.get("recovered") is True
    if not os.path.exists(st.exit_path(rec_dir, ctx["run_id"])):
        st.write_exit_file(rec_dir, ctx["run_id"], exit_record(state_data, ctx["orphan"]), cwd=project_dir)
    ran = terminal(
        ctx,
        state_data.get("status"),
        state_data.get("exit_code"),
        state_data.get("signal"),
        by="harnessbell-recover",
    )
    return ctx["run_id"] if ran else None


def _recover_one(
    project_dir: str,
    rec_dir: str,
    state_file: str,
    dry_run: bool,
    home: str | None = None,
) -> str | None:
    state_data = st.read_json(state_file)
    if _is_unterminated(state_data):
        return _finish_terminal(project_dir, rec_dir, state_file, state_data, dry_run, home=home)
    if not _is_orphan(state_data):
        return None
    if state_data.get("pid") is None and _is_recent(state_data.get("started_at")):
        if not dry_run:
            st.internal_log(rec_dir, f"recover: pid unknown, waiting run={state_data['run_id']}", cwd=project_dir)
        return None
    if dry_run:
        return None if pid_alive(state_data.get("pid")) else state_data["run_id"]
    with st.state_lock(state_file, cwd=project_dir):
        state_data = st.read_json(state_file)
        if not _is_orphan(state_data):
            return None
        run_id = state_data["run_id"]
        if pid_alive(state_data.get("pid")):
            st.internal_log(rec_dir, f"recover: child pid={state_data.get('pid')} still alive run={run_id}", cwd=project_dir)
            return None
        now = st.now_iso()
        ctx = _ctx_from_state(project_dir, rec_dir, state_file, state_data, home=home)
        ctx["orphan"] = True
        state_data.update({
            "status": "error",
            "error": "wrapper vanished; recovered by harnessbell recover",
            "recovered": True,
            "finished_at": now,
            "updated_at": now,
        })
        st.atomic_write_json(state_file, state_data, cwd=project_dir)
        st.write_exit_file(rec_dir, run_id, exit_record(state_data, orphan=True), cwd=project_dir)
        st.publish_event(
            rec_dir,
            {
                "ts": now,
                "run_id": run_id,
                "source": state_data.get("source"),
                "origin": "harnessbell-recover",
                "event": "exit",
                "status": "error",
                "exit_code": None,
                "signal": None,
                "duration_sec": None,
                "summary": "",
                "hook_status": state_data.get("hook_status"),
                "state_file": state_file,
                "cwd": project_dir,
                "task_id": ctx["task_id"],
            },
            cwd=project_dir,
        )
    terminal(ctx, "error", None, None, by="harnessbell-recover")
    return run_id


def recover_project(
    project_dir: str,
    dry_run: bool = False,
    deadline: float | None = None,
    home: str | None = None,
) -> list[dict[str, Any]]:
    """Recover orphaned runs for a single project directory."""
    project_dir = st.real(project_dir)
    base_home = home or st.state_home(project_dir)
    rec_dir = st.record_dir(project_dir, home=base_home)
    try:
        names = sorted(os.listdir(rec_dir))
    except OSError:
        return []
    recovered: list[dict[str, Any]] = []
    for name in names:
        if name.startswith(".") or not name.endswith(".json") or name in NOT_RUN_FILES:
            continue
        if deadline is not None and time.monotonic() > deadline:
            st.internal_log(rec_dir, "recover: deadline reached", cwd=project_dir)
            break
        try:
            run_id = _recover_one(project_dir, rec_dir, os.path.join(rec_dir, name), dry_run, home=base_home)
        except Exception as exc:
            st.internal_log(rec_dir, f"recover: {name} error: {type(exc).__name__}: {exc}", cwd=project_dir)
            continue
        if run_id:
            recovered.append({
                "run_id": run_id,
                "cwd": project_dir,
                "recovered": not dry_run,
                "dry_run": dry_run,
            })
    return recovered


def recover_all(
    dry_run: bool = False,
    deadline: float | None = None,
    home: str | None = None,
) -> list[dict[str, Any]]:
    """Sweep every project directory under <STATE_HOME>/runs/."""
    base_home = home or st.state_home()
    runs_root = os.path.join(base_home, st.RUNS_DIR)
    try:
        proj_dirs = sorted(os.listdir(runs_root))
    except OSError:
        return []
    recovered: list[dict[str, Any]] = []
    for key in proj_dirs:
        rec_dir = os.path.join(runs_root, key)
        if not os.path.isdir(rec_dir):
            continue
        try:
            names = sorted(os.listdir(rec_dir))
        except OSError:
            continue
        for name in names:
            if name.startswith(".") or not name.endswith(".json") or name in NOT_RUN_FILES:
                continue
            if deadline is not None and time.monotonic() > deadline:
                st.internal_log(rec_dir, "recover: deadline reached")
                return recovered
            state_path = os.path.join(rec_dir, name)
            state_data = st.read_json(state_path)
            proj_cwd = state_data.get("cwd")
            if not isinstance(proj_cwd, str) or not proj_cwd:
                continue
            proj_cwd = st.real(proj_cwd)
            try:
                run_id = _recover_one(proj_cwd, rec_dir, state_path, dry_run, home=base_home)
            except Exception as exc:
                st.internal_log(rec_dir, f"recover: {name} error: {type(exc).__name__}: {exc}", cwd=proj_cwd)
                continue
            if run_id:
                recovered.append({
                    "run_id": run_id,
                    "cwd": proj_cwd,
                    "recovered": not dry_run,
                    "dry_run": dry_run,
                })
    return recovered
