"""Unit tests for harnessbell.runner and single-flight task locking."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import runner
from harnessbell import state as st


class TestRunnerAndLocks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.path.join(self.tmp.name, "project")
        self.state_home = os.path.join(self.tmp.name, "state-home")
        os.makedirs(self.cwd)
        os.makedirs(self.state_home)
        self.env_patch = mock.patch.dict(
            os.environ,
            {"HARNESSBELL_HOME": self.state_home},
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_zero_project_pollution_and_exit_codes(self) -> None:
        rc = runner.run_command(
            [sys.executable, "-c", "import os, sys; print('hello'); sys.exit(0)"],
            cwd=self.cwd,
            run_id="run-ok-1",
            task_id="task-1",
            task_title="Smoke Task",
        )
        self.assertEqual(rc, 0)
        self.assertEqual(os.listdir(self.cwd), [])

        rec_dir = st.record_dir(self.cwd, home=self.state_home)
        state_data = st.read_json(os.path.join(rec_dir, "run-ok-1.json"))
        self.assertEqual(state_data["status"], "done")
        self.assertEqual(state_data["exit_code"], 0)
        self.assertEqual(state_data["task_id"], "task-1")
        self.assertIn("hello", state_data["output_summary"])

        exit_data = st.read_json(os.path.join(rec_dir, "run-ok-1.exit"))
        self.assertEqual(exit_data["status"], "done")
        self.assertEqual(exit_data["exit_code"], 0)

        # Non-zero exit code preserved exactly
        rc_fail = runner.run_command(
            [sys.executable, "-c", "import sys; sys.exit(42)"],
            cwd=self.cwd,
            run_id="run-fail-42",
        )
        self.assertEqual(rc_fail, 42)
        self.assertEqual(os.listdir(self.cwd), [])

        # Missing binary returns 127
        rc_missing = runner.run_command(
            ["definitely-nonexistent-binary-harnessbell-test"],
            cwd=self.cwd,
            run_id="run-missing",
        )
        self.assertEqual(rc_missing, 127)

        # Duplicate run_id returns 2
        rc_dup = runner.run_command(
            [sys.executable, "-c", "pass"],
            cwd=self.cwd,
            run_id="run-ok-1",
        )
        self.assertEqual(rc_dup, 2)

    def test_child_env_and_auto_source_detection(self) -> None:
        self.assertEqual(runner.detect_source(["/usr/local/bin/claude", "-p"], "auto"), "claude")
        self.assertEqual(runner.detect_source(["codex"], "auto"), "codex")
        self.assertEqual(runner.detect_source(["gemini"], "auto"), "gemini")
        self.assertEqual(runner.detect_source(["cursor-agent"], "auto"), "cursor")
        self.assertEqual(runner.detect_source(["agy"], "auto"), "agy")
        self.assertEqual(runner.detect_source(["python3"], "auto"), "generic")

        out_env_file = os.path.join(self.tmp.name, "env.json")
        script = (
            "import json, os; "
            f"f = open({out_env_file!r}, 'w'); "
            "f.write(json.dumps({k: os.environ.get(k) for k in ("
            "'HARNESSBELL_ACTIVE','HARNESSBELL_RUN_ID','HARNESSBELL_STATE_FILE',"
            "'HARNESSBELL_PROJECT_DIR','HARNESSBELL_RECORD_DIR')})); "
            "f.close()"
        )
        rc = runner.run_command([sys.executable, "-c", script], cwd=self.cwd, run_id="env-check")
        self.assertEqual(rc, 0)
        with open(out_env_file, encoding="utf-8") as f:
            captured = json.loads(f.read())
        self.assertEqual(captured["HARNESSBELL_ACTIVE"], "1")
        self.assertEqual(captured["HARNESSBELL_RUN_ID"], "env-check")
        self.assertEqual(captured["HARNESSBELL_PROJECT_DIR"], st.real(self.cwd))
        self.assertTrue(os.path.isabs(captured["HARNESSBELL_STATE_FILE"]))
        self.assertTrue(os.path.isabs(captured["HARNESSBELL_RECORD_DIR"]))

    def test_single_flight_task_lock_rejects_concurrent_run(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env["PYTHONPATH"] = repo_src
        env["HARNESSBELL_HOME"] = self.state_home

        p1 = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "run",
                "--cwd",
                self.cwd,
                "--task-id",
                "T-100",
                "--run-id",
                "first-run",
                "--",
                sys.executable,
                "-c",
                "import time; time.sleep(2.5)",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            # Wait for first run to acquire lock & register
            rec_dir = st.record_dir(self.cwd, home=self.state_home)
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                data = st.read_json(os.path.join(rec_dir, "first-run.json"))
                if data.get("pid"):
                    break
                time.sleep(0.05)

            p2 = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "harnessbell",
                    "run",
                    "--cwd",
                    self.cwd,
                    "--task-id",
                    "T-100",
                    "--run-id",
                    "second-run",
                    "--",
                    sys.executable,
                    "-c",
                    "print('should not run')",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(p2.returncode, 2)
            self.assertIn("T-100", p2.stderr)
        finally:
            p1.terminate()
            p1.wait(timeout=5)

    def test_signal_forwarding_returns_128_plus_sig(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env["PYTHONPATH"] = repo_src
        env["HARNESSBELL_HOME"] = self.state_home
        rec_dir = st.record_dir(self.cwd, home=self.state_home)

        p = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "run",
                "--cwd",
                self.cwd,
                "--run-id",
                "sig-run",
                "--",
                sys.executable,
                "-c",
                "import time; time.sleep(10)",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            data = st.read_json(os.path.join(rec_dir, "sig-run.json"))
            if data.get("pid"):
                break
            time.sleep(0.05)

        p.send_signal(signal.SIGTERM)
        rc = p.wait(timeout=5)
        self.assertEqual(rc, 128 + signal.SIGTERM)
        state_data = st.read_json(os.path.join(rec_dir, "sig-run.json"))
        self.assertEqual(state_data["status"], "error")
        self.assertEqual(state_data["signal"], "SIGTERM")

    def test_hook_cmd_isolated_and_receives_env(self) -> None:
        marker = os.path.join(self.tmp.name, "hook_cmd_seen.txt")
        hook_cmd = (
            f"printf '%s|%s|%s' \"$HARNESSBELL_EVENT_NAME\" \"$HARNESSBELL_EVENT_STATUS\" "
            f"\"$HARNESSBELL_EVENT_FILE\" > {marker}; exit 19"
        )
        with mock.patch.dict(os.environ, {"HARNESSBELL_HOOK_CMD": hook_cmd}):
            rc = runner.run_command(
                [sys.executable, "-c", "print('done')"],
                cwd=self.cwd,
                run_id="hook-cmd-run",
            )
        self.assertEqual(rc, 0)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not os.path.exists(marker):
            time.sleep(0.05)
        self.assertTrue(os.path.exists(marker))
        with open(marker, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("exit|done|", content)

    def test_cwd_covering_state_home_refuses_without_pollution(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        with tempfile.TemporaryDirectory() as fake_home:
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": fake_home,
                "PYTHONPATH": repo_src,
            }
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "harnessbell",
                    "run",
                    "--cwd",
                    fake_home,
                    "--",
                    sys.executable,
                    "-c",
                    "print('should not run')",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("inside --cwd", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(os.listdir(fake_home), [])

        # Symlinked state_home/runs pointing back into cwd must also be rejected cleanly
        with tempfile.TemporaryDirectory() as tmp2:
            proj = os.path.join(tmp2, "proj")
            bad_home = os.path.join(tmp2, "bad-home")
            os.makedirs(proj)
            os.makedirs(bad_home)
            os.symlink(proj, os.path.join(bad_home, "runs"))
            env2 = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": tmp2,
                "HARNESSBELL_HOME": bad_home,
                "PYTHONPATH": repo_src,
            }
            proc2 = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "harnessbell",
                    "run",
                    "--cwd",
                    proj,
                    "--",
                    sys.executable,
                    "-c",
                    "print('should not run')",
                ],
                env=env2,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(proc2.returncode, 2)
            self.assertNotIn("Traceback", proc2.stderr)
            self.assertEqual(os.listdir(proj), [])

    def test_pid_write_failure_still_waits_and_preserves_exit_code(self) -> None:
        orig_state_lock = st.state_lock
        calls = {"count": 0}

        def flaky_state_lock(state_file: str, cwd: str | None = None):
            calls["count"] += 1
            # Fail only the 2nd lock call (the post-Popen pid update)
            if calls["count"] == 2:
                raise OSError("simulated lock error during pid update")
            return orig_state_lock(state_file, cwd=cwd)

        with mock.patch.object(st, "state_lock", side_effect=flaky_state_lock):
            rc = runner.run_command(
                [sys.executable, "-c", "import sys; sys.exit(17)"],
                cwd=self.cwd,
                run_id="pid-err-run",
            )
        self.assertEqual(rc, 17)
        rec_dir = st.record_dir(self.cwd, home=self.state_home)
        exit_data = st.read_json(st.exit_path(rec_dir, "pid-err-run"))
        self.assertEqual(exit_data["exit_code"], 17)

    def test_cli_task_id_env_state_file_fallback_no_blocked_scan_and_title_dash_h(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": repo_src,
            "HARNESSBELL_HOME": self.state_home,
            "HARNESSBELL_TASK_ID": "ENV-TASK-7",
        })
        inside_state = os.path.join(self.cwd, "bad-state.json")
        # Passing '--task-title -h' must not falsely trigger --help (rc=0)
        bad_title = subprocess.run(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "run",
                "--cwd",
                self.cwd,
                "--task-title",
                "-h",
                "--",
                sys.executable,
                "-c",
                "pass",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(bad_title.returncode, 2)

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "run",
                "--cwd",
                self.cwd,
                "--run-id",
                "cli-flags-1",
                "--task-title=-h",
                "--state-file",
                inside_state,
                "--no-blocked-scan",
                "--",
                sys.executable,
                "-c",
                "print('waiting for approval')",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(os.path.exists(inside_state))
        self.assertIn("ignoring --state-file inside --cwd", proc.stderr)
        rec_dir = st.record_dir(self.cwd, home=self.state_home)
        data = st.read_json(os.path.join(rec_dir, "cli-flags-1.json"))
        self.assertEqual(data["task_id"], "ENV-TASK-7")
        self.assertEqual(data["task_title"], "-h")
        self.assertEqual(data["status"], "done")


if __name__ == "__main__":
    unittest.main()
