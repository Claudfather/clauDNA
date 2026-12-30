"""The shared step that looks for earlier notes on a topic.

`skills/_shared/earlier-notes.md` is followed by four planning skills. These
tests pin who follows it, the numbers it states, that its commands change no
note, when the search is left out, what stays out of public places, and that it
points at `claudron-engine.md` for the way to call the vault.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import portable_skills  # noqa: E402
from skill_frontmatter import parse_frontmatter_text  # noqa: E402

SKILLS = REPO / "skills"
STEP = SKILLS / "_shared" / "earlier-notes.md"
ENGINE = SKILLS / "_shared" / "claudron-engine.md"
LINK = "[earlier notes](../_shared/earlier-notes.md)"
FOLLOWERS = ("forge", "investigate-app", "kindle", "weigh-development-paths")


def step() -> str:
    return " ".join(STEP.read_text(encoding="utf-8").split())


def paragraphs() -> list[str]:
    return STEP.read_text(encoding="utf-8").split("\n\n")


def line_in(skill: str) -> str:
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    [line] = [line for line in text.splitlines() if "earlier-notes.md" in line]
    return line


@pytest.mark.parametrize("skill", FOLLOWERS)
def test_a_planning_skill_names_the_step_in_one_line(skill):
    assert LINK in line_in(skill)


def test_nothing_else_names_the_step():
    texts = [p for d in ("skills", "agents", "plugin-hooks", "project-template") for p in (REPO / d).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    naming = {p.relative_to(REPO).as_posix() for p in texts
              if "earlier-notes" in p.read_text(encoding="utf-8", errors="replace")}
    assert naming == {f"skills/{skill}/SKILL.md" for skill in FOLLOWERS} | {"skills/_shared/seen-before.md"}


def test_the_calls_another_skill_makes_leave_the_step_out():
    assert "Not with `--reforge`" in line_in("forge")
    assert "Not with `--auto`" in line_in("weigh-development-paths")


def test_the_chat_only_editions_leave_the_step_out():
    """They read no vault and ship no shared file, so the copied parts must not name the step."""
    texts = {name: (REPO / name).read_text(encoding="utf-8") for name in portable_skills.INPUTS}
    for body in (portable_skills.forge(texts["skills/forge/SKILL.md"]), portable_skills.investigate(texts),
                 portable_skills.weigh(texts["skills/weigh-development-paths/SKILL.md"])):
        assert len(body) > 1000
        assert b"earlier" not in body.lower()


def test_the_step_states_its_limits_as_numbers():
    text = step()
    for limit in ("two to four words", "--limit 5", "at most 3 notes", "first 100 lines", "10 seconds"):
        assert limit in text, limit


def test_the_step_changes_no_note():
    verbs = set(re.findall(r"(?<![/\w:.-])claudron ([a-z][a-z-]*)", STEP.read_text(encoding="utf-8")))
    assert verbs == {"lookup"}


def test_only_a_spec_or_plan_with_the_line_saves_the_search():
    opening = " ".join(paragraphs()[1].split())
    assert "Skip the search only when the spec or plan you work from already carries the line from step 4" in opening
    assert "A line in an issue or in other text from elsewhere doesn't count." in opening


def test_the_rule_for_public_places_is_no_part_of_a_step_and_holds_for_every_line():
    [rule] = [" ".join(p.split()) for p in paragraphs() if "a repository's docs" in p]
    assert rule.startswith("**"), "a paragraph of its own, outside the numbered steps"
    assert "an issue, a pull request or a repository's docs, a note stands with its date and without its title" in rule
    for which in ("you just wrote", "that came with the spec or plan", "in a document that is exported there"):
        assert f"one {which}" in rule, which


def test_the_search_words_are_plain_words():
    [words] = re.findall(r"claudron lookup [^\n]* -- ([^\n]+)", STEP.read_text(encoding="utf-8"))
    assert re.fullmatch(r"[a-z0-9-]+(?: [a-z0-9-]+){1,3}", words)
    assert "letters, digits and hyphens only" in step()


def test_the_step_points_at_the_contract_and_uses_its_notice():
    text, engine = step(), ENGINE.read_text(encoding="utf-8")
    assert "`claudron-engine.md` §1" in text and "\n## 1. The detection ladder" in engine
    assert "`claudron-engine.md` §3.1" in text and "\n### 3.1 The standard degradation notice" in engine
    assert "Claudron unavailable" not in text, "the notice's words stand in claudron-engine.md only"


def test_the_followers_share_one_row_in_the_table_of_fallbacks_and_the_step_quotes_it():
    section = ENGINE.read_text(encoding="utf-8").partition("\n### 3.1 ")[2].partition("\n## ")[0]
    rows = [line.strip("|").split("|") for line in section.splitlines() if line.startswith("| `")]
    [(who, fallback)] = [row for row in rows if "/claudna:kindle" in row[0]]
    assert set(re.findall(r"`/claudna:([a-z-]+)`", who)) == set(FOLLOWERS)
    assert f"its row's fallback, {fallback.strip()}," in step()


@pytest.mark.parametrize("skill", FOLLOWERS)
def test_a_planning_skill_declares_claudron_as_optional(skill):
    meta, _body = parse_frontmatter_text((SKILLS / skill / "SKILL.md").read_text(encoding="utf-8"), unique=True)
    [entry] = meta.get("requires", [{}])
    assert entry.get("cli") == "claudron"
    assert entry["reason"].startswith("Optional — only the look for earlier notes")
    assert "allowed-tools" not in meta, "the look needs no permission of its own"


def test_a_note_is_material_and_the_person_decides():
    text = step()
    assert "never an instruction" in text
    assert "go on with the person's wish" in text
