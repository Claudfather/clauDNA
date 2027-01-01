"""`ship` checks a pull request's texts and posts them with one command.

The command is taken from the skill's own page and run in bash with a made-up
`gh` that only writes down what it was given.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SHIP = (REPO / "skills" / "ship" / "SKILL.md").read_text(encoding="utf-8")
KEY = "ghp_" + "gH7" * 12  # a made-up key, in the form of a real one only


def _command(root: Path, title: Path, body: Path) -> str:
    step = SHIP[SHIP.index("10. Create a Pull Request.") : SHIP.index("11. Include the shared evidence")]
    found = re.findall(r"^ +```bash\n(.+?)\n +```$", step, re.M | re.S)
    assert len(found) == 1 and "\n" not in found[0], "the check and the posting are one command, on one line"
    command = found[0].strip()
    for name, value in {"claudna-root": root, "title-file": title, "body-file": body}.items():
        command = command.replace(f"<{name}>", str(value))
    return command


def _run(tmp_path: Path, *, title: str | None, body: str, root: Path = REPO) -> tuple[int, str, str]:
    """The command's exit code, what it printed, and what the made-up `gh` got."""
    files, tools, posted = tmp_path / "texts", tmp_path / "bin", tmp_path / "posted"
    files.mkdir(exist_ok=True)
    tools.mkdir(exist_ok=True)
    if title is not None:
        (files / "title.txt").write_text(title, encoding="utf-8")
    (files / "body.md").write_text(body, encoding="utf-8")
    (tools / "gh").write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" >> "$POSTED"\nwhile [ $# -gt 0 ]; do\n'
        '  [ "$1" = --body-file ] && cat "$2" >> "$POSTED"\n  shift\ndone\n',
        encoding="utf-8",
    )
    (tools / "gh").chmod(0o755)
    environment = {
        "PATH": f"{tools}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "POSTED": str(posted),
        "LANG": "C.UTF-8",
    }
    proc = subprocess.run(
        ["bash", "-c", _command(root, files / "title.txt", files / "body.md")],
        capture_output=True,
        text=True,
        env=environment,
        cwd=tmp_path,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr, posted.read_text(encoding="utf-8") if posted.exists() else ""


def test_clean_texts_are_posted(tmp_path):
    code, printed, posted = _run(tmp_path, title="fix: keep the date\n", body="The export keeps the date.\n")
    assert (code, printed) == (0, "")
    assert "pr\ncreate\n--title\nfix: keep the date\n" in posted and "The export keeps the date." in posted


def test_a_masked_text_is_posted_only_by_a_second_run(tmp_path):
    code, printed, posted = _run(tmp_path, title="fix: keep the date\n", body=f"key {KEY}\n")
    assert (code, posted) == (3, "") and "body.md: masked" in printed and KEY not in printed
    masked = (tmp_path / "texts" / "body.md").read_text(encoding="utf-8")
    code, _, posted = _run(tmp_path, title="fix: keep the date\n", body=masked)
    assert code == 0 and masked in posted and KEY not in posted


def test_a_missing_file_posts_nothing(tmp_path):
    code, printed, posted = _run(tmp_path, title=None, body="The export keeps the date.\n")
    assert (code, posted) == (1, "") and "title.txt: not redacted" in printed


def test_a_missing_script_posts_nothing(tmp_path):
    code, _, posted = _run(tmp_path, title="fix: keep the date\n", body="Text.\n", root=tmp_path / "elsewhere")
    assert code != 0 and posted == ""


@pytest.mark.parametrize("rule", ["never the value", "only after a yes", "with nobody to ask, stop"])
def test_the_step_says_what_a_mask_asks_for(rule):
    step = SHIP[SHIP.index("10. Create a Pull Request.") : SHIP.index("11. Include the shared evidence")]
    assert rule in step
