"""Unit tests for orphan recovery (`harnessbell recover`)."""
from __future__ import annotations

import datetime
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import registry as reg
from harnessbell import state as st


class TestOrphanRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.path.join(self.tmp.name, "repo")
        self.home = os.path.join(self.tmp.name, "state-home")
        os.makedirs(self.cwd)
        os.makedirs(self.home)
        self.env_patch = mock.patch.dict(os.environ, {"HARNESSBELL_HOME": self.home}, clear=False)
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tmp.cleanup()

    def _write_run(self, run_id: str, data: dict) -> str:
        rec_dir = st.record_dir(self.cwd, home=self.home)
        path = os.path.join(rec_dir, f"{run_id}.json")
        st.atomic_write_json(path, data, cwd=self.cwd)
        return path

    def test_recover_orphan_dry_run_and_apply(self) -> None:
        rec_dir = st.record_dir(self.cwd, home=self.home)
        state_file = self._write_run(
            "orphan-1",
            {
                "schema": 1,
                "run_id": "orphan-1",
                "task_id": "T-orp",
                "source": "claude",
                "cwd": st.real(self.cwd),
                "status": "running",
                "pid": 99999991,
                "wrapper_pid": 99999992,
                "started_at": "2026-01-01T00:00:00.000+00:00",
                "finished_at": None,
                "bridge": {"start": {"at": "2026-01-01T00:00:00.000+00:00", "by": "harnessbell-run"}},
            },
        )
        st.atomic_write_json(
            st.active_runs_path(self.cwd, home=self.home),
            {
                "schema": 1,
                "runs": [
                    {
                        "run_id": "orphan-1",
                        "task_id": "T-orp",
                        "pid": 99999991,
                        "wrapper_pid": 99999992,
                        "cwd": st.real(self.cwd),
                    }
                ],
            },
            cwd=self.cwd,
        )

        dry = reg.recover_project(self.cwd, dry_run=True, home=self.home)
        self.assertEqual(len(dry), 1)
        self.assertEqual(dry[0]["run_id"], "orphan-1")
        self.assertFalse(dry[0]["recovered"])
        self.assertTrue(dry[0]["dry_run"])
        self.assertEqual(st.read_json(state_file)["status"], "running")

        applied = reg.recover_project(self.cwd, dry_run=False, home=self.home)
        self.assertEqual(len(applied), 1)
        self.assertTrue(applied[0]["recovered"])

        updated = st.read_json(state_file)
        self.assertEqual(updated["status"], "error")
        self.assertTrue(updated["recovered"])
        self.assertIn("terminal", updated["bridge"])

        exit_data = st.read_json(st.exit_path(rec_dir, "orphan-1"))
        self.assertEqual(exit_data["status"], "error")

        active = st.read_json(st.active_runs_path(self.cwd, home=self.home))
        self.assertEqual(active["runs"], [])

        # Second recover is a no-op
        self.assertEqual(reg.recover_project(self.cwd, home=self.home), [])

    def test_recover_skips_alive_child_and_recent_unknown_pid(self) -> None:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
        try:
            self._write_run(
                "alive-child",
                {
                    "schema": 1,
                    "run_id": "alive-child",
                    "cwd": st.real(self.cwd),
                    "status": "running",
                    "pid": child.pid,
                    "wrapper_pid": 99999993,
                    "started_at": "2026-01-01T00:00:00.000+00:00",
                    "finished_at": None,
                    "bridge": {},
                },
            )
            recent_iso = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
            self._write_run(
                "recent-no-pid",
                {
                    "schema": 1,
                    "run_id": "recent-no-pid",
                    "cwd": st.real(self.cwd),
                    "status": "running",
                    "pid": None,
                    "wrapper_pid": 99999994,
                    "started_at": recent_iso,
                    "finished_at": None,
                    "bridge": {},
                },
            )
            self.assertEqual(reg.recover_project(self.cwd, home=self.home), [])
        finally:
            child.terminate()
            child.wait(timeout=5)

    def test_recover_all_and_unterminated_run(self) -> None:
        state_file = self._write_run(
            "unterminated-done",
            {
                "schema": 1,
                "run_id": "unterminated-done",
                "cwd": st.real(self.cwd),
                "source": "codex",
                "status": "done",
                "exit_code": 0,
                "signal": None,
                "wrapper_pid": 99999995,
                "finished_at": "2026-01-01T00:01:00.000+00:00",
                "bridge": {"start": {"at": "2026-01-01T00:00:00.000+00:00", "by": "harnessbell-run"}},
            },
        )
        items = reg.recover_all(home=self.home)
        self.assertEqual([i["run_id"] for i in items], ["unterminated-done"])
        final = st.read_json(state_file)
        self.assertEqual(final["status"], "done")
        self.assertIn("terminal", final["bridge"])

    def test_real_sigkill_wrapper_orphan_recovery_e2e(self) -> None:
        import signal
        import time

        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.update({"PYTHONPATH": repo_src, "HARNESSBELL_HOME": self.home})
        rec_dir = st.record_dir(self.cwd, home=self.home)

        wrapper = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "run",
                "--cwd",
                self.cwd,
                "--task-id",
                "T-kill",
                "--run-id",
                "sigkill-wrap-1",
                "--",
                sys.executable,
                "-c",
                "import time; time.sleep(30)",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        child_pid = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                data = st.read_json(os.path.join(rec_dir, "sigkill-wrap-1.json"))
                if data.get("pid"):
                    child_pid = data["pid"]
                    break
                time.sleep(0.05)
            self.assertIsNotNone(child_pid)

            # Kill wrapper with SIGKILL and kill child so both are dead
            os.kill(wrapper.pid, signal.SIGKILL)
            wrapper.wait(timeout=5)
            os.kill(child_pid, signal.SIGKILL)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and reg.pid_alive(child_pid):
                time.sleep(0.05)

            rec = subprocess.run(
                [sys.executable, "-m", "harnessbell", "recover", "--cwd", self.cwd],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(rec.returncode, 0)
            items = [json.loads(line) for line in rec.stdout.splitlines() if line.strip()]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["run_id"], "sigkill-wrap-1")
            self.assertTrue(items[0]["recovered"])
            self.assertEqual(st.read_json(os.path.join(rec_dir, "sigkill-wrap-1.json"))["status"], "error")
        finally:
            if wrapper.poll() is None:
                wrapper.kill()
                wrapper.wait(timeout=5)
            if child_pid and reg.pid_alive(child_pid):
                with mock.patch("os.kill"):
                    pass
                try:
                    os.kill(child_pid, signal.SIGKILL)
                except OSError:
                    pass

    def test_recover_triggers_multi_target_env_webhooks_without_url_leak(self) -> None:
        lock = threading.Lock()
        hits: list[tuple[str, dict]] = []

        class _RecoverWebhookHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                with lock:
                    hits.append((self.path, body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RecoverWebhookHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        try:
            u1 = f"http://127.0.0.1:{port}/rec1/secret-rec-tok1"
            u2 = f"http://127.0.0.1:{port}/rec2/secret-rec-tok2?k=v"
            u3 = f"http://127.0.0.1:{port}/rec3/secret-rec-tok3"

            rec_dir = st.record_dir(self.cwd, home=self.home)
            state_file = self._write_run(
                "orphan-wh-1",
                {
                    "schema": 1,
                    "run_id": "orphan-wh-1",
                    "task_id": "T-rec-wh",
                    "task_title": "Recover Fanout",
                    "source": "claude",
                    "cwd": st.real(self.cwd),
                    "status": "running",
                    "pid": 99999991,
                    "wrapper_pid": 99999992,
                    "started_at": "2026-01-01T00:00:00.000+00:00",
                    "finished_at": None,
                    "bridge": {"start": {"at": "2026-01-01T00:00:00.000+00:00", "by": "harnessbell-run"}},
                },
            )

            with mock.patch.dict(
                os.environ,
                {
                    st.ENV_WEBHOOK_URL: f"{u1},{u2}",
                    st.ENV_WEBHOOK_URLS: f"{u2}\n{u3}",
                },
            ):
                applied = reg.recover_project(self.cwd, dry_run=False, home=self.home)

            self.assertEqual(len(applied), 1)
            self.assertTrue(applied[0]["recovered"])
            self.assertEqual(
                sorted(p for p, _ in hits),
                ["/rec1/secret-rec-tok1", "/rec2/secret-rec-tok2?k=v", "/rec3/secret-rec-tok3"],
            )
            for _, payload in hits:
                self.assertEqual(payload["run_id"], "orphan-wh-1")
                self.assertEqual(payload["status"], "error")
                self.assertIn("orphan recovered", payload["summary"])

            with open(state_file, encoding="utf-8") as f:
                state_text = f.read()
            self.assertEqual(json.loads(state_text)["bridge"]["terminal"]["webhook"], "ok")

            for path in (
                state_file,
                st.exit_path(rec_dir, "orphan-wh-1"),
                os.path.join(rec_dir, st.EVENTS),
                os.path.join(rec_dir, st.LAST_EVENT),
                os.path.join(rec_dir, st.INTERNAL_LOG),
            ):
                self.assertTrue(os.path.isfile(path), f"expected {path}")
                with open(path, encoding="utf-8") as f:
                    content = f.read()
                for forbidden in ("http://", "127.0.0.1", "secret-rec-tok1", "secret-rec-tok2", "secret-rec-tok3", "k=v"):
                    self.assertNotIn(forbidden, content)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
