"""Stdlib webhook notifier for harnessbell (parallel multi-target fanout, 5s hard cap, loopback proxy bypass)."""
from __future__ import annotations

from email.header import Header
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping, Sequence

from harnessbell import __version__
from harnessbell import state as st

WEBHOOK_FORMATS = ("auto", "json", "slack", "discord", "ntfy")
WEBHOOK_TIMEOUT_MAX = 5.0
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_URL_SPLIT_RE = re.compile(r"[,\r\n]+")

_STATUS_EMOJI = {
    "done": "✅",
    "blocked": "⏸️",
    "error": "❌",
}

_NTFY_TAGS = {
    "done": "white_check_mark",
    "blocked": "warning",
    "error": "x",
}


def resolve_timeout(override: float | None = None) -> float:
    """Return webhook timeout clamped to (0, 5.0], defaulting to 5.0."""
    if override is not None:
        return override if 0 < override <= WEBHOOK_TIMEOUT_MAX else WEBHOOK_TIMEOUT_MAX
    raw = os.environ.get(st.ENV_WEBHOOK_TIMEOUT)
    if not raw:
        return WEBHOOK_TIMEOUT_MAX
    try:
        val = float(raw)
    except ValueError:
        return WEBHOOK_TIMEOUT_MAX
    return val if 0 < val <= WEBHOOK_TIMEOUT_MAX else WEBHOOK_TIMEOUT_MAX


def detect_format(url: str, fmt: str = "auto") -> str:
    """Resolve webhook format ('json', 'slack', 'discord', or 'ntfy')."""
    fmt_norm = (fmt or "auto").strip().lower()
    if fmt_norm in ("json", "slack", "discord", "ntfy"):
        return fmt_norm
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host in ("hooks.slack.com", "hooks.slack-gov.com"):
        return "slack"
    if host in ("discord.com", "discordapp.com") and "/api/webhooks/" in path:
        return "discord"
    if host == "ntfy.sh" or host.endswith(".ntfy.sh"):
        return "ntfy"
    return "json"


def _summary_line(payload: dict[str, Any]) -> str:
    status = str(payload.get("status") or "error")
    emoji = _STATUS_EMOJI.get(status, "ℹ️")
    label = payload.get("task_title") or payload.get("task_id") or payload.get("run_id") or "run"
    source = payload.get("source") or "generic"
    dur = payload.get("duration_sec")
    dur_str = f"{dur:g}" if isinstance(dur, (int, float)) and not isinstance(dur, bool) else "?"
    reason = payload.get("summary") or ""
    if not reason:
        if payload.get("signal"):
            reason = f"signal {payload['signal']}"
        elif payload.get("exit_code") is not None:
            reason = f"exit {payload['exit_code']}"
        else:
            reason = status
    return f"[harnessbell] {emoji} {label} ({source}, {dur_str}s): {reason}"


