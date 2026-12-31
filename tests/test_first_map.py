"""`/claudna:audit system` keeps a one-page first map, and `/claudna:recall` shows it first.

`scripts/first_map.py` holds the exact rules: which kept page is this project's,
and what git says changed since the commit it was read at. The skills hold the
words a person sees.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "first_map.py"
AUDIT = REPO_ROOT / "skills" / "audit" / "SKILL.md"
CONTRACT = REPO_ROOT / "skills" / "_shared" / "audit-lens-contract.md"
SYSTEM = REPO_ROOT / "skills" / "audit" / "system" / "system.md"
RECALL = REPO_ROOT / "skills" / "recall" / "SKILL.md"

ORIGIN = "https://git.example.invalid/acme/shop-api.git"


def _env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return {
        "PATH": os.pathsep.join([str(tmp_path / "bin"), os.environ["PATH"]]),
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }


def _git(tmp_path: Path, repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, env=_env(tmp_path), capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _write(repo: Path, name: str, text: str = "x\n") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _commit(tmp_path: Path, repo: Path, *names: str) -> str:
    for name in names:
        _write(repo, name, f"{name} {_git(tmp_path, repo, 'status', '--porcelain')}\n")
    _git(tmp_path, repo, "add", "-A")
    _git(tmp_path, repo, "commit", "-qm", "c", "--allow-empty")
    return _git(tmp_path, repo, "rev-parse", "HEAD")


def _repo(tmp_path: Path, folder: str = "shop-api", origin: str | None = ORIGIN) -> Path:
    repo = tmp_path / folder
    repo.mkdir()
    _git(tmp_path, repo, "init", "-q")
    if origin:
        _git(tmp_path, repo, "remote", "add", "origin", origin)
    _commit(tmp_path, repo, "src/app.py")
    return repo


def _page(commit: str, repository: str = "acme/shop-api", word: str = "first") -> str:
    return (
        "# First map: shop-api\n\n"
        f"Read at commit {commit} on 2026-01-02\n"
        f"Repository: {repository}\n\n"
        f"## What it does\n{word}\n"
    )


def _find(tmp_path: Path, repo: Path, *args: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "find", *args],
        cwd=repo,
        env=_env(tmp_path),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _vault(tmp_path: Path, notes: list[tuple[str, str, list[str], str]]) -> Path:
    """A made-up vault and a stand-in `claudron` whose lookup returns these notes."""
    vault = tmp_path / "vault"
    results = []
    for path, tier, tags, text in notes:
        note = vault / path
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(text)
        results.append({"path": path, "tier": tier, "tags": tags, "title": "t", "score": 1})
    vault.mkdir(exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({"data": {"results": results}}))
    stub = tmp_path / "bin" / "claudron"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp_path}/asked"\ncat "{reply}"\n')
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return vault


def test_with_no_map_it_still_says_which_project_this_is(tmp_path):
    repo = _repo(tmp_path, folder="a-clone-under-another-name")
    found = _find(tmp_path, repo)
    assert found["found"] is False
    assert found["project"] == {
        "name": "shop-api",
        "repository": "acme/shop-api",
        "head": _git(tmp_path, repo, "rev-parse", "HEAD"),
        "uncommitted": 0,
    }


def test_a_password_in_the_origin_address_is_not_passed_on(tmp_path):
    repo = _repo(tmp_path, origin="https://someone:not-a-real-token@git.example.invalid/acme/shop-api.git")
    out = json.dumps(_find(tmp_path, repo))
    assert "not-a-real-token" not in out and "someone" not in out
    assert '"repository": "acme/shop-api"' in out


def test_the_address_form_with_a_user_and_a_colon_reads_the_same(tmp_path):
    repo = _repo(tmp_path, origin="git@git.example.invalid:acme/shop-api.git")
    assert _find(tmp_path, repo)["project"]["repository"] == "acme/shop-api"


def test_a_page_in_documentation_is_found_with_nothing_committed_since(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    _write(repo, "documentation/first-map.md", _page(head))
    found = _find(tmp_path, repo)
    assert (found["found"], found["source"], found["path"]) == (True, "documentation", "documentation/first-map.md")
    assert (found["commit"], found["date"]) == (head, "2026-01-02")
    assert found["since"] == "since then: nothing committed"
    assert found["page"].startswith(f"Read at commit {head} on 2026-01-02")


def test_since_then_counts_the_files_and_names_the_folders(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    _commit(tmp_path, repo, "src/a.py", "src/b.py", "tests/test_a.py", "Makefile")
    _write(repo, "documentation/first-map.md", _page(head))
    assert _find(tmp_path, repo)["since"] == "since then: 4 files changed in src, tests, the top folder"


def test_more_than_five_folders_are_counted_not_listed(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    _commit(tmp_path, repo, *[f"{d}/f.py" for d in "abcdefg"])
    _write(repo, "documentation/first-map.md", _page(head))
    assert _find(tmp_path, repo)["since"] == "since then: 7 files changed in a, b, c, d, e and 2 more folders"


def test_a_commit_that_is_gone_is_said_and_the_page_still_shows(tmp_path):
    repo = _repo(tmp_path)
    _write(repo, "documentation/first-map.md", _page("a" * 40))
    found = _find(tmp_path, repo)
    assert found["found"] is True
    assert found["commit_here"] is False
    assert found["since"] == "since then: can't tell, commit aaaaaaa isn't in this copy"


def test_another_projects_page_is_not_shown(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    _write(repo, "documentation/first-map.md", _page(head, repository="acme/billing"))
    assert _find(tmp_path, repo)["found"] is False


def test_without_an_origin_the_commit_has_to_be_here(tmp_path):
    repo = _repo(tmp_path, origin=None)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    _write(repo, "documentation/first-map.md", _page(head, repository="no origin"))
    assert _find(tmp_path, repo)["found"] is True
    _write(repo, "documentation/first-map.md", _page("b" * 40, repository="no origin"))
    assert _find(tmp_path, repo)["found"] is False


def test_a_commit_that_is_no_full_id_is_no_map(tmp_path):
    repo = _repo(tmp_path)
    _write(repo, "documentation/first-map.md", _page("HEAD~1;--output=x"))
    assert _find(tmp_path, repo)["found"] is False


def test_a_link_in_place_of_the_page_is_not_read(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    elsewhere = tmp_path / "elsewhere.md"
    elsewhere.write_text(_page(head, word="from elsewhere"))
    (repo / "documentation").mkdir()
    (repo / "documentation" / "first-map.md").symlink_to(elsewhere)
    found = _find(tmp_path, repo)
    assert found["found"] is False
    assert found["link"] == {"path": "documentation/first-map.md", "points_to": str(elsewhere)}
    assert "from elsewhere" not in json.dumps(found)


def test_a_linked_documentation_folder_is_named(tmp_path):
    repo = _repo(tmp_path)
    (tmp_path / "shared-docs").mkdir()
    (repo / "documentation").symlink_to(tmp_path / "shared-docs")
    assert _find(tmp_path, repo)["link"] == {"path": "documentation", "points_to": str(tmp_path / "shared-docs")}


def test_in_the_vault_the_newest_part_of_the_right_note_is_the_map(tmp_path):
    repo = _repo(tmp_path)
    old = _git(tmp_path, repo, "rev-parse", "HEAD")
    new = _commit(tmp_path, repo, "src/a.py")
    note = _page(old) + "\n## Addendum — 2026-02-03\n\n" + _page(new, word="second")
    vault = _vault(
        tmp_path,
        [
            ("projects/billing/first-map-billing.md", "project:billing", ["first-map"], _page(new, word="billing")),
            ("projects/shop-api/a-plan.md", "project:shop-api", ["plan"], _page(new, word="untagged")),
            ("projects/shop-api/first-map-shop-api.md", "project:shop-api", ["first-map"], note),
        ],
    )
    found = _find(tmp_path, repo, "--vault", str(vault))
    assert (found["found"], found["source"], found["commit"]) == (True, "vault", new)
    assert found["path"] == "projects/shop-api/first-map-shop-api.md"
    assert "second" in found["page"] and "## What it does\nfirst" not in found["page"]
    asked = (tmp_path / "asked").read_text()
    assert "lookup first-map --project shop-api --include-expired --limit 20 --json" in asked


def test_a_note_that_was_put_aside_is_not_the_map(tmp_path):
    repo = _repo(tmp_path)
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    note = "---\nstatus: superseded\n---\n" + _page(head)
    vault = _vault(tmp_path, [("projects/shop-api/m.md", "project:shop-api", ["first-map"], note)])
    assert _find(tmp_path, repo, "--vault", str(vault))["found"] is False


def test_a_vault_that_cannot_be_asked_is_said(tmp_path):
    repo = _repo(tmp_path)
    (tmp_path / "bin").mkdir()
    stub = tmp_path / "bin" / "claudron"
    stub.write_text("#!/bin/sh\nexit 3\n")
    stub.chmod(0o755)
    found = _find(tmp_path, repo, "--vault", str(tmp_path))
    assert found["found"] is False
    assert found["vault_error"] == "the vault could not be searched"


def test_outside_a_repository_there_is_no_map_and_no_commit(tmp_path):
    folder = tmp_path / "loose"
    folder.mkdir()
    found = _find(tmp_path, folder)
    assert found["found"] is False
    assert found["project"]["head"] is None
