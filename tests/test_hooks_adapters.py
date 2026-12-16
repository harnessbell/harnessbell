"""Unit tests for the 5 CLI hook adapters and `_hook` fast path."""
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

from harnessbell import hooks
from harnessbell import state as st


class TestHooksAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.path.join(self.tmp.name, "repo")
        self.home = os.path.join(self.tmp.name, "state-home")
        os.makedirs(self.cwd)
        os.makedirs(self.home)
        self.rec_dir = st.record_dir(self.cwd, home=self.home)
        os.makedirs(self.rec_dir, exist_ok=True)
        self.state_file = os.path.join(self.rec_dir, "run-hook-1.json")
        st.atomic_write_json(
            self.state_file,
            {"schema": 1, "run_id": "run-hook-1", "status": "running", "cwd": st.real(self.cwd)},
            cwd=self.cwd,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fast_exit_when_inactive_and_empty_json_for_gemini_agy(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.pop("HARNESSBELL_ACTIVE", None)
        env["PYTHONPATH"] = repo_src

        for source, expected_stdout in (
            ("claude", ""),
            ("codex", ""),
            ("cursor", ""),
            ("gemini", "{}\n"),
            ("agy", "{}\n"),
        ):
            t0 = time.monotonic()
            proc = subprocess.run(
                [sys.executable, "-m", "harnessbell", "_hook", "--source", source],
                input='{"hook_event_name": "Stop"}',
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            elapsed = time.monotonic() - t0
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, expected_stdout)
            self.assertLess(elapsed, 1.0)

        # Ensure state file remained untouched
        self.assertEqual(st.read_json(self.state_file).get("hook_status"), None)

    def test_claude_adapter_events_and_transcript_fallback(self) -> None:
        transcript = os.path.join(self.tmp.name, "claude.jsonl")
        with open(transcript, "w", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "type": "assistant",
                        "message": {"content": [{"type": "text", "text": "Implemented feature X."}]},
                    }
                )
                + "\n"
            )
        adapter = hooks.ADAPTERS["claude"]
        self.assertEqual(
            adapter.parse({"hook_event_name": "Stop", "session_id": "s1", "transcript_path": transcript}),
            ("Stop", "stopped", "Implemented feature X.", "s1"),
        )
        self.assertEqual(
            adapter.parse({"hook_event_name": "Notification", "message": "Waiting for approval", "session_id": "s1"}),
            ("Notification", "blocked", "Waiting for approval", "s1"),
        )
        self.assertEqual(
            adapter.parse({"hook_event_name": "SessionEnd", "reason": "logout", "session_id": "s1"}),
            ("SessionEnd", "ended", "session ended: logout", "s1"),
        )

    def test_codex_gemini_cursor_and_agy_adapters(self) -> None:
        codex = hooks.ADAPTERS["codex"]
        self.assertEqual(
            codex.parse(
                {
                    "type": "agent-turn-complete",
                    "thread-id": "th-9",
                    "last-assistant-message": "All tests pass",
                }
            ),
            ("agent-turn-complete", "stopped", "All tests pass", "th-9"),
        )
        self.assertIsNone(codex.parse({"type": "other-event"}))

        gemini = hooks.ADAPTERS["gemini"]
        self.assertEqual(
            gemini.parse(
                {
                    "hookEventName": "AfterAgent",
                    "sessionId": "g-1",
                    "promptResponse": "Gemini completed",
                    "unknownFutureField": 123,
                }
            ),
            ("AfterAgent", "stopped", "Gemini completed", "g-1"),
        )
        self.assertEqual(
            gemini.parse({"hook_event_name": "SessionEnd", "session_id": "g-1", "reason": "done"}),
            ("SessionEnd", "ended", "session ended: done", "g-1"),
        )

        cursor = hooks.ADAPTERS["cursor"]
        self.assertEqual(
            cursor.parse(
                {
                    "hook_event_name": "stop",
                    "conversation_id": "c-1",
                    "status": "completed",
                    "extraField": {"a": 1},
                }
            ),
            ("stop", "stopped", "completed", "c-1"),
        )

        agy_transcript = os.path.join(self.tmp.name, "agy.jsonl")
        with open(agy_transcript, "w", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "Built package",
                    }
                )
                + "\n"
            )
        agy = hooks.ADAPTERS["agy"]
        self.assertIsNone(agy.parse({"hookEventName": "Stop", "isSubagent": True}))
        self.assertIsNone(agy.parse({"hookEventName": "Stop", "parentConversationId": "parent-1"}))
        self.assertIsNone(agy.parse({"hookEventName": "Stop", "agentType": "subagent"}))
        self.assertEqual(
            agy.parse(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "terminationReason": "DONE",
                    "transcriptPath": agy_transcript,
                }
            ),
            ("Stop", "stopped", "[DONE] Built package", "conv-1"),
        )

    def test_active_hook_execution_dedupe_and_malformed_json(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": repo_src,
            "HARNESSBELL_ACTIVE": "1",
            "HARNESSBELL_RUN_ID": "run-hook-1",
            "HARNESSBELL_STATE_FILE": self.state_file,
            "HARNESSBELL_PROJECT_DIR": st.real(self.cwd),
            "HARNESSBELL_RECORD_DIR": self.rec_dir,
        })

        # Malformed stdin still exits 0
        bad = subprocess.run(
            [sys.executable, "-m", "harnessbell", "_hook", "--source", "claude"],
            input="{not-json",
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(bad.returncode, 0)

        # Valid Notification -> sets blocked
        ok1 = subprocess.run(
            [sys.executable, "-m", "harnessbell", "_hook", "--source", "claude"],
            input=json.dumps({"hook_event_name": "Notification", "message": "Approval needed", "session_id": "s9"}),
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(ok1.returncode, 0)
        data = st.read_json(self.state_file)
        self.assertEqual(data["status"], "blocked")
        self.assertEqual(data["hook_status"], "blocked")

        # Immediate duplicate event within 5s window is deduped
        ok2 = subprocess.run(
            [sys.executable, "-m", "harnessbell", "_hook", "--source", "claude"],
            input=json.dumps({"hook_event_name": "Notification", "message": "Second message", "session_id": "s9"}),
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(ok2.returncode, 0)
        data2 = st.read_json(self.state_file)
        self.assertEqual(data2["summary"], "Approval needed")

        # Codex argv payload works too
        ok_codex = subprocess.run(
            [
                sys.executable,
                "-m",
                "harnessbell",
                "_hook",
                "--source",
                "codex",
                json.dumps({"type": "agent-turn-complete", "thread-id": "t1", "last-assistant-message": "Done"}),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(ok_codex.returncode, 0)
        self.assertEqual(st.read_json(self.state_file)["last_hook_event"], "agent-turn-complete")

    def test_active_gemini_and_agy_emit_single_empty_json(self) -> None:
        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": repo_src,
            "HARNESSBELL_ACTIVE": "1",
            "HARNESSBELL_RUN_ID": "run-hook-1",
            "HARNESSBELL_STATE_FILE": self.state_file,
            "HARNESSBELL_PROJECT_DIR": st.real(self.cwd),
            "HARNESSBELL_RECORD_DIR": self.rec_dir,
        })

        gem = subprocess.run(
            [sys.executable, "-m", "harnessbell", "_hook", "--source", "gemini"],
            input=json.dumps({"hookEventName": "AfterAgent", "sessionId": "g-9", "promptResponse": "All done"}),
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(gem.returncode, 0)
        self.assertEqual(gem.stdout, "{}\n")
        self.assertEqual(json.loads(gem.stdout), {})
        self.assertEqual(st.read_json(self.state_file)["last_hook_event"], "AfterAgent")

        agy_proc = subprocess.run(
            [sys.executable, "-m", "harnessbell", "_hook", "--source", "agy"],
            input=json.dumps({"hookEventName": "Stop", "conversationId": "c-9", "terminationReason": "DONE"}),
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(agy_proc.returncode, 0)
        self.assertEqual(agy_proc.stdout, "{}\n")
        self.assertEqual(json.loads(agy_proc.stdout), {})
        self.assertEqual(st.read_json(self.state_file)["last_hook_event"], "Stop")

    def test_agy_ignores_empty_and_malformed_json_without_overwriting_blocked(self) -> None:
        agy = hooks.ADAPTERS["agy"]
        self.assertIsNone(agy.parse({}))
        self.assertIsNone(agy.parse({"unrelated": 1}))

        with st.state_lock(self.state_file, cwd=self.cwd):
            cur = st.read_json(self.state_file)
            cur["status"] = "blocked"
            cur["hook_status"] = "blocked"
            st.atomic_write_json(self.state_file, cur, cwd=self.cwd)

        repo_src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": repo_src,
            "HARNESSBELL_ACTIVE": "1",
            "HARNESSBELL_RUN_ID": "run-hook-1",
            "HARNESSBELL_STATE_FILE": self.state_file,
            "HARNESSBELL_PROJECT_DIR": st.real(self.cwd),
            "HARNESSBELL_RECORD_DIR": self.rec_dir,
        })

        for bad_input in ("{not-json", ""):
            proc = subprocess.run(
                [sys.executable, "-m", "harnessbell", "_hook", "--source", "agy"],
                input=bad_input,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, "{}\n")

        after = st.read_json(self.state_file)
        self.assertEqual(after["status"], "blocked")
        self.assertEqual(after["hook_status"], "blocked")


if __name__ == "__main__":
    unittest.main()