def format_request(url: str, payload: dict[str, Any], fmt: str = "auto") -> tuple[bytes, dict[str, str]]:
    """Build (body_bytes, headers) for the target webhook format."""
    resolved = detect_format(url, fmt)
    headers: dict[str, str] = {
        "User-Agent": f"harnessbell/{__version__}",
    }
    if resolved == "slack":
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps({"text": _summary_line(payload)}, ensure_ascii=False).encode("utf-8")
        return body, headers
    if resolved == "discord":
        headers["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps({"content": _summary_line(payload)}, ensure_ascii=False).encode("utf-8")
        return body, headers
    if resolved == "ntfy":
        status = str(payload.get("status") or "error")
        label = payload.get("task_title") or payload.get("task_id") or payload.get("run_id") or "run"
        title = f"[harnessbell] {status}: {label}"
        try:
            title.encode("ascii")
            headers["Title"] = title
        except UnicodeEncodeError:
            # RFC 2047 ASCII-safe header encoding (single line) for http.client latin-1 constraint.
            headers["Title"] = Header(title, "utf-8", maxlinelen=10000).encode()
        headers["Content-Type"] = "text/plain; charset=utf-8"
        headers["Priority"] = "high" if status in ("blocked", "error") else "default"
        headers["Tags"] = _NTFY_TAGS.get(status, "bell")
        body = _summary_line(payload).encode("utf-8")
        return body, headers

    headers["Content-Type"] = "application/json; charset=utf-8"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return body, headers


def build_opener_for_url(url: str) -> urllib.request.OpenerDirector:
    """Bypass proxy for loopback hosts; respect environment proxies for remote hosts."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in LOOPBACK_HOSTS:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def redact_url(url: str) -> str:
    """Return scheme://host[:port]/*** with path tokens, userinfo, and query stripped."""
    raw = (url or "").strip()
    if not raw:
        return "***"
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return "***"
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not host:
        return "***"
    host_fmt = f"[{host}]" if ":" in host else host
    port_fmt = f":{port}" if port is not None else ""
    return f"{parsed.scheme}://{host_fmt}{port_fmt}/***"


def _split_url_value(value: str) -> list[str]:
    return [part.strip() for part in _URL_SPLIT_RE.split(value) if part and part.strip()]


def resolve_webhook_urls(
    url: str | Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    urls: Sequence[str] | None = None,
    include_env: bool = True,
) -> list[str]:
    """Merge env and explicit webhook URLs, deduplicating while preserving input order."""
    candidates: list[str] = []
    if include_env:
        source_env = os.environ if env is None else env
        candidates.extend(_split_url_value(source_env.get(st.ENV_WEBHOOK_URL) or ""))
        candidates.extend(_split_url_value(source_env.get(st.ENV_WEBHOOK_URLS) or ""))

    def _extend_explicit(value: str | Sequence[str] | None) -> None:
        if value is None:
            return
        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                candidates.append(stripped)
            return
        for item in value:
            if isinstance(item, str):
                stripped = item.strip()
                if stripped:
                    candidates.append(stripped)

    _extend_explicit(url)
    _extend_explicit(urls)

    seen: set[str] = set()
    resolved: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            resolved.append(item)
    return resolved


def _sanitize_error(
    exc: Exception,
    parsed: urllib.parse.SplitResult,
    target_url: str,
    timeout_text: str,
) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    reason = getattr(exc, "reason", None)
    if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(
        reason, (TimeoutError, socket.timeout)
    ):
        return timeout_text
    raw_err = str(reason or exc)
    lower_err = raw_err.lower()
    if "http://" in lower_err or "https://" in lower_err or (target_url and target_url.lower() in lower_err):
        return type(exc).__name__
    for token in (
        parsed.netloc,
        parsed.hostname,
        parsed.username,
        parsed.password,
        parsed.query,
        parsed.fragment,
    ):
        if token and token.lower() in lower_err:
            return type(exc).__name__
    if parsed.path and len(parsed.path) > 1 and parsed.path.lower() in lower_err:
        return type(exc).__name__
    for seg in (parsed.path or "").split("/"):
        if len(seg) >= 3 and seg.lower() in lower_err:
            return type(exc).__name__
    return f"{type(exc).__name__}: {st.snip(raw_err, 200)}"


def _prepare_target(
    target_url: str,
    payload: dict[str, Any],
    target_fmt: str,
) -> tuple[urllib.parse.SplitResult, bytes, dict[str, str], urllib.request.OpenerDirector] | str:
    try:
        parsed = urllib.parse.urlsplit(target_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "invalid http/https URL"
        body, headers = format_request(target_url, payload, target_fmt)
        opener = build_opener_for_url(target_url)
        return parsed, body, headers, opener
    except Exception as exc:
        return f"invalid request: {type(exc).__name__}"


def send_webhook(
    rec_dir: str,
    payload: dict[str, Any],
    url: str | Sequence[str] | None = None,
    fmt: str | None = None,
    timeout: float | None = None,
    cwd: str | None = None,
    *,
    urls: Sequence[str] | None = None,
    include_env: bool | None = None,
) -> str:
    """Fan out webhook POSTs concurrently within one shared timeout cap.

    Returns 'ok', 'partial', 'failed', or 'skipped'.
    Never raises and never writes webhook URLs or secrets to state or logs.
    """
    use_env = (url is None and urls is None) if include_env is None else include_env
    targets = resolve_webhook_urls(url=url, urls=urls, include_env=use_env)
    if not targets:
        return "skipped"

    target_fmt = (fmt if fmt is not None else os.environ.get(st.ENV_WEBHOOK_FORMAT) or "auto").strip().lower()
    if target_fmt not in WEBHOOK_FORMATS:
        target_fmt = "auto"

    cap = resolve_timeout(timeout)
    timeout_text = f"timeout after {cap:g}s"
    deadline = time.monotonic() + cap
    run_id = payload.get("run_id")

    outcomes: list[dict[str, Any]] = [{} for _ in targets]
    lock = threading.Lock()
    workers: list[tuple[int, threading.Thread]] = []

    for idx, target_url in enumerate(targets):
        prepared = _prepare_target(target_url, payload, target_fmt)
        if isinstance(prepared, str):
            outcomes[idx]["error"] = prepared
            continue
        parsed, body, headers, opener = prepared

        def _post(
            i: int = idx,
            u: str = target_url,
            p: urllib.parse.SplitResult = parsed,
            b: bytes = body,
            h: dict[str, str] = headers,
            op: urllib.request.OpenerDirector = opener,
        ) -> None:
            try:
                remaining = max(0.01, deadline - time.monotonic())
                req = urllib.request.Request(u, data=b, method="POST", headers=h)
                with op.open(req, timeout=remaining) as resp:
                    resp.read(65536)
                    with lock:
                        if "error" not in outcomes[i]:
                            outcomes[i]["status"] = resp.status
            except Exception as exc:
                err_msg = _sanitize_error(exc, p, u, timeout_text)
                if isinstance(exc, urllib.error.HTTPError):
                    try:
                        exc.close()
                    except Exception:
                        pass
                with lock:
                    if "status" not in outcomes[i]:
                        outcomes[i].setdefault("error", err_msg)

        worker = threading.Thread(target=_post, name=f"harnessbell-webhook-{idx}", daemon=True)
        workers.append((idx, worker))

    for _, worker in workers:
        worker.start()

    for idx, worker in workers:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            worker.join(remaining)
        with lock:
            if "status" not in outcomes[idx] and "error" not in outcomes[idx]:
                outcomes[idx]["error"] = timeout_text

    with lock:
        snapshot = [dict(item) for item in outcomes]

    ok_count = sum(1 for item in snapshot if "status" in item)
    total = len(targets)
    if ok_count == total:
        overall = "ok"
    elif ok_count > 0:
        overall = "partial"
    else:
        overall = "failed"

    for idx, item in enumerate(snapshot):
        if "error" in item:
            st.internal_log(
                rec_dir,
                f"webhook[{idx}] failed run={run_id}: {item['error']}",
                cwd=cwd,
            )
    st.internal_log(
        rec_dir,
        f"webhook fanout: {ok_count}/{total} {overall} run={run_id}",
        cwd=cwd,
    )
    return overall
