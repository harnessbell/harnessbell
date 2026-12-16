"""Unit tests for harnessbell.registry and `ps`."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import registry as reg
from harnessbell import state as st


class TestRegistryAndPs(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd_a = os.path.join(self.tmp.name, "proj-a")
        self.cwd_b = os.path.join(self.tmp.name, "proj-b")
        self.home = os.path.join(self.tmp.name, "state-home")
        os.makedirs(self.cwd_a)
        os.makedirs(self.cwd_b)
        os.makedirs(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_ps_live_and_stale_filtering(self) -> None:
        with mock.patch.dict(os.environ, {"HARNESSBELL_HOME": self.home}):
            repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
            env = dict(os.environ)
            env["PYTHONPATH"] = repo_src

            # Add a dead stale entry directly into active-runs.json
            st.atomic_write_json(
                st.active_runs_path(home=self.home),
                {
                    "schema": 1,
                    "runs": [
                        {
                            "run_id": "stale-run-1",
                            "task_id": "T-stale",
                            "source": "claude",
                            "pid": 99999999,
                            "wrapper_pid": 99999998,
                            "started_at": st.now_iso(),
                            "status": "running",
                            "cwd": st.real(self.cwd_b),
                        }
                    ],
                },
            )

            p = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "harnessbell",
                    "run",
                    "--cwd",
                    self.cwd_a,
                    "--task-id",
                    "T-live",
                    "--run-id",
                    "live-run-1",
                    "--",
                    sys.executable,
                    "-c",
                    "import time; time.sleep(3)",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                rec_dir = st.record_dir(self.cwd_a, home=self.home)
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    runs = reg.list_runs(home=self.home)
                    if any(r["run_id"] == "live-run-1" for r in runs):
                        break
                    time.sleep(0.05)

                live_only = reg.list_runs(home=self.home)
                self.assertEqual([r["run_id"] for r in live_only], ["live-run-1"])

                filtered_b = reg.list_runs(cwd=self.cwd_b, home=self.home)
                self.assertEqual(filtered_b, [])

                with_stale = reg.list_runs(show_all=True, home=self.home)
                self.assertEqual(
                    {r["run_id"] for r in with_stale},
                    {"live-run-1", "stale-run-1"},
                )

                table = reg.render_ps_table(with_stale, show_all=True)
                self.assertIn("RUN_ID", table)
                self.assertIn("live-run-1", table)
                self.assertIn("stale-run-1", table)
                self.assertIn("harnessbell recover", table)

                ps_json = subprocess.run(
                    [sys.executable, "-m", "harnessbell", "ps", "--json"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(ps_json.returncode, 0)
                parsed = json.loads(ps_json.stdout)
                self.assertEqual(parsed["schema"], 1)
                self.assertEqual([r["run_id"] for r in parsed["runs"]], ["live-run-1"])
            finally:
                p.terminate()
                p.wait(timeout=5)
                self.assertTrue(os.path.isdir(rec_dir))

    def test_pid_alive_overflow_returns_false(self) -> None:
        self.assertFalse(reg.pid_alive(10**30))
        self.assertFalse(reg.pid_alive(-1))
        self.assertFalse(reg.pid_alive(True))


if __name__ == "__main__":
    unittest.main()
