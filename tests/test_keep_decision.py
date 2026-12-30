"""Keeping an approved decision: what the shared text promises, held in place.

`skills/_shared/keep-decision.md` is followed by `kindle` and `weigh-development-paths` once a person has
approved something. Nothing runs it but a session that follows the text, so these cases pin the parts that
must not drift: when it asks, that only a clear yes writes, that `/claudna:capture` is the only writer, and
what the note holds.
"""

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "lib"))

import portable_skills  # noqa: E402
from claudna.session_store.filing import HOME_SECTIONS  # noqa: E402
from skill_frontmatter import parse_frontmatter_text  # noqa: E402

SKILLS = REPO / "skills"
STEP = SKILLS / "_shared" / "keep-decision.md"
ENGINE = SKILLS / "_shared" / "claudron-engine.md"
LINK = "[keep the decision](../_shared/keep-decision.md)"
FOLLOWERS = ("kindle", "weigh-development-paths")
QUESTION = ("Keep this decision in the vault? Everyone with access to the vault can read it, "
            "and the next plan on this topic can find it. (yes/no)")


def step() -> str:
    return " ".join(STEP.read_text(encoding="utf-8").split())


def line_in(skill: str) -> str:
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    [line] = [line for line in text.splitlines() if "keep-decision.md" in line]
    return line


def example() -> tuple[str, str]:
    """The title and the text of the note that the step shows."""
    [block] = re.findall(r"```markdown\n(.*?)```", STEP.read_text(encoding="utf-8"), re.DOTALL)
    title, _, text = re.sub(r"(?m)^ {3}", "", block).partition("\n")
    return title.removeprefix("Title: "), text.strip()


def test_two_skills_name_the_step_in_one_line_and_nothing_else_does():
    assert all(LINK in line_in(skill) for skill in FOLLOWERS)
    texts = [p for d in ("skills", "agents", "plugin-hooks", "project-template") for p in (REPO / d).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    naming = {p.relative_to(REPO).as_posix() for p in texts
              if "keep-decision" in p.read_text(encoding="utf-8", errors="replace")}
    assert naming == {f"skills/{skill}/SKILL.md" for skill in FOLLOWERS}


def test_it_comes_after_a_person_has_approved():
    kindle, weigh = (line_in(skill) for skill in FOLLOWERS)
    assert kindle.startswith("7. **User reviews the spec.** Once a person in this conversation has approved a written "
                             "spec, ")
    assert weigh.startswith("Once a person in this conversation has picked a way and plan mode is over, ")


def test_no_question_where_nobody_reads_it_or_the_document_goes_its_own_way():
    assert "Not with `--auto`, `--output vault` or `--output session`" in line_in("weigh-development-paths")
    for case in ("`--auto`", "headless", "another skill called", "says `present-with-vault`", "private", "still open",
                 "already"):
        assert case in step().partition(" 2. ")[0], case


def test_the_chat_only_edition_leaves_the_step_out():
    body = portable_skills.weigh((SKILLS / "weigh-development-paths" / "SKILL.md").read_text(encoding="utf-8"))
    assert len(body) > 1000
    assert b"keep the decision" not in body.lower() and b"vault" not in body.lower()


def test_one_question_after_the_note():
    text = step()
    assert text.count("(yes/no)") == 2 and text.count("?") == 2, "the question, and what to do about an error"
    assert text.index("Alternatives") < text.index(QUESTION) < text.index("Only a clear yes writes")
    assert "once per decision in a session" in text


def test_the_yes_counts_for_the_text_that_was_shown():
    text = step()
    assert "It has to come from the person, after the question, and for the text as it was shown." in text
    assert 'After "yes, but" with a change, show the changed text and ask again.' in text
    assert "A changed text that is shown again is the same question, not a second one." in text.partition(" 2. ")[0]


def test_an_earlier_note_is_named_as_replaced_only_when_the_question_says_so():
    text = step()
    assert 'the question itself says it, before "(yes/no)": `It replaces the note "TITLE" of DATE.`' in text
    assert "Only then does the text you show end with `## Supersedes` and `[[TITLE]]`." in text
    assert "Without that sentence nothing is named as replaced" in text


def test_capture_is_the_only_writer():
    text = step()
    assert "`/claudna:capture --type decision`" in text
    assert "the text word for word" in text and "No summary, no links and no tags added." in text
    assert not re.search(r"\bclaudron [a-z]", text), "no engine call of its own"
    meta, _body = parse_frontmatter_text((SKILLS / "capture" / "SKILL.md").read_text(encoding="utf-8"), unique=True)
    assert "[--type t] [--title s] [--project p" in meta["argument-hint"]


def test_the_note_uses_the_sections_of_a_decision_and_fits_its_limits():
    title, text = example()
    assert "at most 80 characters" in step() and len(title) <= 80
    assert "at most 1,000 characters" in step() and len(text) <= 1000
    headings = re.findall(r"(?m)^## (.+)$", text)
    assert headings == ["Decision", "Rationale", "Alternatives"]
    assert set(headings) <= set(HOME_SECTIONS["decision"])


@pytest.mark.parametrize("skill", FOLLOWERS)
def test_the_skill_declares_what_it_needs_claudron_for(skill):
    meta, _body = parse_frontmatter_text((SKILLS / skill / "SKILL.md").read_text(encoding="utf-8"), unique=True)
    [entry] = meta["requires"]
    assert entry["cli"] == "claudron"
    assert "keeping an approved decision" in entry["reason"]
    assert "allowed-tools" not in meta, "the step needs no permission of its own"


def test_the_contract_says_that_there_is_no_question_and_no_notice_without_a_vault():
    section = ENGINE.read_text(encoding="utf-8").partition("\n### 3.1 ")[2].partition("\n## ")[0]
    [line] = [line for line in section.splitlines() if "Keeping an approved decision" in line]
    who, _, says = line.partition("Keeping an approved decision (")[2].partition(") is outside it too: ")
    assert set(re.findall(r"`/claudna:([a-z-]+)`", who)) == set(FOLLOWERS)
    assert says == "without a usable vault no question is asked, nothing is kept and no notice is printed."
