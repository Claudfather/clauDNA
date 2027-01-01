"""The list an audit keeps for the next one: `scripts/audit_list.py`."""

from __future__ import annotations

import json
import os
import shutil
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
    return _run(tmp_path, repo, "page", "--lens", lens, "--folder", str(tmp_path), *args, code=code)


def _keep(tmp_path: Path, repo: Path, findings: list, **more) -> dict:
    """What a session does after a yes for `documentation/`."""
    answer = _page(tmp_path, repo, findings, "--place", "documentation", **more)
    _yes(tmp_path, repo, answer)
    return answer


def _yes(tmp_path: Path, repo: Path, answer: dict) -> None:
    """Runs the command that the answer gives for a yes."""
    subprocess.run(["sh", "-ec", answer["keep"]], cwd=repo, env=_env(tmp_path), check=True, capture_output=True)


def _shop(tmp_path: Path) -> Path:
    repo = _repo(tmp_path)
    _write(repo, "src/pay.py", PAY)
    _write(repo, "src/old.py", "def export():\n    return 1\n")
    _git(tmp_path, repo, "add", "-A")
    _git(tmp_path, repo, "commit", "-qm", "shop")
    return repo


def _gh(tmp_path: Path, visibility: str | None, public: str = "-") -> None:
    """A stand-in `gh` that knows one visibility, or fails. One repository can be public all the same."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    stub = tmp_path / "bin" / "gh"
    say = f"echo '{{\"visibility\":\"{visibility}\"}}'" if visibility else "exit 1"
    but = f"[ \"$3\" = {public} ] && echo '{{\"visibility\":\"PUBLIC\"}}' && exit"
    stub.write_text(f'#!/bin/sh\necho "$*" >> {tmp_path / "gh-asked"}\n{but}\n{say}\n')
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)


def _git_fails(tmp_path: Path, folder: Path, verb: str, words: str) -> None:
    """A stand-in `git` that fails with these words at one verb in one folder; else the real one answers."""
    stub = tmp_path / "bin" / "git"
    here = f'[ "$PWD" = "{os.path.realpath(folder)}" ] && [ "$1" = {verb} ]'
    stub.write_text(f'#!/bin/sh\nif {here}; then echo "{words}" >&2; exit 128; fi\nexec {shutil.which("git")} "$@"\n')
    stub.chmod(0o755)


def _silent(tmp_path: Path, verb: str) -> None:
    """The stand-in `claudron` gives no answer to this verb any more."""
    stub = tmp_path / "bin" / "claudron"
    text = stub.read_text()
    stub.write_text(text.replace("args = sys.argv[1:]\n", f"args = sys.argv[1:]\nif {verb!r} in args: sys.exit(4)\n"))


def _closed(tmp_path: Path, issues: dict, down: bool = False, commented: tuple = ()) -> None:
    """A stand-in `gh` with closed issues: a word of the search, its number, why it was closed, who opened it.

    The word stands in the title or the text, or for the `commented` numbers in a comment only.
    """
    (tmp_path / "bin").mkdir(exist_ok=True)
    stub = tmp_path / "bin" / "gh"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        f"open({str(tmp_path / 'gh-asked')!r}, 'a').write(json.dumps(args) + '\\n')\n"
        f"issues = {issues!r}\n"
        "if args[0] == 'api':\n"
        "    print(next(who for n, why, who in issues.values() if args[1].endswith(f'/issues/{n}')))\n"
        f"    sys.exit(0)\n"
        f"if {down}: sys.exit(1)\n"
        "search = next(a for a in args if a.startswith('--search='))\n"
        "print(json.dumps([{'number': n, 'stateReason': why, 'closedAt': '2026-10-02T09:00:00Z', 'title': 'A title'}\n"
        "                  for word, (n, why, who) in issues.items() if word in search\n"
        f"                  and not (n in {commented!r} and search.endswith(' in:title,body'))]))\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)


def _issues(tmp_path: Path, repo: Path, findings: list, code: int = 0, **more) -> dict:
    asked = tmp_path / "findings.json"
    asked.write_text(json.dumps({"findings": findings, "kept": [], "gone": []} | more))
    command = ("issues", "--lens", "tech-debt", "--folder", str(tmp_path), "--repo", "acme/shop-api")
    return _run(tmp_path, repo, *command, code=code)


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
    _page(tmp_path, repo, [_finding(was=1)], "--place", "documentation", kept=[2, 3], gone=[4])
    assert len(_listed(tmp_path)) == 3
    answer = _page(tmp_path, repo, [], "--place", "documentation", code=1, kept=[1, 2, 3, 4, 9])
    assert "9" in answer["error"]


def test_a_security_finding_never_goes_into_documentation(tmp_path):
    repo = _shop(tmp_path)
    _gh(tmp_path, "PRIVATE")
    findings = [_finding(), _finding(name="login()", security=True), _finding(name="token()", security=None)]
    answer = _page(tmp_path, repo, findings, "--place", "documentation")
    text = (tmp_path / "list.md").read_text()
    assert (len(_listed(tmp_path)), answer["left_out"]) == (1, 2)
    assert "Not in this list: 2 security findings." in answer["show"], "said in the chat, never in the file"
    assert "login()" not in text and "token()" not in text, "one that doesn't say counts as security"
    alone = _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert alone["left_out"] == 0
    assert (tmp_path / "list.md").read_text() == text, "the file is the same with and without them"
    assert text.count(SENTENCE) == 1


def test_a_security_line_in_documentation_is_not_read_and_not_written_again(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    path = repo / "documentation" / "audit-list-tech-debt.md"
    line = 'left 2026-01-02, security | src/pay.py | login() | odd input | Some words | - | reason given: "fine"\n'
    text = path.read_text()
    path.write_text(text.replace("```text\n", "```text\n" + line))
    answer = _find(tmp_path, repo)
    assert ([entry["name"] for entry in answer["entries"]], answer["security_lines"]) == (["refund()"], 1)
    _vault(tmp_path, [])
    for place in ("documentation", "vault"):
        answer = _page(tmp_path, repo, [_finding(was=2)], "--place", place)
        assert "login()" not in (tmp_path / "list.md").read_text()
        assert "Not in this list: 1 security finding." in answer["show"]
    path.write_text(text[: text.index("```text\n")] + "```text\n" + line + "```\n")
    answer = _page(tmp_path, repo, [], "--place", "documentation")
    _yes(tmp_path, repo, answer)
    assert "login()" not in path.read_text(), "a yes to the empty list takes the line out"


def test_the_security_lens_looks_and_keeps_in_the_vault_only(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding(left="fine")])
    listed = (repo / "documentation/audit-list-tech-debt.md").read_text().replace("Audit: tech-debt", "Audit: security")
    _write(repo, "documentation/audit-list-security.md", listed)
    assert _find(tmp_path, repo, lens="security")["found"] is False
    say = "The list of a security audit is kept only in a vault that is known not to be public. None is kept here."
    answer = _page(tmp_path, repo, [_finding(security=True)], "--place", "documentation", lens="security")
    assert answer["show"] == [say] and "keep" not in answer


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
    answer = _page(tmp_path, repo, findings, "--place", "vault")
    assert (answer["readers"], len(_listed(tmp_path)), answer["left_out"]) == (readers, listed, 2 - listed)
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
    answer = _page(tmp_path, repo, [_finding()], "--place", "vault")
    assert answer["readers"] == "not found out"


@pytest.mark.parametrize("how", ["--add", "--push"])
def test_every_address_of_a_remote_counts(tmp_path, how):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _git(tmp_path, vault, "init", "-q")
    _git(tmp_path, vault, "remote", "add", "origin", "https://github.com/acme/notes.git")
    _git(tmp_path, vault, "remote", "set-url", how, "origin", "https://github.com/acme/more-notes.git")
    findings = [_finding(), _finding(name="login()", security=True)]
    _gh(tmp_path, "PRIVATE")
    answer = _page(tmp_path, repo, findings, "--place", "vault")
    assert (answer["readers"], answer["left_out"]) == ("private", 0)
    assert "Everybody with access to `acme/notes` or `acme/more-notes` can read it." in answer["show"][-1]
    _gh(tmp_path, "PRIVATE", public="acme/more-notes")
    answer = _page(tmp_path, repo, findings, "--place", "vault")
    assert (answer["readers"], answer["left_out"]) == ("public", 1)
    assert "Everyone can read it: `acme/more-notes` is public." in answer["show"][-1]


@pytest.mark.parametrize(
    ("verb", "words"),
    [
        ("rev-parse", "fatal: this folder can't be used"),
        ("rev-parse", "fatal: not a git repository: /gone/notes"),
        ("remote", "fatal: bad config line 1 in file .git/config"),
    ],
)
def test_where_git_gives_no_answer_the_readers_are_not_found_out(tmp_path, verb, words):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _git(tmp_path, vault, "init", "-q")
    _git_fails(tmp_path, vault, verb, words)
    answer = _page(tmp_path, repo, [_finding(), _finding(name="login()", security=True)], "--place", "vault")
    assert (answer["readers"], answer["left_out"]) == ("not found out", 1)
    assert "login()" not in (tmp_path / "list.md").read_text()


def test_a_vault_in_no_repository_is_read_by_who_can_open_it(tmp_path):
    repo = _shop(tmp_path)
    _vault(tmp_path, [])
    answer = _page(tmp_path, repo, [_finding(name="login()", security=True)], "--place", "vault")
    assert (answer["readers"], answer["left_out"]) == ("no repository", 0)


@pytest.mark.parametrize("verb", ["status", "lookup"])
def test_no_list_is_kept_while_the_vault_gives_no_answer(tmp_path, verb):
    repo = _shop(tmp_path)
    _vault(tmp_path, [])
    _page(tmp_path, repo, [_finding(left="fine")], "--place", "vault")
    text, tags = (tmp_path / "list.md").read_text(), ["audit-list", "tech-debt"]
    _vault(tmp_path, [("projects/shop-api/audit-list.md", "project:shop-api", tags, text)])
    assert _find(tmp_path, repo)["entries"][0]["status"] == "left"
    for name in ("list.md", "list.md.json"):
        (tmp_path / name).unlink()
    _silent(tmp_path, verb)
    say = "No list is kept for the next audit: the vault gave no answer, so what is kept there isn't known."
    for place in ((), ("--place", "vault"), ("--place", "documentation")):
        answer = _page(tmp_path, repo, [_finding(name="new()")], *place, kept=[1])
        assert answer["show"] == [say] and "keep" not in answer
    assert not (tmp_path / "list.md").exists() and not (tmp_path / "list.md.json").exists()
    _closed(tmp_path, {})
    error = _issues(tmp_path, repo, [_finding()], code=1, kept=[1])["error"]
    assert error == (
        "the vault gives no answer now, so its list can't be read: run this command again; "
        "if it gives none again, file nothing and say why"
    )
    assert _issues(tmp_path, repo, [_finding()])["file"] == [1], "without a word about the list, as before"


def test_the_vaults_list_is_found_and_its_newest_part_counts(tmp_path):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    _page(tmp_path, repo, [_finding(security=True)], "--place", "vault")
    older = (tmp_path / "list.md").read_text()
    newer = older.replace("A refund is sent twice", "Newer words")
    path = "projects/shop-api/audit-list.md"
    tags = ["audit-list", "tech-debt"]
    _vault(tmp_path, [(path, "project:shop-api", tags, f"---\nstatus: draft\n---\n{older}\n## Addendum\n\n{newer}")])
    answer = _find(tmp_path, repo)
    assert (answer["source"], answer["path"], answer["vault"]) == ("vault", path, str(vault))
    assert [entry["finding"] for entry in answer["entries"]] == ["Newer words"]
    assert answer["entries"][0]["security"] is True
    assert _find(tmp_path, repo, lens="docs")["found"] is False, "another audit's list"
    moved = _page(tmp_path, repo, [], "--place", "documentation", kept=[1])
    assert (_listed(tmp_path), moved["left_out"]) == ([], 1), "carried on, it is still a security finding"


def test_a_new_note_comes_as_the_vault_takes_it_and_a_renewal_does_not(tmp_path):
    repo = _shop(tmp_path)
    vault = _vault(tmp_path, [])
    place = ("--place", "vault")
    answer = _page(tmp_path, repo, [_finding(name='refund("a")')], *place)
    text = (tmp_path / "list.md").read_text()
    note = tmp_path / "list.md.json"
    assert json.loads(note.read_text()) == {
        "type": "knowledge",
        "title": "Audit list: shop-api, tech-debt",
        "tags": ["audit-list", "tech-debt"],
        "project": "shop-api",
        "body": text,
    }
    assert answer["keep"] == f"claudron capture --stdin --json < {note}"
    assert f"audit in your vault (`{vault}`)?" in answer["show"][-1]
    note.unlink()
    _page(tmp_path, repo, [_finding()], "--place", "documentation")
    assert not note.exists()
    note.symlink_to(tmp_path / "elsewhere")
    assert "link" in _page(tmp_path, repo, [_finding()], *place, code=1)["error"]
    assert not (tmp_path / "elsewhere").exists()
    note.unlink()
    path = "projects/shop-api/it's $(touch gone).md"
    _vault(tmp_path, [(path, "project:shop-api", ["audit-list", "tech-debt"], text)])
    renewal = _page(tmp_path, repo, [_finding()], *place, gone=[1])
    assert not note.exists()
    (tmp_path / "bin" / "claudron").write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {tmp_path / "captured"}\n')
    _yes(tmp_path, repo, renewal)
    asked = (tmp_path / "captured").read_text()
    assert asked.startswith(f"capture\n--update\n{path}\n--body=Read at commit ") and not (repo / "gone").exists()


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
    answer = _find(tmp_path, repo)
    assert ("vault_error" in answer, answer["vault"]) == (True, None)
    (tmp_path / "bin" / "claudron").write_text("#!/bin/sh\nexit 3\n")
    answer = _find(tmp_path, repo)
    assert ("vault_error" in answer, answer["vault"]) == (False, None), "Claudron without a vault is no error"


def test_a_list_names_only_files_of_this_repository(tmp_path):
    repo = _shop(tmp_path)
    (tmp_path / "outside.py").write_text(PAY)
    _write(repo, ".gitignore", "secret.py\n")
    _write(repo, "secret.py", PAY)
    (repo / "link.py").symlink_to(tmp_path / "outside.py")
    names = ["../outside.py", "secret.py", "link.py"]
    for number, name in enumerate(names, 1):
        findings = [_finding()] * (number - 1) + [_finding(file=name)]
        answer = _page(tmp_path, repo, findings, "--place", "documentation", code=1)
        assert answer["error"].startswith(f"finding {number}: its `lines` can't be read"), name


def test_a_link_in_the_place_is_named_and_not_read(tmp_path):
    repo = _shop(tmp_path)
    (repo / "documentation").symlink_to(tmp_path)
    answer = _page(tmp_path, repo, [_finding()], "--place", "documentation")
    say = f"`documentation` is a link to `{tmp_path}`. It is left alone, so no list is kept."
    assert answer["show"] == [say] and "keep" not in answer
    assert _find(tmp_path, repo)["link"]["path"] == "documentation"
    _vault(tmp_path, [])
    assert "keep" in _page(tmp_path, repo, [_finding()], "--place", "vault")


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
    assert answer["readers"] == "public"
    assert "Everyone can read it: `acme/shop-api` is public." in answer["show"][-1]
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
    args = ["page", "--lens", "docs", "--folder", str(tmp_path), "--place", "documentation"]
    assert "error" in _run(tmp_path, repo, *args, code=1), "there is no findings file yet"
    (tmp_path / "findings.json").write_text(text)
    assert "error" in _run(tmp_path, repo, *args, code=1)
    assert not (tmp_path / "list.md").exists()


def test_a_commit_that_is_gone_does_not_hide_the_list(tmp_path):
    repo = _shop(tmp_path)
    _keep(tmp_path, repo, [_finding()])
    path = repo / "documentation" / "audit-list-tech-debt.md"
    head = _git(tmp_path, repo, "rev-parse", "HEAD")
    path.write_text(path.read_text().replace(head, "0" * 40))
    assert _find(tmp_path, repo)["entries"][0]["lines"] == "same"
    _commit(tmp_path, repo, "src/new.py")


def test_the_answer_names_the_next_step_before_everything_else(tmp_path):
    """A long answer is often read by its first lines only."""
    pages = SCRIPT.parents[1] / "skills" / "audit"
    repo = _shop(tmp_path)
    answer = _find(tmp_path, repo)
    assert next(iter(answer)) == "next"
    assert answer["next"][0] == "Nothing is kept from an earlier audit of this kind: say nothing about a list."
    assert f"{pages / 'last-list.md'}" in answer["next"][1] and answer["next"][1].startswith("Before issues are filed")
    after = answer["next"][2]
    assert f"{pages / 'closing.md'}" in after and after.startswith("After the lens's last step, in the same turn")
    assert after.endswith("The lens's report isn't the audit's end, and neither is what was mended after a pick.")
    _keep(tmp_path, repo, [_finding()])
    now = f"Now, before the lens: read {pages / 'last-list.md'}"
    assert _find(tmp_path, repo)["next"][0].startswith(now)
    kept = repo / "documentation" / "audit-list-tech-debt.md"
    kept.write_text("something else")
    assert _find(tmp_path, repo)["next"][0].startswith(now), "what stands in its place has to be told"


def test_the_place_is_the_kept_one_then_the_vault_then_documentation(tmp_path):
    repo = _shop(tmp_path)
    assert _page(tmp_path, repo, [_finding()])["place"] == "documentation"
    vault = _vault(tmp_path, [])
    answer = _page(tmp_path, repo, [_finding()])
    assert answer["place"] == "vault" and f"`{vault}`" in answer["show"][-1]
    _keep(tmp_path, repo, [_finding()])
    assert _page(tmp_path, repo, [_finding(was=1)])["place"] == "documentation"
    named = _page(tmp_path, repo, [_finding(was=1)], "--place", "vault")
    assert named["place"] == "vault", "the person's word goes first"


def test_the_list_is_shown_with_numbers_no_checksum_and_the_question_last(tmp_path):
    repo = _shop(tmp_path)
    _gh(tmp_path, "PRIVATE")
    answer = _page(tmp_path, repo, [_finding(left="later | in May"), _finding(name="a|b", lines=None)])
    question = (
        "Keep this list for the next `tech-debt` audit in `documentation/audit-list-tech-debt.md`? "
        "Everybody with access to `acme/shop-api` can read it. "
        'Name what you want to leave for good, with your reason, for example "yes, leave 2: it goes away in May".'
    )
    assert answer["show"] == [
        "The list for the next audit:",
        "",
        "1. open | src/pay.py | a|b | duplicated code | A refund is sent twice",
        f"2. {_listed(tmp_path)[1].split(' | ')[0]} | src/pay.py | refund() | duplicated code | A refund is sent twice"
        ' | reason given: "later | in May"',
        "",
        question,
    ]
    _yes(tmp_path, repo, answer)
    again = _page(tmp_path, repo, [_finding(name="new()", lines=None)], kept=[2], gone=[1])
    assert again["show"][3] == answer["show"][3], "a kept line is shown as it was"
    assert 'for example "yes, leave 1:' in _page(tmp_path, repo, [_finding(was=1)], gone=[2])["show"][-1]


def test_a_question_says_what_a_yes_would_do(tmp_path):
    repo = _shop(tmp_path)
    _gh(tmp_path, None)
    assert "couldn't be found out, so count on everyone." in _page(tmp_path, repo, [_finding()])["show"][-1]
    _write(repo, "documentation/audit-list-tech-debt.md", "something else")
    say = "`documentation/audit-list-tech-debt.md` is there and isn't this project's list. A yes replaces it."
    assert say in _page(tmp_path, repo, [_finding()])["show"]


def test_a_list_that_became_empty_is_kept_and_one_that_would_be_empty_is_not_asked_about(tmp_path):
    repo = _shop(tmp_path)
    say = "No list is kept for the next audit: there is nothing to put into it."
    answer = _page(tmp_path, repo, [])
    assert answer["show"] == [say] and "keep" not in answer
    only = _page(tmp_path, repo, [_finding(security=True)])
    assert only["show"] == ["Not in this list: 1 security finding.", say] and "keep" not in only
    _keep(tmp_path, repo, [_finding()])
    answer = _page(tmp_path, repo, [], gone=[1])
    assert answer["show"][0] == "The list for the next audit is empty: nothing is open and nothing is left."
    assert answer["show"][-1].startswith("Keep this list") and "Name what" not in answer["show"][-1]
    _yes(tmp_path, repo, answer)
    assert _find(tmp_path, repo)["entries"] == []


def test_without_a_commit_there_is_nothing_to_ask(tmp_path):
    (tmp_path / "new").mkdir()
    _git(tmp_path, tmp_path / "new", "init", "-q")
    answer = _page(tmp_path, tmp_path / "new", [_finding()])
    say = "No list can be kept here for the next audit: the project has no commit or no name."
    assert answer["show"] == [say] and "keep" not in answer


def test_the_pages_answer_says_first_what_comes_next(tmp_path):
    repo = _shop(tmp_path)
    answer = _page(tmp_path, repo, [_finding()])
    assert next(iter(answer)) == "next"
    ask = (
        "End your answer with `show`, every line as it stands. Run `keep` only after the person's yes to it. "
        "If `keep` is refused or fails, say that this list isn't kept, and why: "
        "never write its text into a command yourself."
    )
    assert answer["next"] == ask
    assert _page(tmp_path, repo, [])["next"] == "End your answer with `show`: there is nothing to ask."
    answer = _page(tmp_path, repo, [_finding(left="goes away in May")])
    said = "Has the person said yes to this list? Then run `keep` now, and don't ask again. If not: "
    assert answer["next"] == said + ask
    _yes(tmp_path, repo, answer)
    assert _page(tmp_path, repo, [], kept=[1])["next"] == ask, "a reason from an earlier audit is no yes to this list"


def test_a_first_audit_names_no_entry(tmp_path):
    repo = _shop(tmp_path)
    say = "there is no kept list yet: leave out `was`, `kept` and `gone`"
    assert _page(tmp_path, repo, [_finding(was=1)], code=1)["error"] == say
    assert _page(tmp_path, repo, [_finding()], code=1, kept=[2], gone=[1])["error"] == say
    _keep(tmp_path, repo, [_finding(), _finding(name="b()")])
    answer = _page(tmp_path, repo, [_finding(was=3)], code=1, kept=[2], gone=[1])
    assert answer["error"] == "the kept list has no finding 3: its entries are 1, 2"


def test_the_first_answer_has_every_command_ready(tmp_path):
    repo = _shop(tmp_path)
    answer = _find(tmp_path, repo, "--session", "0a1b2c3d-0000-4000-8000-000000000001")
    assert list(answer)[:2] == ["next", "commands"]
    assert list(answer["commands"]) == ["deps", "folder", "issues", "page"]
    for name, command in answer["commands"].items():
        assert command.startswith(f"python3 -B {SCRIPT.parents[1]}/"), name
        assert "--lens tech-debt --folder \"<scratch>\"" in command or name in ("deps", "folder")
    made = subprocess.run(
        ["sh", "-ec", answer["commands"]["folder"].replace("python3", sys.executable, 1)],
        cwd=repo, env=_env(tmp_path), capture_output=True, text=True,
    )
    folder = Path(made.stdout.strip())
    assert folder.is_dir() and "0a1b2c3d-0000-4000-8000-000000000001" in folder.parts, made.stderr
    for session in ("", "${CLAUDE_SESSION_ID}", "a b"):
        assert list(_find(tmp_path, repo, "--session", session)["commands"]) == ["deps", "issues", "page"], session
    assert list(_find(tmp_path, repo, lens="docs")["commands"]) == ["issues", "page"]


@pytest.mark.parametrize("lens", ["deps", "security", "tech-debt"])
def test_the_audits_that_look_at_packages_get_that_command(tmp_path, lens):
    repo = _shop(tmp_path)
    command = _find(tmp_path, repo, lens=lens)["commands"]["deps"].replace("python3", sys.executable, 1)
    done = subprocess.run(["sh", "-ec", command], cwd=repo, env=_env(tmp_path), capture_output=True, text=True)
    assert json.loads(done.stdout)["next"].startswith("No package list was found"), done.stderr


def test_a_secret_is_masked_before_a_finding_is_used(tmp_path):
    repo, token = _shop(tmp_path), "ghp_" + "a1B2" * 9
    _closed(tmp_path, {})
    findings = [_finding(finding=f"The key {token} stands in the code", name=token, lines=None)]
    assert token not in json.dumps(_page(tmp_path, repo, findings)) + (tmp_path / "list.md").read_text()
    _issues(tmp_path, repo, findings)
    assert token not in (tmp_path / "gh-asked").read_text()


def test_a_line_that_is_masked_gets_no_checksum(tmp_path):
    repo, token = _shop(tmp_path), "ghp_" + "a1B2" * 9
    key = "-----BEGIN " + "PRIVATE KEY-----\n" + "aB3d" * 16 + "\n" + "eF5g" * 16 + "\n-----END " + "PRIVATE KEY-----"
    _write(repo, "src/settings.py", f'LIMIT = 3\n  TOKEN = "{token}"\nKEY = """\n{key}\n"""\nMODE = "test"\n')
    spans = ("2", "1-2", "6", "1", "9")
    findings = [_finding(file="src/settings.py", name="TOKEN", lines=span) for span in spans]
    _page(tmp_path, repo, findings)
    marks = [line.split(" | ")[5] for line in _listed(tmp_path)]
    assert marks[:3] == ["-", "-", "-"]
    assert all(mark.endswith("/1") for mark in marks[3:]), "the lines beside them have one"


def test_a_folder_name_with_odd_signs_stays_one_word(tmp_path):
    repo = _shop(tmp_path)
    odd = repo.rename(tmp_path / "it's $(touch gone) here")
    _keep(tmp_path, odd, [_finding()])
    assert (odd / "documentation" / "audit-list-tech-debt.md").is_file()
    assert not (odd / "gone").exists() and not (tmp_path / "gone").exists()


def test_an_issue_that_was_turned_down_is_not_filed_again(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {"old.py": (41, "NOT_PLANNED", "MEMBER"), "pay.py": (37, "COMPLETED", "MEMBER")})
    findings = [_finding(), _finding(file="src/old.py", name="export()"), _finding(file="src/new.py")]
    assert _issues(tmp_path, repo, findings) == {
        "file": [1, 3],
        "not_filed": [{"finding": 2, "say": "not filed: #41 was closed as not planned on 2026-10-02"}],
        "also": [{"finding": 1, "say": "#37, closed on 2026-10-02, names the same place"}],
        "not_searched": [],
    }
    asked = [json.loads(line) for line in (tmp_path / "gh-asked").read_text().splitlines()]
    assert '--search="src/pay.py" "refund()" in:title,body' in asked[0]
    assert all(call[call.index("--json") + 1] == "number,stateReason,closedAt" for call in asked if "--json" in call)


def test_a_comment_on_a_closed_issue_names_no_place(tmp_path):
    repo = _shop(tmp_path)
    closed = {"pay.py": (37, "NOT_PLANNED", "MEMBER"), "old.py": (41, "NOT_PLANNED", "MEMBER")}
    _closed(tmp_path, closed, commented=(37,))
    answer = _issues(tmp_path, repo, [_finding(), _finding(file="src/old.py", name="export()", lines=None)])
    assert (answer["file"], answer["also"]) == ([1], [])
    assert [row["finding"] for row in answer["not_filed"]] == [2]


def test_an_issue_that_somebody_from_outside_opened_changes_nothing(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {"pay.py": (41, "NOT_PLANNED", "NONE")})
    answer = _issues(tmp_path, repo, [_finding()])
    assert (answer["file"], answer["not_filed"]) == ([1], [])
    assert answer["also"] == [{"finding": 1, "say": "#41, closed on 2026-10-02, names the same place"}]


def test_a_closed_issue_holds_back_no_security_finding(tmp_path):
    """One that doesn't say whether it is a security finding counts as one."""
    repo = _shop(tmp_path)
    _closed(tmp_path, {"pay.py": (41, "NOT_PLANNED", "MEMBER")})
    answer = _issues(tmp_path, repo, [_finding(security=True), _finding(security=None), _finding()])
    assert answer["file"] == [1, 2]
    assert [row["finding"] for row in answer["not_filed"]] == [3]
    say = "#41, closed on 2026-10-02, names the same place"
    assert answer["also"] == [{"finding": 1, "say": say}, {"finding": 2, "say": say}]


