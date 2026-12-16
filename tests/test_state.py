"""Unit tests for harnessbell.state."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import state as st


class TestStateSafetyAndPaths(unittest.TestCase):
    def test_write_allowed_blocks_cwd_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.path.join(tmp, "repo")
            outside = os.path.join(tmp, "outside")
            os.makedirs(cwd)
            os.makedirs(outside)

            self.assertFalse(st.write_allowed(cwd, cwd))
            self.assertFalse(st.write_allowed(os.path.join(cwd, "sub", "a.json"), cwd))
            self.assertFalse(st.write_allowed(os.path.join(cwd, "a.json"), None))
            self.assertTrue(st.write_allowed(os.path.join(outside, "a.json"), cwd))

            # Symlink outside pointing into cwd must be blocked
            link_dir = os.path.join(tmp, "link_to_repo")
            os.symlink(cwd, link_dir)
            self.assertFalse(st.write_allowed(os.path.join(link_dir, "escape.json"), cwd))

            with self.assertRaises(PermissionError):
                st.atomic_write_json(os.path.join(link_dir, "bad.json"), {"x": 1}, cwd=cwd)
            self.assertEqual(os.listdir(cwd), [])

    def test_state_home_resolution_priority_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.path.join(tmp, "proj")
            custom = os.path.join(tmp, "custom-home")
            xdg = os.path.join(tmp, "xdg-state")
            os.makedirs(cwd)

            with mock.patch.dict(
                os.environ,
                {"HARNESSBELL_HOME": custom, "XDG_STATE_HOME": xdg},
                clear=False,
            ):
                self.assertEqual(st.state_home(cwd), st.real(custom))

            # HARNESSBELL_HOME inside cwd must warn and fall back to XDG_STATE_HOME
            warnings: list[str] = []
            inside = os.path.join(cwd, ".state")
            with mock.patch.dict(
                os.environ,
                {"HARNESSBELL_HOME": inside, "XDG_STATE_HOME": xdg},
                clear=False,
            ):
                resolved = st.state_home(cwd, warn=warnings.append)
                self.assertEqual(resolved, st.real(os.path.join(xdg, "harnessbell")))
                self.assertTrue(warnings)

            # Relative HARNESSBELL_HOME falls back too
            warnings2: list[str] = []
            with mock.patch.dict(
                os.environ,
                {"HARNESSBELL_HOME": "relative/path", "XDG_STATE_HOME": ""},
                clear=False,
            ):
                resolved2 = st.state_home(cwd, warn=warnings2.append)
                self.assertTrue(resolved2.endswith(os.path.join(".local", "state", "harnessbell")))
                self.assertTrue(warnings2)

    def test_atomic_json_and_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.path.join(tmp, "repo")
            out = os.path.join(tmp, "state")
            os.makedirs(cwd)
            os.makedirs(out)

            target = os.path.join(out, "run.json")
            st.atomic_write_json(target, {"a": 1, "b": "ok"}, compact=True, cwd=cwd)
            with open(target, "r", encoding="utf-8") as f:
                raw = f.read()
            self.assertEqual(raw.count("\n"), 1)
            self.assertEqual(json.loads(raw), {"a": 1, "b": "ok"})

            jpath = os.path.join(out, "events.jsonl")
            st.append_jsonl(jpath, {"e": 1}, cwd=cwd)
            st.append_jsonl(jpath, {"e": 2}, cwd=cwd)
            with open(jpath, "r", encoding="utf-8") as f:
                lines = [json.loads(line) for line in f]
            self.assertEqual(lines, [{"e": 1}, {"e": 2}])

    def test_verify_terminal_status(self) -> None:
        # Generic "permission denied" on exit 0 must NOT trigger false-positive blocked
        status, reason = st.verify_terminal_status(
            "done", 0, output_summary="warning: /etc/foo permission denied in test fixture"
        )
        self.assertEqual(status, "done")
        self.assertIsNone(reason)

        # Explicit approval phrase triggers blocked
        status2, reason2 = st.verify_terminal_status(
            "done", 0, output_summary="Agent paused: waiting for approval from user"
        )
        self.assertEqual(status2, "blocked")
        self.assertIn("waiting for approval", reason2 or "")

        # --no-blocked-scan disables heuristic but preserves hook_status="blocked"
        status3, _ = st.verify_terminal_status(
            "done", 0, output_summary="waiting for approval", no_blocked_scan=True
        )
        self.assertEqual(status3, "done")
        status4, _ = st.verify_terminal_status(
            "done", 0, hook_status="blocked", no_blocked_scan=True
        )
        self.assertEqual(status4, "blocked")

        # HARNESSBELL_BLOCKED_PATTERNS=off disables heuristic; custom substring works
        with mock.patch.dict(os.environ, {"HARNESSBELL_BLOCKED_PATTERNS": "off"}):
            s_off, _ = st.verify_terminal_status("done", 0, output_summary="approval required")
            self.assertEqual(s_off, "done")
        with mock.patch.dict(os.environ, {"HARNESSBELL_BLOCKED_PATTERNS": "manual intervention"}):
            s_custom, _ = st.verify_terminal_status("done", 0, output_summary="Needs Manual Intervention")
            self.assertEqual(s_custom, "blocked")


if __name__ == "__main__":
    unittest.main()
