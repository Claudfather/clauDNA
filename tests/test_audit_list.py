"""The list an audit keeps for the next one: `scripts/audit_list.py`."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_first_map import _commit, _env, _git, _repo, _vault, _write

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_list.py"
SENTENCE = "Security findings are never listed here."
PAY = "import bank\n\n\ndef refund(order):\n    bank.send(order.total)\n    bank.send(order.total)\n"


def _run(tmp_path: Path, repo: Path, *args: str, code: int = 0) -> dict:
    command = [sys.executable, "-B", str(SCRIPT), *args]
    done = subprocess.run(command, cwd=repo, env=_env(tmp_path), capture_output=True, text=True)
    assert done.returncode == code, done.stdout + done.stderr
    return json.loads(done.stdout)


def _find(tmp_path: Path, repo: Path, *args: str, lens: str = "tech-debt") -> dict:
    return _run(tmp_path, repo, "find", "--lens", lens, *args)


def _finding(**changes) -> dict:
    finding = {
        "file": "src/pay.py",
        "lines": "4-6",
        "name": "refund()",
        "kind": "duplicated code",
        "finding": "A refund is sent twice",
        "security": False,
    }
    return {key: value for key, value in (finding | changes).items() if value is not None}


def _page(tmp_path: Path, repo: Path, findings: list, *args: str, code: int = 0, lens="tech-debt", **more) -> dict:
    asked = tmp_path / "findings.json"
    asked.write_text(json.dumps({"findings": findings, "kept": [], "gone": []} | more))
    out = tmp_path / "list.md"
    return _run(tmp_path, repo, "page", "--lens", lens, "--findings", str(asked), "--out", str(out), *args, code=code)


def _keep(tmp_path: Path, repo: Path, findings: list, **more) -> dict:
    """What a session does after a yes for `documentation/`."""
    answer = _page(tmp_path, repo, findings, "--place", "documentation", **more)
    _write(repo, answer["goes_to"], (tmp_path / "list.md").read_text())
    return answer


def _shop(tmp_path: Path) -> Path:
    repo = _repo(tmp_path)
    _write(repo, "src/pay.py", PAY)
    _write(repo, "src/old.py", "def export():\n    return 1\n")
    _git(tmp_path, repo, "add", "-A")
    _git(tmp_path, repo, "commit", "-qm", "shop")
    return repo


def _gh(tmp_path: Path, visibility: str | None) -> None:
    """A stand-in `gh` that knows one visibility, or fails."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    stub = tmp_path / "bin" / "gh"
    say = f"echo '{{\"visibility\":\"{visibility}\"}}'" if visibility else "exit 1"
    stub.write_text(f'#!/bin/sh\necho "$*" >> {tmp_path / "gh-asked"}\n{say}\n')
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)


def _listed(tmp_path: Path) -> list[str]:
    text = (tmp_path / "list.md").read_text()
    return text.split("```text\n", 1)[1].split("```", 1)[0].splitlines()


def test_without_a_list_nothing_is_found(tmp_path):
    answer = _find(tmp_path, _shop(tmp_path))
    assert answer["found"] is False
    assert answer["project"]["name"] == "shop-api"


