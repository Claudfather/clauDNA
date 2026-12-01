"""checkout-editor's frontmatter is the contract its callers rely on.

The agent makes the bounded edits its caller names in the caller's own
checkout and runs nothing. Its tools are the five file tools and no others: a
shell, or any further tool, would let it run what it edits. It keeps no
memory, so each call works from its own brief and nothing read in one
checkout carries into the next call. It declares no isolation, so its edits
land in the caller's checkout, not in a copy.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from skill_frontmatter import parse_frontmatter  # noqa: E402

AGENT = REPO_ROOT / "agents" / "checkout-editor.md"
FILE_TOOLS = ["Edit", "Glob", "Grep", "Read", "Write"]


def _frontmatter() -> dict:
    parsed = parse_frontmatter(AGENT)
    assert parsed is not None, f"{AGENT.name} has no frontmatter"
    return parsed[0]


def test_its_tools_are_the_five_file_tools_and_no_others():
    tools = _frontmatter().get("tools")
    assert isinstance(tools, list)
    assert sorted(tools) == FILE_TOOLS


def test_it_runs_on_sonnet():
    assert _frontmatter().get("model") == "sonnet"


def test_it_keeps_no_memory():
    assert _frontmatter().get("memory") == "none"


def test_it_edits_in_place_with_no_isolation():
    assert "isolation" not in _frontmatter()
