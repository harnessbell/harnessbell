"""Unit tests for harnessbell.webhook formatters, proxy routing, and timeout cap."""
from __future__ import annotations

from email.header import decode_header, make_header
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import state as st
from harnessbell import webhook


class _CaptureHandler(http.server.BaseHTTPRequestHandler):
    received: list[tuple[dict[str, str], bytes]] = []
    delay_sec: float = 0.0

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        headers = {k.lower(): v for k, v in self.headers.items()}
        if self.delay_sec > 0:
            time.sleep(self.delay_sec)
        self.received.append((headers, body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class TestWebhookFormatters(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_payload = {
            "schema": 1,
            "run_id": "run-123",
            "task_id": "T-1",
            "task_title": "Build release",
            "source": "claude",
            "status": "done",
            "exit_code": 0,
            "signal": None,
            "duration_sec": 12.5,
            "summary": "Build release: done (exit 0)",
            "cwd": "/tmp/repo",
            "exit_file": "/tmp/state/run-123.exit",
            "finished_at": "2026-12-16T13:30:00.000+08:00",
        }

    def test_detect_format_and_payload_shapes(self) -> None:
        self.assertEqual(webhook.detect_format("https://hooks.slack.com/services/T/B/X", "auto"), "slack")
        self.assertEqual(webhook.detect_format("https://hooks.slack-gov.com/services/T/B/X", "auto"), "slack")
        self.assertEqual(webhook.detect_format("https://discord.com/api/webhooks/1/tok", "auto"), "discord")
        self.assertEqual(webhook.detect_format("https://discordapp.com/api/webhooks/1/tok", "auto"), "discord")
        self.assertEqual(webhook.detect_format("https://ntfy.sh/my-topic", "auto"), "ntfy")
        self.assertEqual(webhook.detect_format("https://example.com/hook", "auto"), "json")

        slack_body, slack_hdrs = webhook.format_request(
            "https://hooks.slack.com/services/T/B/X", self.sample_payload, "auto"
        )
        self.assertIn("harnessbell/", slack_hdrs["User-Agent"])
        self.assertIn("[harnessbell]", json.loads(slack_body.decode())["text"])

        disc_body, _ = webhook.format_request(
            "https://discord.com/api/webhooks/1/tok", self.sample_payload, "auto"
        )
        self.assertIn("[harnessbell]", json.loads(disc_body.decode())["content"])

        ntfy_body, ntfy_hdrs = webhook.format_request(
            "https://ntfy.sh/topic", {**self.sample_payload, "status": "blocked"}, "auto"
        )
        self.assertEqual(ntfy_hdrs["Priority"], "high")
        self.assertIn("Build release", ntfy_hdrs["Title"])
        self.assertIn("Build release", ntfy_body.decode())

        json_body, _ = webhook.format_request("https://example.com/hook", self.sample_payload, "json")
        self.assertEqual(json.loads(json_body.decode())["schema"], 1)

    def test_loopback_proxy_bypass_vs_remote_opener(self) -> None:
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9999", "HTTPS_PROXY": "http://127.0.0.1:9999"}):
            for host in ("http://localhost:8080/hook", "http://127.0.0.1:8080/hook", "http://[::1]:8080/hook"):
                opener = webhook.build_opener_for_url(host)
                proxy_handlers = [h for h in opener.handlers if isinstance(h, urllib.request.ProxyHandler)]
                self.assertEqual(proxy_handlers, [], f"expected proxy bypass for {host}")

            remote = webhook.build_opener_for_url("https://hooks.slack.com/services/A/B/C")
            proxy_handlers = [h for h in remote.handlers if isinstance(h, urllib.request.ProxyHandler)]
            self.assertEqual(len(proxy_handlers), 1)

    def test_live_local_post_and_timeout_cap_without_url_leak(self) -> None:
        _CaptureHandler.received = []
        _CaptureHandler.delay_sec = 0.0
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CaptureHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        secret_url = f"http://127.0.0.1:{port}/secret-token-xyz"

        try:
            with tempfile.TemporaryDirectory() as tmp:
                for fmt in ("json", "slack", "discord", "ntfy"):
                    res = webhook.send_webhook(tmp, self.sample_payload, url=secret_url, fmt=fmt)
                    self.assertEqual(res, "ok")
                self.assertEqual(len(_CaptureHandler.received), 4)

                # Slow receiver must hit timeout cap quickly and never log the secret URL
                _CaptureHandler.delay_sec = 1.5
                with mock.patch.dict(os.environ, {"HARNESSBELL_WEBHOOK_TIMEOUT": "0.15"}):
                    t0 = time.monotonic()
                    res_to = webhook.send_webhook(tmp, self.sample_payload, url=secret_url, fmt="json")
                    elapsed = time.monotonic() - t0
                self.assertEqual(res_to, "failed")
                self.assertLess(elapsed, 0.7)
                with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text = f.read()
                self.assertIn("timeout", log_text)
                self.assertNotIn("secret-token-xyz", log_text)

                # Invalid URL with control/whitespace must not leak URL into internal.log
                bad_url = f"http://127.0.0.1:{port}/secret-bad path"
                res_bad = webhook.send_webhook(tmp, self.sample_payload, url=bad_url, fmt="json")
                self.assertEqual(res_bad, "failed")
                with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text2 = f.read()
                self.assertNotIn("secret-bad", log_text2)
        finally:
            server.shutdown()
            server.server_close()

    def test_ntfy_utf8_title_encodes_and_sends_without_unicode_error(self) -> None:
        _CaptureHandler.received = []
        _CaptureHandler.delay_sec = 0.0
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CaptureHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/topic"
        utf8_payload = {
            **self.sample_payload,
            "task_title": "Deploy v0.1.0 — 修正 🚀 " + ("測試" * 30),
        }
        try:
            body, hdrs = webhook.format_request(url, utf8_payload, "ntfy")
            hdrs["Title"].encode("latin-1")
            self.assertNotIn("\n", hdrs["Title"])
            self.assertIn("🚀", body.decode("utf-8"))

            with tempfile.TemporaryDirectory() as tmp:
                res = webhook.send_webhook(tmp, utf8_payload, url=url, fmt="ntfy")
                self.assertEqual(res, "ok")
                self.assertEqual(len(_CaptureHandler.received), 1)
                rec_hdrs, rec_body = _CaptureHandler.received[0]
                self.assertIn("title", rec_hdrs)
                self.assertIn("🚀", rec_body.decode("utf-8"))
        finally:
            server.shutdown()
            server.server_close()

    def test_resolve_webhook_urls_merges_dedupes_and_preserves_order(self) -> None:
        env = {
            st.ENV_WEBHOOK_URL: " https://a.example/1 , https://b.example/2\nhttps://a.example/1 ",
            st.ENV_WEBHOOK_URLS: "https://b.example/2\r\nhttps://c.example/3, ",
        }
        merged = webhook.resolve_webhook_urls(
            urls=["https://d.example/4", "https://b.example/2", "https://e.example/5"],
            include_env=True,
            env=env,
        )
        self.assertEqual(
            merged,
            [
                "https://a.example/1",
                "https://b.example/2",
                "https://c.example/3",
                "https://d.example/4",
                "https://e.example/5",
            ],
        )
        self.assertEqual(webhook.resolve_webhook_urls(include_env=True, env={}), [])
        # Positional env argument (spec §2.1(3) compatibility) & explicit URL comma preservation
        self.assertEqual(
            webhook.resolve_webhook_urls(None, env),
            ["https://a.example/1", "https://b.example/2", "https://c.example/3"],
        )
        self.assertEqual(
            webhook.resolve_webhook_urls(
                url="https://collector.example/hook?tags=a,b",
                urls=["https://other.example/cb?x=1,2"],
                include_env=False,
            ),
            ["https://collector.example/hook?tags=a,b", "https://other.example/cb?x=1,2"],
        )

    def test_sanitize_error_case_insensitive_redaction(self) -> None:
        import urllib.parse

        url = "https://Hooks.Example.COM/SecretPath/TokEn99?ApiKey=AbCdEf"
        parsed = urllib.parse.urlsplit(url)
        for msg in (
            "Connect failed to hooks.example.com",
            "Bad path /secretpath/token99",
            "Query apikey=abcdef rejected",
            "Segment token99 refused",
        ):
            out = webhook._sanitize_error(RuntimeError(msg), parsed, url, "timeout after 5s")
            self.assertEqual(out, "RuntimeError")

    def test_redact_url_strips_tokens_and_query(self) -> None:
        self.assertEqual(
            webhook.redact_url("https://user:pass@hooks.slack.com/services/T0/B0/SECRET?token=abc#frag"),
            "https://hooks.slack.com/***",
        )
        self.assertEqual(
            webhook.redact_url("http://127.0.0.1:8787/hooks/secret-key-123"),
            "http://127.0.0.1:8787/***",
        )
        self.assertEqual(webhook.redact_url("not-a-url"), "***")

    def test_parallel_fanout_shared_timeout_and_partial_failure_isolation(self) -> None:
        class _MultiHandler(http.server.BaseHTTPRequestHandler):
            lock = threading.Lock()
            hits: list[tuple[str, bytes]] = []

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                if self.path.startswith("/slow"):
                    time.sleep(0.18)
                elif self.path.startswith("/stall"):
                    time.sleep(1.2)
                elif self.path.startswith("/fail"):
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"err")
                    return
                with self.lock:
                    self.hits.append((self.path, body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MultiHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        try:
            with tempfile.TemporaryDirectory() as tmp:
                # 1. Parallel execution: 3 slow targets (0.18s each) share 0.4s cap -> all succeed < 0.35s
                _MultiHandler.hits = []
                slow_urls = [
                    f"http://127.0.0.1:{port}/slow/1?token=tok1",
                    f"http://127.0.0.1:{port}/slow/2?token=tok2",
                    f"http://127.0.0.1:{port}/slow/3?token=tok3",
                ]
                t0 = time.monotonic()
                res_ok = webhook.send_webhook(tmp, self.sample_payload, urls=slow_urls, timeout=0.45)
                elapsed_ok = time.monotonic() - t0
                self.assertEqual(res_ok, "ok")
                self.assertLess(elapsed_ok, 0.38)
                self.assertEqual(len(_MultiHandler.hits), 3)

                # 2. Partial failure isolation: 1 fail (HTTP 500) + 1 bad scheme + 1 ok -> "partial"
                _MultiHandler.hits = []
                mixed_urls = [
                    f"http://127.0.0.1:{port}/fail/secret-fail-tok",
                    "ftp://invalid.example/secret-ftp-tok",
                    f"http://127.0.0.1:{port}/ok/secret-ok-tok",
                ]
                res_partial = webhook.send_webhook(tmp, self.sample_payload, urls=mixed_urls, timeout=1.0)
                self.assertEqual(res_partial, "partial")
                self.assertEqual(len(_MultiHandler.hits), 1)
                self.assertEqual(_MultiHandler.hits[0][0], "/ok/secret-ok-tok")

                # 3. Shared timeout cap across multiple stalling endpoints (not N * cap)
                _MultiHandler.hits = []
                stall_urls = [
                    f"http://127.0.0.1:{port}/stall/a/secret-stall-1",
                    f"http://127.0.0.1:{port}/stall/b/secret-stall-2",
                    f"http://127.0.0.1:{port}/ok/fast",
                ]
                with mock.patch.dict(os.environ, {"HARNESSBELL_WEBHOOK_TIMEOUT": "0.2"}):
                    t1 = time.monotonic()
                    res_to = webhook.send_webhook(tmp, self.sample_payload, urls=stall_urls)
                    elapsed_to = time.monotonic() - t1
                self.assertEqual(res_to, "partial")
                self.assertLess(elapsed_to, 0.55)
                self.assertEqual(len(_MultiHandler.hits), 1)

                # 4. Zero URLs or secrets leaked in internal.log; sanitized summary recorded
                with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text = f.read()
                self.assertIn("webhook fanout: 3/3 ok", log_text)
                self.assertIn("webhook fanout: 1/3 partial", log_text)
                for secret in ("secret-fail-tok", "secret-ftp-tok", "secret-ok-tok", "secret-stall-1", "secret-stall-2", "127.0.0.1"):
                    self.assertNotIn(secret, log_text)

                # 5. All targets fail -> "failed"
                res_all_fail = webhook.send_webhook(
                    tmp,
                    self.sample_payload,
                    urls=[
                        f"http://127.0.0.1:{port}/fail/1",
                        "ftp://invalid.example/2",
                    ],
                    timeout=1.0,
                )
                self.assertEqual(res_all_fail, "failed")

                # 6. Skipped when empty
                self.assertEqual(webhook.send_webhook(tmp, self.sample_payload, urls=[]), "skipped")
        finally:
            server.shutdown()
            server.server_close()

    def test_mixed_format_fanout_slack_and_json_simultaneously(self) -> None:
        captured: list[tuple[str, bytes, dict[str, str]]] = []
        cap_lock = threading.Lock()

        class _FakeResp:
            status = 200

            def read(self, _n: int = -1) -> bytes:
                return b"ok"

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        class _FakeOpener:
            def open(self, req: urllib.request.Request, timeout: float = 5.0) -> _FakeResp:
                with cap_lock:
                    captured.append((req.full_url, req.data or b"", dict(req.header_items())))
                return _FakeResp()

        urls = [
            "https://hooks.slack.com/services/T00/B00/SLACKSECRET",
            "https://collector.example.com/hooks/JSONSECRET",
        ]
        with mock.patch.object(webhook, "build_opener_for_url", return_value=_FakeOpener()):
            with tempfile.TemporaryDirectory() as tmp:
                res = webhook.send_webhook(tmp, self.sample_payload, urls=urls, fmt="auto")
                self.assertEqual(res, "ok")
                with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text = f.read()
                self.assertIn("webhook fanout: 2/2 ok", log_text)
                self.assertNotIn("SLACKSECRET", log_text)
                self.assertNotIn("JSONSECRET", log_text)
                self.assertNotIn("hooks.slack.com", log_text)

        self.assertEqual(len(captured), 2)
        by_url = {u: json.loads(body.decode("utf-8")) for u, body, _ in captured}
        self.assertIn("text", by_url[urls[0]])
        self.assertEqual(by_url[urls[1]]["schema"], 1)
        self.assertEqual(by_url[urls[1]]["run_id"], "run-123")

    def test_mixed_format_fanout_json_and_ntfy_utf8_real_http(self) -> None:
        lock = threading.Lock()
        hits: list[tuple[str, dict[str, str], bytes]] = []

        class _MixedRealHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                time.sleep(0.1)
                with lock:
                    hits.append((self.path, hdrs, body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MixedRealHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        real_build = webhook.build_opener_for_url
        direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        class _LocalNtfyRedirectOpener:
            def open(self, req: urllib.request.Request, timeout: float = 5.0):
                rewritten = req.full_url.replace("https://ntfy.sh/", f"http://127.0.0.1:{port}/ntfy/", 1)
                local_req = urllib.request.Request(
                    rewritten,
                    data=req.data,
                    method=req.get_method(),
                    headers=dict(req.header_items()),
                )
                return direct_opener.open(local_req, timeout=timeout)

        def _route_opener(target_url: str):
            if target_url.startswith("https://ntfy.sh/"):
                return _LocalNtfyRedirectOpener()
            return real_build(target_url)

        utf8_title = "Deploy v0.1.0 — 並行扇出 🚀 " + ("中文測試" * 10)
        payload = {
            **self.sample_payload,
            "task_title": utf8_title,
            "summary": f"{utf8_title}: done (exit 0)",
        }
        urls = [
            f"http://127.0.0.1:{port}/json/secret-json-tok",
            "https://ntfy.sh/secret-ntfy-topic",
        ]

        try:
            with mock.patch.object(webhook, "build_opener_for_url", side_effect=_route_opener):
                with tempfile.TemporaryDirectory() as tmp:
                    t0 = time.monotonic()
                    res = webhook.send_webhook(tmp, payload, urls=urls, fmt="auto", timeout=1.0)
                    elapsed = time.monotonic() - t0
                    self.assertEqual(res, "ok")
                    self.assertLess(elapsed, 0.45)

                    with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                        log_text = f.read()
                    self.assertIn("webhook fanout: 2/2 ok", log_text)
                    for secret in ("secret-json-tok", "secret-ntfy-topic", "ntfy.sh", "127.0.0.1"):
                        self.assertNotIn(secret, log_text)

            self.assertEqual(len(hits), 2)
            by_path = {path: (hdrs, body) for path, hdrs, body in hits}
            self.assertIn("/json/secret-json-tok", by_path)
            self.assertIn("/ntfy/secret-ntfy-topic", by_path)

            json_hdrs, json_body = by_path["/json/secret-json-tok"]
            self.assertIn("application/json", json_hdrs.get("content-type", ""))
            json_obj = json.loads(json_body.decode("utf-8"))
            self.assertEqual(json_obj["schema"], 1)
            self.assertEqual(json_obj["run_id"], "run-123")
            self.assertEqual(json_obj["task_title"], utf8_title)

            ntfy_hdrs, ntfy_body = by_path["/ntfy/secret-ntfy-topic"]
            self.assertIn("text/plain", ntfy_hdrs.get("content-type", ""))
            self.assertEqual(ntfy_hdrs.get("tags"), "white_check_mark")
            self.assertEqual(ntfy_hdrs.get("priority"), "default")
            raw_title = ntfy_hdrs["title"]
            raw_title.encode("ascii")
            decoded_title = str(make_header(decode_header(raw_title)))
            self.assertEqual(decoded_title, f"[harnessbell] done: {utf8_title}")
            self.assertIn(utf8_title, ntfy_body.decode("utf-8"))
        finally:
            server.shutdown()
            server.server_close()

    def test_timeout_race_does_not_overwrite_error_with_late_status(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        class _LateResp:
            status = 200

            def read(self, _n: int = -1) -> bytes:
                entered.set()
                release.wait(timeout=2.0)
                return b"ok"

            def __enter__(self) -> "_LateResp":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        class _LateOpener:
            def open(self, _req: urllib.request.Request, timeout: float = 5.0) -> _LateResp:
                return _LateResp()

        with mock.patch.object(webhook, "build_opener_for_url", return_value=_LateOpener()):
            with tempfile.TemporaryDirectory() as tmp:
                def _release_after_deadline() -> None:
                    entered.wait(timeout=1.0)
                    time.sleep(0.18)
                    release.set()

                releaser = threading.Thread(target=_release_after_deadline, daemon=True)
                releaser.start()
                res = webhook.send_webhook(
                    tmp,
                    self.sample_payload,
                    urls=["https://collector.example.com/hooks/late-tok"],
                    timeout=0.05,
                )
                releaser.join(timeout=2.0)
                self.assertEqual(res, "failed")
                with open(os.path.join(tmp, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text = f.read()
                self.assertIn("webhook[0] failed", log_text)
                self.assertIn("timeout after 0.05s", log_text)
                self.assertIn("webhook fanout: 0/1 failed", log_text)
                self.assertNotIn("late-tok", log_text)


if __name__ == "__main__":
    unittest.main()