def test_a_finding_is_known_again_when_its_lines_have_moved(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    _write(repo, "src/pay.py", "# a new line\n# and one more\n" + PAY)
    (entry,) = _find(tmp_path, repo)["entries"]
    assert (entry["lines"], entry["at"]) == ("same", "src/pay.py:6")
    assert (entry["n"], entry["status"], entry["finding"]) == (1, "open", "A refund is sent twice")


def test_a_new_indentation_is_no_change(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    _write(repo, "src/pay.py", "".join(f"    {line}\n" for line in PAY.splitlines()))
    assert _find(tmp_path, repo)["entries"][0]["lines"] == "same"


def test_lines_that_moved_to_another_file_are_found_there(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    _write(repo, "src/pay.py", "import bank\n")
    _write(repo, "src/refunds.py", PAY)
    entry = _find(tmp_path, repo)["entries"][0]
    assert (entry["lines"], entry["at"]) == ("same", "src/refunds.py:4")


def test_lines_that_stand_in_two_other_files_name_none_of_them(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    _write(repo, "src/pay.py", "import bank\n")
    _write(repo, "src/a.py", PAY)
    _write(repo, "src/b.py", PAY)
    entry = _find(tmp_path, repo)["entries"][0]
    assert (entry["lines"], entry["at"]) == ("changed", "src/pay.py")


def test_changed_lines_are_said_and_the_file_to_read_is_named(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    _write(repo, "src/pay.py", PAY.replace("total", "amount"))
    entry = _find(tmp_path, repo)["entries"][0]
    assert (entry["lines"], entry["at"]) == ("changed", "src/pay.py")


def test_one_of_several_equal_lines_that_went_away_is_a_change(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(lines="5")])
    assert _find(tmp_path, repo)["entries"][0]["lines"] == "same"
    _write(repo, "src/pay.py", PAY.replace("    bank.send(order.total)\n", "", 1))
    assert _find(tmp_path, repo)["entries"][0]["lines"] == "changed"


def test_a_renamed_file_and_one_that_is_gone(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(lines=None), _finding(file="src/old.py", lines="1-2", name="export()")])
    _git(tmp_path, repo, "mv", "src/pay.py", "src/money.py")
    _git(tmp_path, repo, "rm", "-q", "src/old.py")
    _git(tmp_path, repo, "commit", "-qm", "renamed")
    moved, gone = _find(tmp_path, repo)["entries"]
    assert (moved["lines"], moved["at"]) == ("not kept", "src/money.py")
    assert (gone["lines"], gone["at"]) == ("no file", None)


@pytest.mark.parametrize("sign", ["|", " | ", "\n", "\r\n", "\u2028", "\x0b", "\\", "\\|", '"', "```", "\nopen | x"])
def test_a_sign_in_a_name_or_a_reason_makes_no_second_field_and_no_second_line(tmp_path, sign):
    repo = _shop(tmp_path)
    text = f"a{sign}b"
    findings = [_finding(name=text, kind=text, finding=text, left=text), _finding(name="other()")]
    _keep(tmp_path, repo, findings)
    assert len(_listed(tmp_path)) == 2
    entries = _find(tmp_path, repo)["entries"]
    assert [entry["name"] for entry in entries][0] == "other()"
    kept = entries[1]
    flat = " ".join(text.splitlines())
    assert [kept[key] for key in ("name", "kind", "finding", "reason")] == [flat] * 4
    assert (kept["status"], kept["file"], kept["lines"]) == ("left", "src/pay.py", "same")


def test_a_file_name_with_a_bar_is_found_again(tmp_path):
    repo = _shop(tmp_path)
    _write(repo, "src/a|b.py", PAY)
    _keep(tmp_path, repo, [_finding(file="src/a|b.py")])
    entry = _find(tmp_path, repo)["entries"][0]
    assert (entry["file"], entry["lines"]) == ("src/a|b.py", "same")


def test_a_character_that_shows_nothing_is_left_out(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(left="goes\x1b[8m away\u202e in May\u200b")])
    assert _find(tmp_path, repo)["entries"][0]["reason"] == "goes[8m away in May"


def test_a_left_finding_keeps_its_date_and_its_reason_when_it_is_carried_on(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(left="goes away in May")])
    path = repo / "documentation" / "audit-list-tech-debt.md"
    text = path.read_text()
    today = _find(tmp_path, repo)["entries"][0]["date"]
    path.write_text(text.replace(f"left {today}", "left 2026-01-02"))
    _write(repo, "src/pay.py", PAY.replace("total", "amount"))
    _keep(tmp_path, repo, [], kept=[1])
    (entry,) = _find(tmp_path, repo)["entries"]
    assert (entry["status"], entry["date"], entry["reason"]) == ("left", "2026-01-02", "goes away in May")
    assert entry["lines"] == "changed", "it stays changed until somebody leaves it again"


def test_a_kept_finding_that_is_not_named_stops_the_page(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(), _finding(name="b()"), _finding(name="c()"), _finding(name="d()")])
    answer = _page(tmp_path, repo, [_finding(was=1)], "--place", "documentation", code=1, kept=[2])
    assert "3, 4" in answer["error"]
    answer = _page(tmp_path, repo, [_finding(was=1)], "--place", "documentation", kept=[2, 3], gone=[4])
    assert answer["listed"] == 3
    answer = _page(tmp_path, repo, [], "--place", "documentation", code=1, kept=[1, 2, 3, 4, 9])
    assert "9" in answer["error"]


