"""Unit tests for harnessbell.installer."""
from __future__ import annotations

import glob
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell import installer


class TestInstaller(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_empty_home_autodetect_no_crash(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            res = installer.apply_hooks("install", home=self.home, base_cmd=["harnessbell"])
        self.assertEqual(res["targets"], [])
        self.assertEqual(res["results"], [])

    def test_dry_run_makes_no_writes_or_backups(self) -> None:
        claude_cfg = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(claude_cfg))
        original = json.dumps({"model": "sonnet"}, indent=2) + "\n"
        with open(claude_cfg, "w", encoding="utf-8") as f:
            f.write(original)

        res = installer.apply_hooks(
            "install",
            target_csv="claude",
            dry_run=True,
            home=self.home,
            base_cmd=["harnessbell"],
        )
        self.assertEqual(res["results"][0]["action"], "dry_run")
        self.assertTrue(res["results"][0]["changed"])
        with open(claude_cfg, encoding="utf-8") as f:
            self.assertEqual(f.read(), original)
        self.assertEqual(glob.glob(f"{claude_cfg}.harnessbell-bak-*"), [])

    def test_all_five_targets_install_idempotent_backup_and_uninstall_roundtrip(self) -> None:
        initial = {
            os.path.join(self.home, ".claude", "settings.json"): json.dumps(
                {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo existing"}]}]}},
                indent=2,
            ) + "\n",
            os.path.join(self.home, ".codex", "config.toml"): 'model = "gpt-5"\n\n[projects]\ntrust = true\n',
            os.path.join(self.home, ".gemini", "settings.json"): json.dumps({"theme": "dark"}, indent=2) + "\n",
            os.path.join(self.home, ".cursor", "hooks.json"): json.dumps(
                {"version": 1, "hooks": {"beforeShellExecution": [{"command": "echo check"}]}},
                indent=2,
            ) + "\n",
            os.path.join(self.home, ".gemini", "config", "hooks.json"): json.dumps(
                {"custom": {"Stop": []}},
                indent=2,
            ) + "\n",
        }
        for path, content in initial.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

        # Install all 5
        res = installer.apply_hooks(
            "install",
            target_csv="claude,codex,gemini,cursor,agy",
            home=self.home,
            base_cmd=["/usr/local/bin/harnessbell"],
        )
        self.assertTrue(all(r["changed"] for r in res["results"]))
        for path in initial:
            self.assertTrue(glob.glob(f"{path}.harnessbell-bak-*"), f"missing backup for {path}")

        # Status reports all 5 installed
        rows = {r["target"]: r for r in installer.hooks_status(home=self.home)}
        for t in installer.TARGETS:
            self.assertTrue(rows[t]["installed"], f"expected {t} installed")

        # Second install is idempotent no-op
        res2 = installer.apply_hooks(
            "install",
            target_csv="claude,codex,gemini,cursor,agy",
            home=self.home,
            base_cmd=["/usr/local/bin/harnessbell"],
        )
        self.assertTrue(all(not r["changed"] and r["action"] == "noop" for r in res2["results"]))

        # Uninstall restores exact original data
        res3 = installer.apply_hooks(
            "uninstall",
            target_csv="claude,codex,gemini,cursor,agy",
            home=self.home,
            base_cmd=["/usr/local/bin/harnessbell"],
        )
        self.assertTrue(all(r["changed"] for r in res3["results"]))
        for path, orig_content in initial.items():
            with open(path, encoding="utf-8") as f:
                after = f.read()
            if path.endswith(".json"):
                self.assertEqual(json.loads(after), json.loads(orig_content))
            else:
                self.assertEqual(after, orig_content)

    def test_codex_custom_notify_never_overwritten(self) -> None:
        codex_cfg = os.path.join(self.home, ".codex", "config.toml")
        os.makedirs(os.path.dirname(codex_cfg))
        original = 'notify = ["/usr/local/bin/my-custom-notifier"]\nmodel = "o3"\n'
        with open(codex_cfg, "w", encoding="utf-8") as f:
            f.write(original)

        res = installer.apply_hooks(
            "install",
            target_csv="codex",
            home=self.home,
            base_cmd=["harnessbell"],
        )
        item = res["results"][0]
        self.assertEqual(item["action"], "manual_snippet_needed")
        self.assertFalse(item["changed"])
        self.assertIn("exec /path/to/your-existing-notifier", item["snippet"])
        with open(codex_cfg, encoding="utf-8") as f:
            self.assertEqual(f.read(), original)

        rows = {r["target"]: r for r in installer.hooks_status(home=self.home)}
        self.assertEqual(rows["codex"]["status"], "manual_snippet_needed")

    def test_strip_does_not_mutate_unrelated_empty_hooks_or_cursor_version(self) -> None:
        claude_cfg = os.path.join(self.home, ".claude", "settings.json")
        gemini_cfg = os.path.join(self.home, ".gemini", "settings.json")
        cursor_cfg = os.path.join(self.home, ".cursor", "hooks.json")
        configs = {
            claude_cfg: json.dumps({"model": "opus", "hooks": {}}, indent=2) + "\n",
            gemini_cfg: json.dumps({"hooks": {"AfterAgent": []}}, indent=2) + "\n",
            cursor_cfg: json.dumps({"version": 1}, indent=2) + "\n",
        }
        for path, raw in configs.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(raw)

        rows = {r["target"]: r for r in installer.hooks_status(home=self.home)}
        for t in ("claude", "gemini", "cursor"):
            self.assertFalse(rows[t]["installed"], f"false positive installed for {t}")
            self.assertEqual(rows[t]["status"], "not_installed")

        unres = installer.apply_hooks(
            "uninstall",
            target_csv="claude,gemini,cursor",
            home=self.home,
            base_cmd=["harnessbell"],
        )
        self.assertTrue(all(not r["changed"] and r["action"] == "noop" for r in unres["results"]))
        for path, raw in configs.items():
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), raw)

        # Install + uninstall round-trip still succeeds cleanly on these configs
        ins = installer.apply_hooks(
            "install",
            target_csv="claude,gemini,cursor",
            home=self.home,
            base_cmd=["harnessbell"],
        )
        self.assertTrue(all(r["changed"] for r in ins["results"]))

    def test_codex_without_trailing_newline_install_and_uninstall(self) -> None:
        codex_cfg = os.path.join(self.home, ".codex", "config.toml")
        os.makedirs(os.path.dirname(codex_cfg))
        with open(codex_cfg, "w", encoding="utf-8") as f:
            f.write('model = "o3"')

        ins = installer.apply_hooks(
            "install",
            target_csv="codex",
            home=self.home,
            base_cmd=["harnessbell"],
        )
        self.assertEqual(ins["results"][0]["action"], "install")
        self.assertTrue(ins["results"][0]["changed"])

        unres = installer.apply_hooks(
            "uninstall",
            target_csv="codex",
            home=self.home,
            base_cmd=["harnessbell"],
        )
        self.assertEqual(unres["results"][0]["action"], "uninstall")
        with open(codex_cfg, encoding="utf-8") as f:
            self.assertEqual(f.read().rstrip("\n"), 'model = "o3"')


if __name__ == "__main__":
    unittest.main()
