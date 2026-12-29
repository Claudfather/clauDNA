"""Skill text that sends a file to GitHub runs the redactor on it first (#519)."""

from __future__ import annotations

import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills"

# A gh command that sends a title, body, review or comment from a file.
POSTS = re.compile(
    r"gh (?:issue|pr) (?:create|edit|comment|review)\b[^`]*?--body-file"
    r"|gh api [^`\n]*(?:-F body=@|/comments --input)"
)
CHECK = 'python3 -B "<claudna-root>/scripts/redact.py"'


def test_every_file_with_a_posting_command_has_the_check():
    posting = {
        path.relative_to(SKILLS).as_posix(): text
        for path in SKILLS.rglob("*.md")
        if POSTS.search(text := path.read_text())
    }
    assert {
        "_shared/source-guide.md", "file-github-issue/SKILL.md", "ironclad/SKILL.md", "publish/SKILL.md",
        "review-work/pr.md", "ship/SKILL.md", "worktree/subagent-prompt-template.md",
    } <= set(posting)
    assert [name for name, text in posting.items() if CHECK not in text] == []


def test_the_shared_rule_stops_a_post_when_the_check_cannot_run():
    guide = (SKILLS / "_shared/orchestration-guide.md").read_text()
    rule = guide.split("#### Before text is posted", 1)[1].split("\n---", 1)[0]
    assert "post nothing" in rule and "`--auto`" in rule and "`blocked`" in rule