def test_a_security_finding_never_goes_into_documentation(tmp_path):
    repo = _shop(tmp_path)
    _gh(tmp_path, "PRIVATE")
    findings = [_finding(), _finding(name="login()", security=True), _finding(name="token()", security=None)]
    answer = _page(tmp_path, repo, findings, "--place", "documentation")
    text = (tmp_path / "list.md").read_text()
    assert (answer["listed"], answer["left_out"]) == (1, 2)
    assert "login()" not in text and "token()" not in text, "one that doesn't say counts as security"
    alone = _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert alone["left_out"] == 0
    assert (tmp_path / "list.md").read_text() == text, "the file is the same with and without them"
    assert text.count(SENTENCE) == 1


def test_the_security_lens_looks_and_keeps_in_the_vault_only(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(left="fine")])
    listed = (repo / "documentation/audit-list-tech-debt.md").read_text().replace("Audit: tech-debt", "Audit: security")
    _write(repo, "documentation/audit-list-security.md", listed)
    assert _find(tmp_path, repo, lens="security")["found"] is False
    answer = _page(tmp_path, repo, [_finding(security=True)], "--place", "documentation", lens="security", code=1)
    assert "security" in answer["error"]


@pytest.mark.parametrize(
    ("remote", "visibility", "readers", "listed"),
    [
        (None, None, "no remote", 2),
        ("https://github.com/acme/notes.git", "PRIVATE", "private", 2),
        ("git@github.com:acme/notes.git", "INTERNAL", "private", 2),
        ("https://github.com/acme/notes.git", "PUBLIC", "public", 1),
        ("https://github.com/acme/notes.git", None, "not found out", 1),
        ("/srv/git/notes.git", "PRIVATE", "not found out", 1),
    ],
)
def test_the_vault_takes_a_security_finding_only_when_it_is_known_not_to_be_public(
    tmp_path, remote, visibility, readers, listed
):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _git(tmp_path, vault, "init", "-q")
    if remote:
        _git(tmp_path, vault, "remote", "add", "origin", remote)
    _gh(tmp_path, visibility)
    findings = [_finding(), _finding(name="login()", security=True)]
    answer = _page(tmp_path, repo, findings, "--place", "vault", "--vault", str(vault))
    assert (answer["readers"], answer["listed"], answer["left_out"]) == (readers, listed, 2 - listed)
    text = (tmp_path / "list.md").read_text()
    assert text.startswith("Read at commit "), "the vault gives the note its title and its frontmatter"
    assert ("login()" in text) is (listed == 2)


def test_one_remote_that_is_public_makes_the_vault_public(tmp_path):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _git(tmp_path, vault, "init", "-q")
    _git(tmp_path, vault, "remote", "add", "origin", "https://github.com/acme/notes.git")
    _git(tmp_path, vault, "remote", "add", "copy", "/srv/git/notes.git")
    _gh(tmp_path, "PRIVATE")
    answer = _page(tmp_path, repo, [_finding()], "--place", "vault", "--vault", str(vault))
    assert answer["readers"] == "not found out"


def test_the_vaults_list_is_found_and_its_newest_part_counts(tmp_path):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _page(tmp_path, repo, [_finding(security=True)], "--place", "vault", "--vault", str(vault))
    older = (tmp_path / "list.md").read_text()
    newer = older.replace("A refund is sent twice", "Newer words")
    path = "projects/shop-api/audit-list.md"
    tags = ["audit-list", "tech-debt"]
    _vault(tmp_path, [(path, "project:shop-api", tags, f"---\nstatus: draft\n---\n{older}\n## Addendum\n\n{newer}")])
    answer = _find(tmp_path, repo, "--vault", str(vault))
    assert (answer["source"], answer["path"]) == ("vault", path)
    assert [entry["finding"] for entry in answer["entries"]] == ["Newer words"]
    assert answer["entries"][0]["security"] is True
    assert _find(tmp_path, repo, "--vault", str(vault), lens="docs")["found"] is False, "another audit's list"
    moved = _page(tmp_path, repo, [], "--place", "documentation", "--vault", str(vault), kept=[1])
    assert (moved["listed"], moved["left_out"]) == (0, 1), "carried on, it is still a security finding"