def test_a_search_that_fails_is_named_and_files_as_before(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {}, down=True)
    answer = _issues(tmp_path, repo, [_finding()])
    assert (answer["file"], answer["not_searched"]) == ([1], [1])


def test_a_name_cannot_change_the_search(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {})
    _issues(tmp_path, repo, [_finding(name='x" state:open "\\ y\nz', file="$(touch gone).py")])
    (call,) = [json.loads(line) for line in (tmp_path / "gh-asked").read_text().splitlines()]
    assert '--search="$(touch gone).py" "x state:open y z" in:title,body' in call
    assert not (repo / "gone").exists()


def test_a_name_that_does_not_stand_in_its_file_is_not_searched(tmp_path):
    repo = _shop(tmp_path)
    _write(repo, "src/bank.py", "class Bank:\n    def send(self):\n        return LIMIT\n")
    _write(repo, "README.md", "# Shop\n\n## Install / `Upgrade`\n")
    _closed(tmp_path, {})
    joined = ("Bank/send", "Bank()/send()", "Bank, send", "Bank and send", "send() + LIMIT")
    findings = [_finding(), *(_finding(file="src/bank.py", name=name, lines=None) for name in joined)]
    error = _issues(tmp_path, repo, findings, code=1)["error"]
    assert error == (
        "finding 2, 3, 4, 5, 6: its `name` doesn't stand in its `file`; give one name as it stands there, "
        "or the file's own name where the finding is about all of it"
    )
    assert not (tmp_path / "gh-asked").exists(), "nothing is searched before every name is right"
    names = ("send", "send()", "Bank.send", "Bank::send()", "LIMIT", "bank.py", "src/bank.py", "bank")
    findings = [_finding(file="src/bank.py", name=name, lines=None) for name in names]
    findings += [_finding(file="README.md", name="Install / Upgrade", lines=None)]
    findings += [_finding(file="the page /pay", name="Pay / Cancel", lines=None)]
    assert len(_issues(tmp_path, repo, findings)["file"]) == 10
    assert len(_page(tmp_path, repo, [_finding(name="refund()/send()")])["show"]) > 1, "a list takes any words"


def test_a_left_finding_has_to_be_accounted_for_before_anything_is_filed(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {})
    _keep(tmp_path, repo, [_finding(left="fine")])
    other = _finding(file="src/old.py", name="export()", lines=None)
    assert "finding 1 of the kept list" in _issues(tmp_path, repo, [other], code=1)["error"]
    assert "was left" in _issues(tmp_path, repo, [_finding(was=1)], code=1)["error"]
    assert _issues(tmp_path, repo, [other], kept=[1])["file"] == [1]


def test_a_line_in_documentation_leaves_no_security_finding(tmp_path):
    repo = _shop(tmp_path)
    _closed(tmp_path, {})
    _keep(tmp_path, repo, [_finding(left="fine")])
    assert _issues(tmp_path, repo, [_finding(was=1, security=True)])["file"] == [1]


def test_the_repository_is_named_as_github_names_it(tmp_path):
    repo = _shop(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps({"findings": [_finding()], "kept": [], "gone": []}))
    for name in ("--web", "shop-api", "acme/shop api", "a/b/c"):
        command = ("issues", "--lens", "docs", "--folder", str(tmp_path), f"--repo={name}")
        assert "`--repo`" in _run(tmp_path, repo, *command, code=1)["error"], name
