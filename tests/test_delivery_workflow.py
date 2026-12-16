"""Workflow boundaries that must stay consistent across separately loaded skills."""
import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def text(name):
    return (SKILLS / name).read_text(encoding="utf-8")


def skill(name):
    return text(f"{name}/SKILL.md")


def test_build_returns_one_pr_to_its_caller_without_cleanup_or_queue():
    build = skill("build")
    for old in ("git reset --hard", "Step 6.5", "Execution Queue", "Closes #<number>", "gh pr merge",
                "/simplify", "Merge Gate"):
        assert old not in build
    assert "--fold" in build and "/claudna:polish" in build
    assert "synthesis-contract.md" in build
    assert "check_provenance.py" in build


@pytest.mark.parametrize("mode", ["pr", "multi-pr"])
def test_private_review_requires_pinned_inputs_and_never_confirms_or_posts(mode):
    instructions = text(f"review-work/{mode}.md")
    assert "headRefOid" in instructions and "baseRefOid" in instructions
    assert "--private" in instructions
    assert "check_provenance.py" in text("review-work/pr.md")
    assert "joint" in skill("review-work").lower()


def test_polish_loop_starts_after_native_cleanup_and_only_ship_can_land():
    polish = skill("polish")
    first, loop = polish.split("## Review loop", 1)
    assert "native_simplify" in first and "sonnet" in first.lower()
    assert "gpt-6.2-sol" in loop and "--private" in loop
    assert "/claudna:build --fold" in loop and "multi-pr" in loop
    assert "/simplify" not in loop
    for owner in ("build", "polish", "review-work", "deliver"):
        assert not re.search(r"\bgh +pr +merge\b", skill(owner))
    ship = skill("ship")
    assert "## Commit mode" in ship and "## PR mode" in ship and "## Merge mode" in ship
    assert "queue_state" in ship and "headRefOid" in ship and "baseRefOid" in ship
    assert "polish-result.md" in ship and "polish-result.md" in polish


def test_coordinator_reuses_source_and_resume_protocols():
    deliver = skill("deliver")
    assert all(f"/claudna:{owner}" in deliver for owner in ("build", "polish", "ship", "forge", "ironclad"))
    assert "workflow-continuity.md" in deliver and "source-guide.md" in deliver
    assert "--resume" in deliver and "RUN_LOG.md" in deliver
    assert "git push" not in deliver


def test_recovery_and_joint_inputs_are_checked_across_skill_boundaries():
    delivery = skill("deliver")
    assert "queue transitions" in delivery and "readback" in delivery
    assert "named successor" in text("_shared/workflow-continuity.md")
    assert "authorized transfer" in skill("build")
    assert "authorized transfer" in text("_shared/workflow-continuity.md")
    assert "through landing" in skill("ship")
    assert "private hold" in text("review-work/pr.md")
    assert "fresh" in text("review-work/multi-pr.md")


def test_private_planning_checks_the_originals_and_ratification():
    assert "every original" in text("_shared/source-guide.md")
    assert "private selection" in skill("forge") and "unused revision" in skill("forge")
    eligibility = skill("ironclad").split("## Automatic eligibility", 1)[1].split("## Dispatch", 1)[0]
    for condition in ("independent lens", "major", "designated owners", "unchanged inputs"):
        assert condition in eligibility


def test_retirement_preserves_a_discoverable_migration_path():
    root = SKILLS.parent
    assert not (SKILLS / "build-all").exists()
    assert "build-all" in (root / "scripts/removed-skills.txt").read_text().splitlines()
    assert "Replaces /build-all" in skill("deliver")
    assert "RUN_LOG.md" in skill("deliver") and "read-only reconciliation" in skill("deliver")


def test_polish_routes_required_procedures_independently():
    polish = skill("polish")
    assert "Grok Build" in polish and "Grok Build" in skill("deliver")
    assert "On Cursor prepare a handoff" not in skill("deliver")
    assert "gpt-6.2-sol" in skill("review-work") and "read_only" in skill("review-work")
    assert "Grok Build" in text("delegate/native-clis.md").split("## Simplification capability")[1]
    assert "--host grok-build" in text("_shared/orchestration-guide.md")
