"""Side cases of four skills stand on pages of their own.

`build`, `investigate-app`, `ship` and `development-retro` load their SKILL.md
on every call. What only some calls need stands on a page beside it, and the
line that names the page says when to read it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"

# The page's size in v0.42.0, and what may come on top of it.
SIZES = {
    "build": (15741, 1000),
    "development-retro": (8690, 300),
    "investigate-app": (6186, 1200),
    "ship": (10343, 1000),
}

# The pages a call reads only in the case that the words on the right name.
SIDE_PAGES = {
    "build": {
        "../_shared/structured-result.md": r"`--auto`",
        "bug-report.md": r"A bug report in place of a plan|A report \(`bug-report\.md`\)",
        "on-it.md": r"When that read shows .*when the person asks who is on the issue",
        "test-first.md": r"When the person or the plan asks .*with `--auto` only when the plan asks",
    },
    "development-retro": {
        "did-it-work.md": r"Only then read|When a plan was named",
    },
    "investigate-app": {
        "../_shared/earlier-notes.md": r"Only when the person asks",
        "../_shared/seen-before.md": r"Only when the person asks",
        "investigation-note.md": r"Only when the person asks|When the arguments name an earlier investigation's note",
    },
    "ship": {
        "../_shared/structured-result.md": r"`--auto`",
        "../_shared/visual-evidence-capture.md": r"For selected media only",
        "notes.md": r"only for `/claudna:ship notes` or \"ship notes\"",
    },
}

# Pages a step of the skill reads in its own course.
OTHER_PAGES = {
    "build": {"challenge-round-questions.md", "engineering-principles.md", "red-flags-and-rationalizations.md"},
    "investigate-app": {
        "defense-in-depth.md",
        "evidence-gathering-checklist.md",
        "platform-detection-reference.md",
        "root-cause-tracing.md",
    },
}

# A section of a long shared page that stands on a page of its own, and the headings that stay behind.
SHORT_PAGES = {
    "plan-status.md": ("documentation-standard.md", ["## 5. Status Markers", "## 6. Archive Convention"]),
    "structured-result.md": ("orchestration-guide.md", ["### Structured Result Shape"]),
    "visual-evidence-capture.md": ("visual-evidence.md", ["## 2. Own the packet before capture"]),
}


def _page(skill: str) -> str:
    return (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")


def _naming(text: str, page: str) -> list[str]:
    """Each line that names the page, with the sentence its section opens on."""
    name = re.compile(r"(?<![\w-])" + re.escape(page.rsplit("/", 1)[-1]))
    found, opening, fresh = [], "", False
    for line in text.splitlines():
        if line.startswith("## "):
            opening, fresh = "", True
        elif fresh and line.strip():
            opening, fresh = line, False
        if name.search(line):
            found.append(f"{opening}\n{line}")
    return found


@pytest.mark.parametrize("skill", sorted(SIZES))
def test_the_page_every_call_loads_stays_small(skill):
    before, more = SIZES[skill]
    size = len(_page(skill).encode("utf-8"))
    assert size <= before + more, (
        f"skills/{skill}/SKILL.md has {size} bytes, {size - before - more} over its limit. "
        "Put a side case on its own page, or change the number here on purpose."
    )


@pytest.mark.parametrize(("skill", "page"), [(skill, page) for skill in SIDE_PAGES for page in SIDE_PAGES[skill]])
def test_a_side_page_is_read_only_in_its_case(skill, page):
    assert (SKILLS / skill / page).is_file()
    lines = _naming(_page(skill), page)
    assert lines, f"skills/{skill}/SKILL.md doesn't name {page}"
    for line in lines:
        assert re.search(SIDE_PAGES[skill][page], line), f"read without being asked for: {line.strip()[:200]}"


@pytest.mark.parametrize("skill", sorted(SIDE_PAGES))
def test_every_page_beside_the_skill_page_stands_in_one_of_the_lists(skill):
    beside = {path.name for path in (SKILLS / skill).glob("*.md")} - {"SKILL.md"}
    listed = OTHER_PAGES.get(skill, set()) | {page for page in SIDE_PAGES[skill] if "/" not in page}
    assert beside == listed, "Name a new page in SIDE_PAGES with the words that say when it is read."


def test_editing_an_issue_body_is_read_only_before_an_edit():
    guide = (SKILLS / "_shared" / "source-guide.md").read_text(encoding="utf-8")
    lines = [line for line in guide.splitlines() if "editing-issue-bodies.md" in line]
    assert lines and all("Only when the body is about to change" in line for line in lines)


@pytest.mark.parametrize(("page", "heading"), [(page, h) for page in SHORT_PAGES for h in SHORT_PAGES[page][1]])
def test_the_long_page_keeps_the_heading_and_says_where_the_section_stands(page, heading):
    long = (SKILLS / "_shared" / SHORT_PAGES[page][0]).read_text(encoding="utf-8")
    assert long.count(f"\n{heading}\n") == 1
    left = re.split(r"^(?:#{1,6} |---$)", long.split(f"\n{heading}\n", 1)[1], maxsplit=1, flags=re.M)[0]
    assert f"]({page})" in left and len(left) < 400, left[:200]


@pytest.mark.parametrize("page", ["build/SKILL.md", "build/bug-report.md", "ship/SKILL.md", "ship/notes.md",
                                  "_shared/source-guide.md"])
def test_a_step_names_the_short_page_itself(page):
    text = (SKILLS / page).read_text(encoding="utf-8")
    assert "10.C" not in text
    assert not re.findall(r"documentation-standard\.md`?\)? §[56]", text)
    assert not re.findall(r"visual-evidence\.md`(?! §1)", text)


def test_the_retro_opens_the_output_guide_only_for_github_issues():
    lines = [line for line in _page("development-retro").splitlines() if "output-guide.md" in line]
    assert lines
    for line in lines:
        assert line.startswith("- For `github`:") and "output-guide.md` §4" in line, line
