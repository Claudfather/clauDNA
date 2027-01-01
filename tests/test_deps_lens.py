"""The lens page `skills/audit/deps/deps.md`, and what two other lenses say about old packages."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from test_audit_list import _find
from test_deps import _lock, _npm, _project, _read
from test_first_map import _env
from test_registries import certificate, registry  # noqa: F401  fixtures

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "skills" / "audit"
PAGE = "deps/deps.md"
OLD_PACKAGES = {
    "security": ("security/scan-categories.md", "## H. Dependency Hygiene"),
    "tech-debt": ("tech-debt/tech-debt.md", "#### 9. Outdated dependencies"),
}
BY_HAND = re.compile(r'`(python3 -B "<claudna-root>/scripts/deps\.py" read)`')


def _text(path: str) -> str:
    return (AUDIT / path).read_text(encoding="utf-8")


def _part(path: str, heading: str) -> str:
    """The text below this heading, to the next one of the same rank."""
    rank = heading.split()[0]
    return _text(path).split(f"\n{heading}", 1)[1].split(f"\n{rank} ", 1)[0]


def _answer(tmp_path: Path, repo: Path, command: str, env: dict | None = None) -> dict:
    words = shlex.split(command)
    words[0] = sys.executable
    env = _env(tmp_path) | (env or {})
    done = subprocess.run(words, cwd=repo, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)


def _shop(tmp_path: Path) -> Path:
    """One package from npm, and two whose source no file names."""
    root = {"dependencies": {"react": "17.0.2"}}
    installed = {"node_modules/react": _npm("react", "17.0.2")}
    files = {"package.json": json.dumps(root), "package-lock.json": _lock(root=root, **installed)}
    return _project(tmp_path, **files, **{"requirements.txt": "django==5.2\nflask==3.0.0\n"})


def test_the_lens_stands_where_the_others_do():
    skill = _text("SKILL.md")
    assert re.search(r'^argument-hint: "\[[a-z|-]*\bdeps\b[a-z|-]*\]', skill, re.M)
    (row,) = re.findall(r"(?m)^\| `deps` \|.*$", skill)
    assert row.endswith(f"| yes | `{PAGE}` |")
    assert _text(PAGE).startswith("Invoked by /claudna:audit in deps mode")
    (readme,) = re.findall(r"(?m)^\| `/audit` \|.*$", (ROOT / "README.md").read_text(encoding="utf-8"))
    assert "`deps`" in readme


def test_every_command_of_the_first_answer_has_an_answer_of_the_person(tmp_path):
    commands = _read(tmp_path, _shop(tmp_path))["commands"]
    rows = re.findall(r"(?m)^\| (.+?) \| `(\w+)`", _part(PAGE, "### Step 2"))
    assert sorted(command for _, command in rows) == sorted(commands)
    after = {command: says for says, command in rows}
    assert (after["with_unknown"], after["with_none"]) == ("a clear yes", "a clear no")
    assert after["look"].startswith("anything else")


@pytest.mark.parametrize("path", [PAGE, *(path for path, _ in OLD_PACKAGES.values())])
def test_the_command_by_hand_is_the_one_of_the_audits_first_answer(tmp_path, path):
    repo = _shop(tmp_path)
    (by_hand,) = BY_HAND.findall(_text(path))
    first = _find(tmp_path, repo, lens="deps")["commands"]["deps"]
    assert shlex.split(by_hand.replace("<claudna-root>", str(ROOT))) == shlex.split(first)


@pytest.mark.parametrize("lens", OLD_PACKAGES)
def test_two_other_lenses_take_this_look_and_send_no_name_of_unknown_source(tmp_path, registry, lens):  # noqa: F811
    told = _part(*OLD_PACKAGES[lens])
    steps = re.findall(r"`(deps|look|one_line)`", told)
    assert steps == ["deps", "look", "one_line"]
    assert not re.search(r"\b(npm|pip|cargo|go\.mod)\b", told), "one look, and it is the script's"
    repo = _shop(tmp_path)
    registry.npm("react", "17.0.2", "19.3.1")
    read = _answer(tmp_path, repo, _find(tmp_path, repo, lens=lens)["commands"][steps[0]])
    answer = _answer(tmp_path, repo, read["commands"][steps[1]], registry.env)
    assert answer[steps[2]] == (
        "1 jump: `/claudna:audit deps` lists them. Not everything was looked at. "
        "Whether a line of react has ended isn't known: endoflife.date has no such package."
    )
    assert "question" in read and not re.search("django|flask", " ".join(registry.asked))


def test_known_faults_stay_with_the_security_lens():
    scanners = _part("security/scan-categories.md", "## A. Dependency Vulnerabilities")
    for tool in ("npm audit --json", "pip-audit --format=json", "cargo audit --json"):
        assert f"```bash\n{tool}\n```" in scanners
    assert "known CVEs" in _part(*OLD_PACKAGES["security"])
