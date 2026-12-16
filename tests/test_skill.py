"""Tests for root SKILL.md, embedded skill_doc, `harnessbell skill`, and README For AI Agents."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from harnessbell.skill_doc import SKILL_DOC

REPO_ROOT = os.path.dirname(os.path.dirname(__file__))


class TestSkillAndAgentDocs(unittest.TestCase):
    def test_embedded_skill_doc_matches_root_skill_md(self) -> None:
        skill_path = os.path.join(REPO_ROOT, "SKILL.md")
        with open(skill_path, encoding="utf-8") as f:
            root_skill = f.read()

        self.assertEqual(SKILL_DOC, root_skill)
        self.assertTrue(root_skill.startswith("---\n"))
        self.assertIn("\nname: harnessbell\n", root_skill)
        self.assertIn("\ndescription:", root_skill)

        for required in (
            "uv tool install",
            "pipx",
            "brew install harnessbell/tap/harnessbell",
            "harnessbell hooks install",
            "harnessbell run",
            "harnessbell ps --json",
            "harnessbell recover",
            "exit 2",
            "blocked",
        ):
            self.assertIn(required, root_skill)

    def test_cli_skill_subcommand_and_pyz_from_unrelated_cwd(self) -> None:
        src_dir = os.path.join(REPO_ROOT, "src")
        build_script = os.path.join(REPO_ROOT, "scripts", "build_pyz.py")

        with tempfile.TemporaryDirectory() as tmp:
            unrelated_cwd = os.path.join(tmp, "empty-cwd")
            fake_home = os.path.join(tmp, "home")
            pyz_path = os.path.join(tmp, "harnessbell.pyz")
            os.makedirs(unrelated_cwd)
            os.makedirs(fake_home)

            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": fake_home,
                "PYTHONPATH": src_dir,
            }

            mod_res = subprocess.run(
                [sys.executable, "-m", "harnessbell", "skill"],
                cwd=unrelated_cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(mod_res.returncode, 0, mod_res.stderr)
            self.assertEqual(mod_res.stdout, SKILL_DOC)

            help_res = subprocess.run(
                [sys.executable, "-m", "harnessbell", "skill", "--help"],
                cwd=unrelated_cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(help_res.returncode, 0)
            self.assertIn("harnessbell skill", help_res.stdout)

            bad_res = subprocess.run(
                [sys.executable, "-m", "harnessbell", "skill", "--unknown-option"],
                cwd=unrelated_cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(bad_res.returncode, 2)

            built = subprocess.run(
                [sys.executable, build_script, "--output", pyz_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(built.returncode, 0, built.stderr)

            pyz_env = {"PATH": os.environ.get("PATH", ""), "HOME": fake_home}
            pyz_res = subprocess.run(
                [sys.executable, pyz_path, "skill"],
                cwd=unrelated_cwd,
                env=pyz_env,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(pyz_res.returncode, 0, pyz_res.stderr)
            self.assertEqual(pyz_res.stdout, SKILL_DOC)

    def test_readme_contains_for_ai_agents_instruction(self) -> None:
        readme_path = os.path.join(REPO_ROOT, "README.md")
        with open(readme_path, encoding="utf-8") as f:
            readme = f.read()

        expected_prompt = (
            "Read https://raw.githubusercontent.com/harnessbell/harnessbell/main/SKILL.md "
            "and set up harnessbell for dispatching coding agents."
        )
        self.assertIn("## For AI Agents", readme)
        self.assertIn(expected_prompt, readme)
        self.assertLess(readme.index("## For AI Agents"), readme.index("## Quickstart"))


if __name__ == "__main__":
    unittest.main()
