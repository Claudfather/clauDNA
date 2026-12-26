"""`omitClaudeMd: true` starts an agent without the caller's CLAUDE.md files.

A reviewer carries it. The field is a boolean, and Codex's form of a reviewer is
the file's body, so the field does not reach it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import portable_skills  # noqa: E402
from skill_checks import parse_frontmatter  # noqa: E402

_spec = importlib.util.spec_from_file_location("validate_agents", REPO_ROOT / "scripts" / "validate-agents.py")
validate_agents = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate_agents)

WITHOUT_CLAUDE_MD = ["spec-reviewer"]


def write_agent(tmp_path: Path, value: str) -> Path:
    path = tmp_path / "sample-agent.md"
    path.write_text(
        '---\nname: sample-agent\ndescription: "A sample agent used by this test only."\n'
        f"omitClaudeMd: {value}\n---\n\n# Sample\n\n" + "Read what you are given and report it. " * 8 + "\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("value", ["true", "false"])
def test_validator_accepts_true_and_false(tmp_path, value):
    assert validate_agents.validate_agent(write_agent(tmp_path, value)) == []


@pytest.mark.parametrize("value", ['"true"', "1", "", "[true]"])
def test_validator_rejects_any_other_value(tmp_path, value):
    errors = validate_agents.validate_agent(write_agent(tmp_path, value))
    assert len(errors) == 1 and errors[0].startswith("omitClaudeMd must be true or false")


def test_only_the_reviewers_named_here_start_without_claude_md():
    lean = [
        path.stem
        for path in sorted((REPO_ROOT / "agents").glob("*.md"))
        if parse_frontmatter(path)[0].get("omitClaudeMd") is True
    ]
    assert lean == WITHOUT_CLAUDE_MD


def test_the_spec_reviewer_runs_no_commands():
    meta = parse_frontmatter(REPO_ROOT / "agents" / "spec-reviewer.md")[0]
    assert meta["tools"] == ["Read", "Grep", "Glob"]
    assert "Runs no commands: give it a diff file, that revision on disk." in meta["description"]


def test_the_spec_reviewer_stops_without_its_inputs():
    body = (REPO_ROOT / "agents" / "spec-reviewer.md").read_text().split("## Procedure", 1)[1]
    assert "If the requirements or the diff are missing, say so and stop." in body.split("## Report Format", 1)[0]


@pytest.mark.parametrize("name", sorted(portable_skills.REVIEWER_SOURCES))
def test_codex_form_of_a_reviewer_is_its_body_without_the_field(name):
    data = (REPO_ROOT / "agents" / f"{name}.md").read_bytes()
    body = portable_skills.reviewer_body(name, data).decode()
    assert "omitClaudeMd" not in body
    assert data.decode().endswith(body)
