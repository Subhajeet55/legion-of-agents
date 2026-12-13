"""The release check in .github/scripts/release.py, which runs before anything is published."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (a throwaway home and key store for these tests too)
REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release", REPO / ".github" / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "legion_of_agents").mkdir()
        (self.root / "vscode").mkdir()
        self.write("1.2.3", "1.2.3", "# Changelog\n\n## 1.2.3 (2026-12-13)\n\n- Things.\n\n## 1.2.2 (2026-11-01)\n\n- Older.\n")

    def write(self, python_version, extension_version, changelog):
        (self.root / "legion_of_agents" / "__init__.py").write_text(f'"""x"""\n__version__ = "{python_version}"\n')
        (self.root / "vscode" / "package.json").write_text(json.dumps({"name": "x", "version": extension_version}))
        (self.root / "CHANGELOG.md").write_text(changelog)

    def test_this_repository_is_consistent(self):
        version, problems = release.check()
        self.assertEqual(problems, [])
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_a_matching_tag_passes_and_notes_are_that_section_only(self):
        self.assertEqual(release.check("v1.2.3", self.root), ("1.2.3", []))
        self.assertEqual(release.changelog_section("1.2.3", self.root), ("(2026-12-13)", "- Things."))
        self.assertIsNone(release.changelog_section("1.2", self.root))

    def test_what_stops_a_release(self):
        _, problems = release.check("v1.2.4", self.root)
        self.assertTrue(any("should be v1.2.3" in p for p in problems))
        self.write("1.2.3", "1.2.0", "## 1.2.3 (not released yet)\n\n- Things.\n")
        _, problems = release.check("v1.2.3", self.root)
        self.assertTrue(any("VS Code extension" in p for p in problems))
        self.assertTrue(any("not released" in p for p in problems))
        _, problems = release.check(None, self.root)
        self.assertFalse(any("not released" in p for p in problems))  # a dry run may come before the date
        self.write("1.3.0", "1.3.0", "## 1.2.3\n")
        self.assertTrue(any("no '## 1.3.0' section" in p for p in release.check(None, self.root)[1]))


if __name__ == "__main__":
    unittest.main()
