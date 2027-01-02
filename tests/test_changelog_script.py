"""Tests for dev/scripts/changelog.py, which merges changelog fragments."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "dev" / "scripts" / "changelog.py"
_spec = importlib.util.spec_from_file_location("changelog_script", SCRIPT)
changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changelog)

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Old addition.

### Fixed

- Old fix.

## [1.0.0] - 2026-01-01

### Fixed

- Released fix.
"""


@pytest.fixture
def fragments(tmp_path):
    (tmp_path / "README.md").write_text("# Not a fragment\n", encoding="utf-8")
    (tmp_path / "a.fixed.md").write_text("- New fix.\n  - Detail.\n", encoding="utf-8")
    (tmp_path / "b.changed.md").write_text("- New change.\n", encoding="utf-8")
    return changelog.find_fragments(tmp_path)


def test_collect_adds_to_unreleased_only(fragments):
    assert changelog.check(fragments) == []
    assert changelog.collect(CHANGELOG, fragments) == CHANGELOG.replace(
        "### Fixed\n\n- Old fix.\n",
        "### Changed\n\n- New change.\n\n### Fixed\n\n- Old fix.\n- New fix.\n  - Detail.\n",
    )


def test_collect_without_fragments_keeps_the_text():
    assert changelog.collect(CHANGELOG, []) == CHANGELOG


def test_collect_into_empty_unreleased(fragments):
    text = "# Changelog\n\n## [Unreleased]\n\n## [1.0.0]\n"
    expected = "### Changed\n\n- New change.\n\n### Fixed\n\n- New fix.\n  - Detail.\n\n## [1.0.0]\n"
    assert changelog.collect(text, fragments) == text.replace("## [1.0.0]\n", expected)


@pytest.mark.parametrize(
    ("name", "text"),
    [("a.fix.md", "- Wrong category.\n"), ("a.md", "- No category.\n"), ("a.fixed.md", "Not a list.\n")],
)
def test_check_rejects_invalid_fragments(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    assert len(changelog.check([path])) == 1
