"""An unattended crawl clicks and types only on a site that runs on this computer (#357)."""

from __future__ import annotations

from pathlib import Path

QA = Path(__file__).resolve().parent.parent / "skills" / "qa"


def test_the_auto_contract_limits_clicks_to_this_computer():
    auto = (QA / "SKILL.md").read_text().split("### Autonomous Mode", 1)[1]
    assert "**Click and type only on this computer.**" in auto
    assert "`--auto --deep --url" not in auto
    assert "With `--auto`, skip the button click test" in (QA / "deep-crawl.md").read_text()
