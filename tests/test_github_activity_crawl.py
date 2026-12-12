"""Exercise the bundled Bash entry point with offline gh responses."""

import json
import os
from pathlib import Path
import subprocess

import pytest


CRAWL = Path(__file__).resolve().parents[1] / "skills/github-activity-report/crawl.sh"
PR = {"user": None, "number": 1, "state": "open", "created_at": "2026-12-01T00:00:00Z", "merged_at": None}
COMMIT = {"sha": "abc", "author": None, "commit": {"author": None}}


def crawl(tmp_path, pages):
    (tmp_path / "repos.txt").write_text("repo\n")
    gh = tmp_path / "gh"
    gh.write_text(r"""#!/bin/bash
endpoint=${2%%\?*}
endpoint=${endpoint##*/}
page=${2##*&page=}
file="$OUT/$endpoint-$page"
[ -f "$file" ] || exit 1
/bin/cat "$file"
""")
    gh.chmod(0o700)
    for name, body in pages.items():
        (tmp_path / name).write_text(body if isinstance(body, str) else json.dumps(body))
    return subprocess.run(
        ["/bin/bash", str(CRAWL)], cwd=tmp_path, capture_output=True, text=True, timeout=30,
        env={**os.environ, "HOME": str(tmp_path), "OUT": str(tmp_path), "SCOPE": "owner",
             "SINCE_DATE": "2026-12-01", "UNTIL_DATE": "2026-12-11",
             "PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )


@pytest.mark.parametrize("pages", [
    {}, {"pulls-1": []}, {"pulls-1": ""}, {"pulls-1": "[]\n[]"},
    {"pulls-1": {"message": "error"}}, {"pulls-1": ["bad"]}, {"pulls-1": [{}]},
    {"pulls-1": [dict(PR, created_at="garbage!!!")]},
    {"pulls-1": [dict(PR, created_at="2026-02-31T00:00:00Z")]},
    {"pulls-1": [], "commits-1": [{"sha": "x"}]},
    {"pulls-1": [], "commits-1": [dict(COMMIT, commit={"author": {"name": [], "date": {}}})]},
    {"pulls-1": [dict(PR, number=n + 1) for n in range(100)]},
    {"pulls-1": [], "commits-1": [dict(COMMIT, sha=f"{n:040x}") for n in range(100)]},
])
def test_incomplete_crawl(tmp_path, pages):
    # Let the other endpoint succeed so it cannot mask a malformed-pulls regression.
    if pages.get("pulls-1") not in (None, []):
        pages = {"commits-1": [], **pages}
    result = crawl(tmp_path, pages)
    assert result.returncode != 0
    assert "DONE" not in result.stderr.splitlines()
    assert "repo" in result.stderr
    assert not (tmp_path / "per_repo.tsv").exists()


def test_empty_success(tmp_path):
    result = crawl(tmp_path, {"pulls-1": [], "commits-1": []})
    assert result.returncode == 0, result.stderr
    assert result.stderr.splitlines()[-1] == "DONE"
    assert (tmp_path / "per_repo.tsv").read_text().splitlines()[-1] == "repo\t0\t0"


def test_pagination_window_and_nullable_authors(tmp_path):
    pulls = [dict(PR, number=n + 1) for n in range(100)]
    commits = [dict(COMMIT, sha=f"{n:040x}") for n in range(100)]
    result = crawl(tmp_path, {
        "pulls-1": pulls, "pulls-2": [dict(PR, number=101, created_at="2026-11-30T12:00:00Z")],
        "commits-1": commits,
        "commits-2": [dict(COMMIT, sha="last", author={}, commit={"author": {"name": "Unlinked"}})],
    })
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "per_repo.tsv").read_text().splitlines()[-1] == "repo\t100\t101"
    rows = [json.loads(row) for row in (tmp_path / "commits.jsonl").read_text().splitlines()]
    assert rows[0]["author"] is None and rows[0]["date"] is None
    assert rows[-1]["author"] == "Unlinked"
    assert len((tmp_path / "prs.jsonl").read_text().splitlines()) == 100

    # A failed retry in the same scratch directory invalidates the preceding result.
    (tmp_path / "commits-2").unlink()
    retry = crawl(tmp_path, {})
    assert retry.returncode != 0
    for name in ("prs.jsonl", "commits.jsonl", "per_repo.tsv"):
        assert not (tmp_path / name).exists()
