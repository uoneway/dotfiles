import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(".claude/skills/setup/scripts")


class ManifestSkillsTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.home = root / "home"
        self.home.mkdir()
        self.repo = root / "upstream"
        self.git("init", "-q", "-b", "upstream-default", str(self.repo), cwd=root)
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.framework = root / "dotfiles"
        scripts = self.framework / SCRIPTS
        scripts.mkdir(parents=True)
        for name in ("install-manifest-skills.sh", "install-manifest-skills.py"):
            shutil.copy2(ROOT / SCRIPTS / name, scripts / name)
        self.manifest = self.framework / "config/ai/skills-manifest.toml"
        self.manifest.parent.mkdir(parents=True)
        self.agents = self.home / ".agents"
        self.installed = self.agents / "skills"
        self.claude = self.home / ".claude/skills"

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True)

    def declare(self, names):
        self.manifest.write_text(
            f'[skills.test]\nsource = "example/skills"\nskills = "{names}"\n'
            'agents = "codex,claude-code"\n'
        )

    def publish(self, text):
        for name in ("one", "two"):
            folder = self.repo / "skills/category" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "SKILL.md").write_text(text)
            (folder / "example.md").write_text(f"Reference for {name}")
        self.git("add", "skills")
        self.git("commit", "-qm", text)

    def apply(self, source=None, status=0):
        env = {
            **os.environ,
            "HOME": str(self.home),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{source or self.repo}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/example/skills.git",
        }
        result = subprocess.run(
            ["bash", self.framework / SCRIPTS / "install-manifest-skills.sh"],
            env=env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_migrates_legacy_install_updates_and_prunes(self):
        old = self.installed / "one"
        old.mkdir(parents=True)
        (old / "SKILL.md").write_text("legacy")
        self.claude.mkdir(parents=True)
        (self.claude / "one").symlink_to("../../.agents/skills/one")
        (self.agents / ".skill-lock.json").write_text(json.dumps({
            "skills": {"one": {"source": "example/skills"}},
        }))
        self.declare("one,two")
        self.publish("first")
        self.apply()
        self.assertEqual((self.claude / "one/SKILL.md").read_text(), "first")
        self.assertEqual((self.installed / "two/example.md").read_text(), "Reference for two")
        self.publish("second")
        self.declare("one")
        self.apply()
        self.assertEqual((self.claude / "one/SKILL.md").read_text(), "second")
        self.assertFalse((self.installed / "two").exists())
        self.assertFalse((self.claude / "two").is_symlink())

    def test_failed_fetch_or_incomplete_source_keeps_installed_version(self):
        self.publish("first")
        self.declare("one")
        self.apply()
        self.assertIn("GitHub fetch failed", self.apply(source=self.repo / "missing"))
        self.publish("second")
        self.declare("one,missing")
        self.assertIn("for 'missing'", self.apply(status=1))
        self.assertEqual((self.claude / "one/SKILL.md").read_text(), "first")

    def test_unrelated_skill_is_preserved(self):
        self.publish("first")
        self.declare("one")
        folder = self.installed / "one"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("local")
        self.assertIn("already exists", self.apply(status=1))
        self.assertEqual((folder / "SKILL.md").read_text(), "local")
