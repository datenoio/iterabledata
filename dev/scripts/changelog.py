#!/usr/bin/env python3
"""Check changelog fragments and collect them into CHANGELOG.md.

Pull requests add a file ``changelog.d/<name>.<category>.md`` instead of editing
``CHANGELOG.md``. All pull requests used to change the same lines there, so each
merge put the others in conflict and made them run CI again.

Usage:
    python dev/scripts/changelog.py check    # validate the fragments (CI)
    python dev/scripts/changelog.py collect  # move them to [Unreleased], before a release
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ("added", "changed", "deprecated", "removed", "fixed", "security")
UNRELEASED = "## [Unreleased]\n"
_NAME_RE = re.compile(rf"[A-Za-z0-9_-]+\.({'|'.join(CATEGORIES)})\.md")


def find_fragments(directory: Path) -> list[Path]:
    """Return every file in the fragment directory except its README."""
    return sorted(path for path in directory.glob("*") if path.name != "README.md" and not path.name.startswith("."))


def check(fragments: list[Path]) -> list[str]:
    """Return one message for each invalid fragment."""
    errors = []
    for path in fragments:
        if not _NAME_RE.fullmatch(path.name):
            errors.append(f"{path.name}: expected <name>.<category>.md with a category of {', '.join(CATEGORIES)}")
        elif not path.read_text(encoding="utf-8").startswith("- "):
            errors.append(f"{path.name}: must be a Markdown list, so the first line starts with '- '")
    return errors


def collect(changelog: str, fragments: list[Path]) -> str:
    """Return the changelog with the fragments added to its [Unreleased] section."""
    head, marker, rest = changelog.partition(UNRELEASED)
    if not marker:
        raise ValueError(f"CHANGELOG.md has no '{UNRELEASED.strip()}' section")
    following = re.search(r"^## \[", rest, flags=re.MULTILINE)
    end = following.start() if following else len(rest)
    intro, *parts = re.split(r"^### (.+)\n", rest[:end], flags=re.MULTILINE)
    sections = {name: body.strip("\n") for name, body in zip(parts[::2], parts[1::2], strict=True)}
    for path in fragments:
        name = path.name.split(".")[1].capitalize()
        text = path.read_text(encoding="utf-8").strip("\n")
        sections[name] = f"{sections[name]}\n{text}" if sections.get(name) else text

    def position(name: str) -> int:
        return CATEGORIES.index(name.lower()) if name.lower() in CATEGORIES else len(CATEGORIES)

    blocks = [intro.strip("\n")] if intro.strip() else []
    blocks += [f"### {name}\n\n{sections[name]}" for name in sorted(sections, key=position)]
    return head + marker + "\n" + "".join(f"{block}\n\n" for block in blocks) + rest[end:]


def main(argv: list[str]) -> int:
    """Run the requested command."""
    if argv not in (["check"], ["collect"]):
        print(__doc__, file=sys.stderr)
        return 2
    fragments = find_fragments(ROOT / "changelog.d")
    errors = check(fragments)
    for error in errors:
        print(f"ERROR: changelog.d/{error}", file=sys.stderr)
    if errors:
        return 1
    if argv == ["collect"] and fragments:
        path = ROOT / "CHANGELOG.md"
        path.write_text(collect(path.read_text(encoding="utf-8"), fragments), encoding="utf-8")
        for fragment in fragments:
            fragment.unlink()
    print(f"{len(fragments)} changelog fragment(s) {'collected' if argv == ['collect'] else 'valid'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