def test_another_projects_list_and_a_vault_that_cannot_be_asked(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    path = repo / "documentation" / "audit-list-tech-debt.md"
    path.write_text(path.read_text().replace("Repository: acme/shop-api", "Repository: other/shop"))
    answer = _find(tmp_path, repo)
    assert (answer["found"], answer["other_file"]) == (False, "documentation/audit-list-tech-debt.md")
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "claudron").write_text("#!/bin/sh\nexit 4\n")
    (tmp_path / "bin" / "claudron").chmod(0o755)
    assert "vault_error" in _find(tmp_path, repo, "--vault", str(tmp_path))


def test_a_list_names_only_files_of_this_repository(tmp_path):
    repo = _shop(tmp_path)
    (tmp_path / "outside.py").write_text(PAY)
    _write(repo, ".gitignore", "secret.py\n")
    _write(repo, "secret.py", PAY)
    (repo / "link.py").symlink_to(tmp_path / "outside.py")
    names = ["../outside.py", "secret.py", "link.py"]
    answer = _page(tmp_path, repo, [_finding(file=name) for name in names], "--place", "documentation")
    assert answer["lines_not_read"] == names


def test_a_link_in_the_place_is_named_and_not_read(tmp_path):
    repo = _shop(tmp_path)
    (repo / "documentation").symlink_to(tmp_path)
    answer = _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert answer["link"]["path"] == "documentation"
    assert _find(tmp_path, repo)["link"]["path"] == "documentation"


def test_looking_and_showing_change_nothing_in_the_repository(tmp_path):
    repo = _shop(tmp_path)
    before = _git(tmp_path, repo, "status", "--porcelain")
    _find(tmp_path, repo)
    _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert _git(tmp_path, repo, "status", "--porcelain") == before


def test_who_can_read_the_repository_is_asked_of_github_by_its_name(tmp_path):
    repo = _shop(tmp_path)
    _git(tmp_path, repo, "remote", "set-url", "origin", "https://me:word@github.com/acme/shop-api.git")
    _gh(tmp_path, "PUBLIC")
    answer = _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert (answer["readers"], answer["repository"]) == ("public", "acme/shop-api")
    assert (tmp_path / "gh-asked").read_text().split() == ["repo", "view", "acme/shop-api", "--json", "visibility"]


def test_a_left_finding_is_not_opened_again_by_the_way(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(left="goes away in May")])
    answer = _page(tmp_path, repo, [_finding(was=1)], "--place", "documentation", code=1)
    assert "was left" in answer["error"]
    _keep(tmp_path, repo, [_finding(was=1, left="stays until June")])
    assert _find(tmp_path, repo)["entries"][0]["reason"] == "stays until June"
    _keep(tmp_path, repo, [_finding()], gone=[1])
    assert _find(tmp_path, repo)["entries"][0]["status"] == "open"


@pytest.mark.parametrize("text", ["", "[]", '{"findings": 3}', '{"findings": ["x"]}', '{"findings": [{"file": 1}]}'])
def test_a_findings_file_that_cannot_be_read_stops_the_page(tmp_path, text):
    repo = _shop(tmp_path)
    (tmp_path / "f.json").write_text(text)
    args = ["page", "--lens", "docs", "--findings", str(tmp_path / "f.json"), "--place", "documentation"]
    assert "error" in _run(tmp_path, repo, *args, "--out", str(tmp_path / "list.md"), code=1)
    assert not (tmp_path / "list.md").exists()


def test_a_commit_that_is_gone_does_not_hide_the_list(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    path = repo / "documentation" / "audit-list-tech-debt.md"
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    path.write_text(path.read_text().replace(head, "0" * 40))
    assert _find(tmp_path, repo)["entries"][0]["lines"] == "same"
    _commit(tmp_path, repo, "src/new.py")
