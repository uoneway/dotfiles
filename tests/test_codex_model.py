import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "config/bin/codex-model"

CATALOG = {
    "models": [
        {"slug": "gpt-6.3-astra", "visibility": "list"},
        {"slug": "gpt-6.2-astra", "visibility": "list"},
        {"slug": "gpt-6.3-sol", "visibility": "hide"},
        {"slug": "gpt-6.2-sol", "visibility": "list"},
        {"slug": "gpt-6.10-sol-preview", "visibility": "list"},
        {"slug": "gpt-5.6-luna", "visibility": "list"},
        {"slug": "gpt-6-luna", "visibility": "list"},
        {"slug": "codex-auto-review", "visibility": "hide"},
    ]
}


class CodexModelTest(unittest.TestCase):
    def run_with_catalog(self, family, catalog_text, exit_code=0):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "codex"
            (Path(tmp) / "catalog.json").write_text(catalog_text)
            fake.write_text(f'#!/bin/sh\ncat "{tmp}/catalog.json"\nexit {exit_code}\n')
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            env = dict(os.environ, PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}")
            return subprocess.run(
                [sys.executable, str(SCRIPT), family], capture_output=True, text=True, env=env
            )

    def test_picks_the_highest_selectable_version_of_the_family(self):
        text = json.dumps(CATALOG)
        self.assertEqual(self.run_with_catalog("astra", text).stdout.strip(), "gpt-6.3-astra")
        # gpt-6.3-sol is hidden and gpt-6.10-sol-preview is another family.
        self.assertEqual(self.run_with_catalog("sol", text).stdout.strip(), "gpt-6.2-sol")
        # 6 is newer than 5.6 even though it has fewer parts.
        self.assertEqual(self.run_with_catalog("luna", text).stdout.strip(), "gpt-6-luna")

    def test_fails_without_output_when_nothing_matches_or_the_catalog_is_unreadable(self):
        for family, text, code in (("terra", json.dumps(CATALOG), 0), ("sol", "not json", 0), ("sol", "{}", 1)):
            result = self.run_with_catalog(family, text, code)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertIn("codex-model:", result.stderr)


if __name__ == "__main__":
    unittest.main()
