"""End-to-end CLI tests in a clean stranger environment."""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import __version__
from harnessbell import state as st


class _WebhookRecorder(http.server.BaseHTTPRequestHandler):
    events: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        self.events.append(json.loads(body.decode("utf-8")))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class TestE2ECli(unittest.TestCase):
    def test_stranger_clean_environment_lifecycle(self) -> None:
        _WebhookRecorder.events = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _WebhookRecorder)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                fake_home = os.path.join(tmp, "home")
                cwd = os.path.join(tmp, "workspace")
                os.makedirs(fake_home)
                os.makedirs(cwd)

                # Stranger environment: fresh HOME, unset HARNESSBELL_HOME & XDG_STATE_HOME
                env = {
                    "PATH": os.environ.get("PATH", ""),
                    "HOME": fake_home,
                    "PYTHONPATH": repo_src,
                }

                # 1. --version
                ver = subprocess.run(
                    [sys.executable, "-m", "harnessbell", "--version"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(ver.returncode, 0)
                self.assertEqual(ver.stdout.strip(), f"harnessbell {__version__}")

                # 2. ps on clean home
                ps0 = subprocess.run(
                    [sys.executable, "-m", "harnessbell", "ps", "--json"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(ps0.returncode, 0)
                self.assertEqual(json.loads(ps0.stdout)["runs"], [])

                # 3. hooks status on clean home
                hs = subprocess.run(
                    [sys.executable, "-m", "harnessbell", "hooks", "status", "--json"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(hs.returncode, 0)
                self.assertEqual(len(json.loads(hs.stdout)["targets"]), 5)

                # 4. run with completion webhook and zero writes in cwd
                run_res = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "harnessbell",
                        "run",
                        "--cwd",
                        cwd,
                        "--task-id",
                        "E2E-1",
                        "--task-title",
                        "E2E Check",
                        "--run-id",
                        "e2e-run-1",
                        "--webhook-url",
                        f"http://127.0.0.1:{port}/notify",
                        "--",
                        sys.executable,
                        "-c",
                        "print('e2e ok')",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(run_res.returncode, 0)
                self.assertIn("e2e ok", run_res.stdout)
                self.assertEqual(os.listdir(cwd), [])

                # State lives under default ~/.local/state/harnessbell
                default_home = os.path.join(fake_home, ".local", "state", "harnessbell")
                rec_dir = st.record_dir(cwd, home=default_home)
                exit_file = st.exit_path(rec_dir, "e2e-run-1")
                self.assertTrue(os.path.isfile(exit_file))
                self.assertEqual(st.read_json(exit_file)["status"], "done")

                # Webhook received structured JSON payload
                self.assertEqual(len(_WebhookRecorder.events), 1)
                evt = _WebhookRecorder.events[0]
                self.assertEqual(evt["schema"], 1)
                self.assertEqual(evt["run_id"], "e2e-run-1")
                self.assertEqual(evt["task_id"], "E2E-1")
                self.assertEqual(evt["status"], "done")

                # 5. recover on clean project prints nothing
                rec_res = subprocess.run(
                    [sys.executable, "-m", "harnessbell", "recover", "--cwd", cwd],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(rec_res.returncode, 0)
                self.assertEqual(rec_res.stdout.strip(), "")
        finally:
            server.shutdown()
            server.server_close()

    def test_pyz_propagates_nonzero_exit_codes(self) -> None:
        repo_root = os.path.dirname(os.path.dirname(__file__))
        build_script = os.path.join(repo_root, "scripts", "build_pyz.py")
        with tempfile.TemporaryDirectory() as tmp:
            pyz_path = os.path.join(tmp, "harnessbell.pyz")
            cwd = os.path.join(tmp, "proj")
            home = os.path.join(tmp, "state")
            os.makedirs(cwd)
            os.makedirs(home)

            built = subprocess.run(
                [sys.executable, build_script, "--output", pyz_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertTrue(os.path.isfile(pyz_path))

            env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp, "HARNESSBELL_HOME": home}

            ver = subprocess.run(
                [sys.executable, pyz_path, "--version"],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(ver.returncode, 0)
            self.assertEqual(ver.stdout.strip(), f"harnessbell {__version__}")

            rc42 = subprocess.run(
                [
                    sys.executable,
                    pyz_path,
                    "run",
                    "--cwd",
                    cwd,
                    "--",
                    sys.executable,
                    "-c",
                    "import sys; sys.exit(42)",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(rc42.returncode, 42)

            rc2 = subprocess.run(
                [sys.executable, pyz_path, "unknown-cmd"],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(rc2.returncode, 2)

    def test_release_workflow_separates_pypi_artifacts(self) -> None:
        repo_root = os.path.dirname(os.path.dirname(__file__))
        wf_path = os.path.join(repo_root, ".github", "workflows", "release.yml")
        with open(wf_path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("name: pypi-dist", text)
        release_section = text.split("github-release:", 1)[1].split("publish-pypi:", 1)[0]
        self.assertIn("name: dist-artifacts", release_section)
        self.assertNotIn("name: pypi-dist", release_section)
        publish_section = text.split("publish-pypi:", 1)[1].split("update-homebrew-tap:", 1)[0]
        self.assertIn("name: pypi-dist", publish_section)
        self.assertNotIn("name: dist-artifacts", publish_section)

    def test_e2e_multi_webhook_fanout_merges_env_and_cli_without_url_leak(self) -> None:
        lock = threading.Lock()
        hits: list[tuple[str, dict]] = []

        class _MultiRecorder(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path.startswith("/fail"):
                    self.send_response(502)
                    self.end_headers()
                    return
                with lock:
                    hits.append((self.path, body))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MultiRecorder)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")

        try:
            with tempfile.TemporaryDirectory() as tmp:
                fake_home = os.path.join(tmp, "home")
                cwd = os.path.join(tmp, "workspace")
                os.makedirs(fake_home)
                os.makedirs(cwd)

                u_env1 = f"http://127.0.0.1:{port}/env1/secret-tok-1?key=k1"
                u_env2 = f"http://127.0.0.1:{port}/env2/secret-tok-2"
                u_fail = f"http://127.0.0.1:{port}/fail/secret-tok-fail"
                u_cli = f"http://127.0.0.1:{port}/cli/secret-tok-3"

                env = {
                    "PATH": os.environ.get("PATH", ""),
                    "HOME": fake_home,
                    "PYTHONPATH": repo_src,
                    st.ENV_WEBHOOK_URL: f"{u_env1},{u_env2}",
                    st.ENV_WEBHOOK_URLS: f"{u_env2}\n{u_fail}",
                }

                res = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "harnessbell",
                        "run",
                        "--cwd",
                        cwd,
                        "--run-id",
                        "fanout-e2e-1",
                        "--webhook-url",
                        u_cli,
                        "--webhook-url",
                        u_env1,  # duplicate across env + CLI should dedupe
                        "--",
                        sys.executable,
                        "-c",
                        "import sys; sys.exit(7)",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                # Partial webhook failure must never alter child exit code
                self.assertEqual(res.returncode, 7)

                paths = sorted(p for p, _ in hits)
                self.assertEqual(
                    paths,
                    ["/cli/secret-tok-3", "/env1/secret-tok-1?key=k1", "/env2/secret-tok-2"],
                )

                rec_dir = st.record_dir(cwd, home=os.path.join(fake_home, ".local", "state", "harnessbell"))
                exit_file = st.exit_path(rec_dir, "fanout-e2e-1")
                events_file = os.path.join(rec_dir, st.EVENTS)
                last_event_file = os.path.join(rec_dir, st.LAST_EVENT)
                with open(os.path.join(rec_dir, "fanout-e2e-1.json"), encoding="utf-8") as f:
                    state_text = f.read()
                with open(os.path.join(rec_dir, st.INTERNAL_LOG), encoding="utf-8") as f:
                    log_text = f.read()
                with open(exit_file, encoding="utf-8") as f:
                    exit_text = f.read()
                with open(events_file, encoding="utf-8") as f:
                    events_text = f.read()
                with open(last_event_file, encoding="utf-8") as f:
                    last_event_text = f.read()
                state_obj = json.loads(state_text)

                self.assertEqual(state_obj["bridge"]["terminal"]["webhook"], "partial")
                self.assertIn("webhook fanout: 3/4 partial", log_text)
                for forbidden in (
                    "http://",
                    "127.0.0.1",
                    "secret-tok-1",
                    "secret-tok-2",
                    "secret-tok-3",
                    "secret-tok-fail",
                    "key=k1",
                ):
                    self.assertNotIn(forbidden, state_text)
                    self.assertNotIn(forbidden, log_text)
                    self.assertNotIn(forbidden, exit_text)
                    self.assertNotIn(forbidden, events_text)
                    self.assertNotIn(forbidden, last_event_text)
        finally:
            server.shutdown()
            server.server_close()

    def test_pyproject_version_and_pep639_metadata(self) -> None:
        repo_root = os.path.dirname(os.path.dirname(__file__))
        with open(os.path.join(repo_root, "pyproject.toml"), encoding="utf-8") as f:
            pyproject = f.read()
        self.assertIn(f'version = "{__version__}"', pyproject)
        self.assertIn('license = "MIT"', pyproject)
        self.assertIn('license-files = ["LICENSE"]', pyproject)
        self.assertNotIn("License :: OSI Approved", pyproject)


if __name__ == "__main__":
    unittest.main()
