"""Checks a release before anything is published, and prints its notes. Used by .github/workflows/release.yml.

  python .github/scripts/release.py check [TAG]    prints version=X.Y.Z, or the problems; with a tag, it must be vX.Y.Z
  python .github/scripts/release.py notes VERSION  prints that version's section of CHANGELOG.md
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def versions(root=ROOT):
    init = (root / "legion_of_agents" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'^__version__ = "([^"]+)"', init, re.M)
    package = json.loads((root / "vscode" / "package.json").read_text(encoding="utf-8"))
    return (found.group(1) if found else None), package.get("version")


def changelog_section(version, root=ROOT):
    """(heading text after the version, body) for '## VERSION ...', or None."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## {re.escape(version)}(?![\w.])([^\n]*)\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return (found.group(1).strip(), found.group(2).strip()) if found else None


def check(tag=None, root=ROOT):
    """(version, problems). With a tag, also what must be true before publishing."""
    python_version, extension_version = versions(root)
    if not python_version:
        return None, ["legion_of_agents/__init__.py has no __version__"]
    problems = []
    if not re.fullmatch(r"\d+\.\d+\.\d+", python_version):
        problems.append(f"the version {python_version!r} is not of the form 1.2.3")
    if extension_version != python_version:
        problems.append(f"the Python package is {python_version} but the VS Code extension "
                        f"(vscode/package.json) is {extension_version}")
    section = changelog_section(python_version, root)
    if not section:
        problems.append(f"CHANGELOG.md has no '## {python_version}' section")
    if tag:
        if tag != f"v{python_version}":
            problems.append(f"the tag {tag} does not match the version {python_version}; it should be v{python_version}")
        if section and "not released" in section[0]:
            problems.append(f"CHANGELOG.md still says {python_version} is not released; put the date in its heading")
    return python_version, problems


def main(argv):
    if len(argv) >= 1 and argv[0] == "check":
        version, problems = check(argv[1] if len(argv) > 1 else None)
        for p in problems:
            print(f"::error::{p}", file=sys.stderr)
        if problems:
            return 1
        print(f"version={version}")
        return 0
    if len(argv) == 2 and argv[0] == "notes":
        section = changelog_section(argv[1])
        if not section:
            print(f"::error::CHANGELOG.md has no '## {argv[1]}' section", file=sys.stderr)
            return 1
        print(section[1])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
