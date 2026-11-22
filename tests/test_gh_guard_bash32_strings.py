"""The gh read-guard also reads each ``$'...'`` string as bash 3.2 gives it.

bash 3.2, the /bin/bash of macOS, keeps ``\\u`` and ``\\U`` as typed, gives ``\\c?`` as 0x1F and a final ``\\c`` as
a backslash, and takes one backslash after ``\\c``. bash 5.2 decodes ``\\u`` and ``\\U``, gives ``\\c?`` as DEL,
keeps a final ``\\c`` and takes a backslash pair. jq reads a ``\\u`` escape inside its own strings, and a
here-document ends at the line that is its delimiter, so a call can read the environment under one bash and not
under the other. The decider now reads each command with its ``$'...'`` strings, and each here-document delimiter,
as bash 3.2 gives them too, and denies a call that reads the environment in that reading. Each input is built
from chr(92), so no escape in this file is decoded before a test runs. Each command is first run by the tests'
bash with a stand-in ``gh`` that records its words, and where that bash is 3.2 each value is checked against it.
Fake values only.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "gh_guard_decide", _ROOT / "plugin-hooks" / "gh-guard-decide.py"
)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)
HOOK = _ROOT / "plugin-hooks" / "pretooluse-permissions.sh"

B = chr(92)
QU = B + "u0022"  # a double quote to bash 5.2; to bash 3.2 six characters, which jq reads as a quote in a string
QX = B + "x22"  # a double quote to both
QO = B + "042"  # the same, in octal
ENV_REASON = "gh --jq/--template reads the process environment"

# a --jq value: bash 3.2 gives jq a program that reads env.X, and bash 5.2 one that does not parse
JQ_BODY = {"hex": '"a' + QU + QX + " + env.X + " + QX + QU + 'b"', "octal": '"a' + QU + QO + " + env.X + " + QO + QU + 'b"'}
JQ_CALLS = {
    "hex": "gh pr list --jq $'" + JQ_BODY["hex"] + "'",
    "octal": "gh pr list --jq $'" + JQ_BODY["octal"] + "'",
    # a continuation between the $ and the quote: bash joins the lines first
    "continued": "gh pr list --jq $" + B + "\n'" + JQ_BODY["hex"] + "'",
}
# after a here-document body and a string over two lines, which the readings of the whole text pair with the body
JQ_CALLS["after-heredoc"] = "cat <<EOF\nit's\nEOF\necho $'a\nb'; " + JQ_CALLS["hex"]
JQ_VALUE_32 = '"a' + QU + '" + env.X + "' + QU + 'b"'
JQ_VALUE_52 = '"a"" + env.X + ""b"'
# a here-document delimiter: bash 3.2 ends the body at the third line and runs the call; bash 5.2 runs nothing
DELIM_32 = "E" + B + "u004fF"
HEREDOC_CALL = "cat <<$'" + DELIM_32 + "'\nit's\n" + DELIM_32 + "\necho $'a\nb'; $'gh' pr list --jq env.X"

# each rule bash 3.2 follows and bash 5.2 does not: a $'...' body, and the value bash 3.2 gives it
RULES = {
    "u": (B + "u0067", B + "u0067"),
    "U": (B + "U00000067", B + "U00000067"),
    "c-question-mark": (B + "c?", "\x1f"),
    "final-c": ("ab" + B + "c", "ab" + B),
    "c-backslash": (B + "c" + B + B + "n", "\x1c\n"),
}

# strings with such an escape whose values read nothing, under either bash
PLAIN = [
    "gh pr view 1 --json title --jq $'.t" + B + "u0069tle'",
    "echo $'caf" + B + "u00e9'",
    "printf %s $'" + B + "c?'",
]


def _bash_major() -> int:
    """The major version of the bash these tests run: the first one on their PATH."""
    p = subprocess.run(
        ["bash", "-c", 'printf %s "${BASH_VERSINFO[0]}"'],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
        timeout=20,
    )
    return int(p.stdout)


def _shell_calls(tmp_path: Path, cmd: str) -> list[list[str]]:
    """The word lists bash hands a stand-in ``gh`` or ``git`` when it runs ``cmd``, each led by its name."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    log = tmp_path / "gh-words"
    log.write_text("")
    for name in ("gh", "git"):
        stub = bindir / name
        stub.write_text(
            f'#!/bin/sh\nfor w in {name} "$@"; do printf "%s\\037" "$w"; done >> "$GH_WORDS"\n'
            'printf "\\036" >> "$GH_WORDS"\n'
        )
        stub.chmod(0o755)
    subprocess.run(
        ["bash", "-c", cmd],
        env={"PATH": f"{bindir}:/usr/bin:/bin", "GH_WORDS": str(log), "HOME": str(tmp_path)},
        cwd=tmp_path,
        capture_output=True,
        timeout=20,
    )
    return [call.split("\x1f")[:-1] for call in log.read_text().split("\x1e")[:-1]]


def _hook(tmp_path: Path, cmd: str, allow: list[str]) -> str:
    (tmp_path / ".claude").mkdir(exist_ok=True)
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": allow}}))
    p = subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        timeout=60,
    )
    return (
        "deny"
        if '"permissionDecision":"deny"' in p.stdout
        else "allow"
        if '"permissionDecision":"allow"' in p.stdout
        else "prompt"
    )


@pytest.mark.parametrize("rule", sorted(RULES))
def test_the_decoder_gives_each_value_bash_3_2_gives(rule):
    body, value = RULES[rule]
    assert mod._ansi_c_value(body, bash32=True) == value
    if _bash_major() < 4:
        p = subprocess.run(
            ["bash", "-c", "printf %s $'" + body + "'"],
            capture_output=True,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            timeout=20,
        )
        assert p.stdout == value.encode()


@pytest.mark.parametrize("name", sorted(JQ_CALLS))
def test_a_jq_value_that_reads_the_environment_as_bash_3_2_gives_it_is_denied(tmp_path, name):
    value = JQ_VALUE_32 if _bash_major() < 4 else JQ_VALUE_52
    assert _shell_calls(tmp_path, JQ_CALLS[name]) == [["gh", "pr", "list", "--jq", value]]
    jq = shutil.which("jq")
    if jq:
        p = subprocess.run(
            [jq, "-n", "-r", JQ_VALUE_32], env={"X": "fake-value"}, capture_output=True, text=True, timeout=20
        )
        assert "fake-value" in p.stdout
    assert mod.decide(JQ_CALLS[name]) == ("deny", ENV_REASON)


def test_a_call_after_a_here_document_that_bash_3_2_ends_sooner_is_denied(tmp_path):
    expected = [["gh", "pr", "list", "--jq", "env.X"]] if _bash_major() < 4 else []
    assert _shell_calls(tmp_path, HEREDOC_CALL) == expected
    assert mod.decide(HEREDOC_CALL) == ("deny", ENV_REASON)


@pytest.mark.parametrize("allow", [["Bash(gh *)"], ["Bash"]], ids=["narrow", "bare"])
@pytest.mark.parametrize("cmd", [*JQ_CALLS.values(), HEREDOC_CALL], ids=[*JQ_CALLS, "heredoc"])
def test_the_hook_denies_each_under_a_narrow_and_a_bare_grant(tmp_path, cmd, allow):
    assert _hook(tmp_path, cmd, allow) == "deny"


@pytest.mark.parametrize("cmd", PLAIN)
def test_a_string_with_such_an_escape_whose_value_reads_nothing_stays_allowed(tmp_path, cmd):
    assert mod.decide(cmd) == ("allow", "")
    assert _hook(tmp_path, cmd, ["Bash"]) == "allow"
