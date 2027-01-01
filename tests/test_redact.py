"""Tests for scripts/redact.py — the deterministic credential redactor (#548).

The redactor is the shared substrate the review + subagent chains pipe CLI
output through, so a bot cannot surface a live-looking credential in its
findings. Two real leaks motivated it: a Telegram bot token and a neon API
key both slipped past the old ``sk-****`` prose guidance because that guidance
only ever illustrated the OpenAI shape.

Every secret in this file is a FAKE, obviously-placeholder value chosen to
match a real credential's *shape* only. No real credentials appear here.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from redact import MASK, redact_text  # noqa: E402

REDACT_PY = REPO_ROOT / "scripts" / "redact.py"

# --- FAKE placeholder secrets ------------------------------------------------
# Assembled from fragments on purpose: a shape-accurate fake is accurate enough
# to trip GitHub push-protection (a Slack-token literal here did exactly that).
# Concatenation keeps any contiguous credential out of the static source while
# the redactor still sees the real shape at runtime.
FAKE = {
    "telegram_bot_token": "8012345678" + ":" + "A" * 35,
    "neon_api_key": "napi_" + "aB3" * 12,
    "openai_key": "sk-" + "sK9" * 15,
    "github_pat": "ghp_" + "gH7" * 12,
    "aws_access_key_id": "AKIA" + "QRST1234UVWX5678",
    "slack_bot_token": "xoxb-" + "0000000000" + "-" + "aB3" * 8,
    "google_api_key": "AIza" + "gK9" * 11 + "gk",
    "stripe_live_key": "sk" + "_live_" + "51Hab" * 4,
    "bearer_token": "Bearer " + "eyJhbGci" + "Oi" * 8,
    "anthropic_key": "sk-" + "ant-" + "api03-" + "aB3_cD4-eF5" * 4,
    "openai_project_key": "sk-" + "proj-" + "aB3cD4eF5gH6" * 3,
    "github_fine_grained_pat": "github" + "_pat_" + "11AB3CD4E0" + "aB3cD4_eF5" * 4,
    "redis_url_password": "redis://" + ":" + "s3cretPassw0rd" + "@cache.internal:6379",
    "basic_auth": "Basic " + "dXNlcjpw" + "YXNzd29yZDEyMw==",
    "pem_private_key": "-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBgkqh+kiG9w0BAQEFAASC/BKcwggSjAgEAAoIBAQC7\n"
                       "-----END " + "PRIVATE KEY-----",
}

# Lines that MUST survive verbatim — over-redaction breaks review output.
BENIGN = [
    "The h2 is 24/32; tighten the gap to 16px.",
    "Hardcoded API_KEY at src/auth.ts:12 — move it to env.",  # var NAME + file:line
    "Branched off main at 57f5c06; full sha 9636154a1b2c3d4e5f60718293a4b5c6d7e8f900.",
    "Request id a1b2c3d4-e5f6-7890-abcd-ef1234567890 appears in the log line.",
    "Rename SomeVeryLongDescriptiveComponentName to a shorter identifier.",
    "https://ep-cool-lab-12345678.us-east-2.aws.neon.tech/neondb",  # URL, no user:pass@
    "neonctl branches list --project-id proj_12345 --org-id org_67890 --json",  # no credential flag
    "A Bearer of good news arrived; the bearer bond matured.",  # the word, not a token
    "Basic configuration steps come first; Basic troubleshooting follows.",  # the word, not credentials
]


def _leaked(secret: str, masked: str) -> str | None:
    """Any 12+ char alnum run of the secret surviving verbatim counts as a leak."""
    for tok in re.findall(r"[A-Za-z0-9]{12,}", secret):
        if tok in masked:
            return tok
    return None


class TestKnownShapes:
    @pytest.mark.parametrize("name", list(FAKE))
    def test_redacts_known_shape(self, name):
        # One case per FAKE shape — a newly added shape is covered automatically.
        out = redact_text(f"captured output with {FAKE[name]} in it")
        assert _leaked(FAKE[name], out) is None
        assert MASK in out


class TestStructuralAssignment:
    def test_redacts_prefixed_secret_assignment(self):
        # DATABASE_PASSWORD=... — a prefixed secret-named field, no vendor prefix
        out = redact_text('DATABASE_PASSWORD="FakeP0ssw0rdPlaceholderLongEnough"')
        assert "FakeP0ssw0rdPlaceholderLongEnough" not in out
        assert MASK in out

    def test_redacts_json_secret_field(self):
        out = redact_text('{"api_key": "FakeJsonSecretValue0000000000"}')
        assert "FakeJsonSecretValue0000000000" not in out


class TestGenericFallback:
    def test_redacts_unknown_prefix_high_entropy_key(self):
        # No known vendor prefix — only the generic high-entropy backstop can catch it.
        unknown = "Zx9Kq2Wm7Pn4Rt6Vb1Yc3Df5Gh8Jk0Ll2Mn4"  # 36 chars, upper+lower+digit, FAKE
        out = redact_text(f"export SESSION {unknown}")
        assert unknown not in out
        assert MASK in out


class TestNoOverRedaction:
    def test_preserves_benign_lines(self):
        # BENIGN carries the git-SHA and UUID cases; full-line equality is the
        # strongest possible no-over-redaction assertion.
        for line in BENIGN:
            assert redact_text(line) == line, f"over-redacted: {line!r}"


class TestProperties:
    def test_idempotent(self):
        blob = f"a {FAKE['telegram_bot_token']} b {FAKE['openai_key']} c"
        once = redact_text(blob)
        assert redact_text(once) == once

    def test_all_fake_secrets_redacted_together(self):
        blob = "\n".join(f"{name}={secret}" for name, secret in FAKE.items())
        out = redact_text(blob)
        for name, secret in FAKE.items():
            assert _leaked(secret, out) is None, f"{name} leaked"


class TestCli:
    def test_long_command_scans_once_and_masks_the_tail(self):
        # Bound a regression in the child, even if it gets stuck in the regex engine.
        words = "curl wget " * 12000
        command = words + "\ncurl " + "x" * 20000 + " --user=demo:"
        proc = subprocess.run(
            [sys.executable, str(REDACT_PY)], input=command + "fakepw",
            capture_output=True, text=True, check=True, timeout=3,
        )
        assert proc.stdout == command + MASK

    def test_stdin_stdout_pipe(self):
        # The exact mechanism the chains use: <cmd> 2>&1 | python3 scripts/redact.py
        secret = FAKE["telegram_bot_token"]
        proc = subprocess.run(
            [sys.executable, str(REDACT_PY)],
            input=f"neonctl output line with {secret} in it\n",
            capture_output=True,
            text=True,
            check=True,
        )
        assert secret not in proc.stdout
        assert MASK in proc.stdout

    def test_cli_passes_benign_through_unchanged(self):
        line = "The h2 is 24/32; tighten the gap to 16px.\n"
        proc = subprocess.run(
            [sys.executable, str(REDACT_PY)],
            input=line,
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.stdout == line


class TestCliFileMode:
    """File-argument mode: the §7-compliant form (no pipe/redirect) the chains use.

    Subagents already write findings to disk, so a bare ``python3 redact.py
    <file>`` scrub pass redacts credentials in place without a shell pipe.
    """

    def test_redacts_file_in_place(self, tmp_path):
        secret = FAKE["neon_api_key"]
        finding = tmp_path / "finding.md"
        finding.write_text(
            f"## Finding\nneonctl output: {secret}\nseen at src/db.ts:9\n",
        )
        subprocess.run(
            [sys.executable, str(REDACT_PY), str(finding)],
            input="",  # nothing on stdin — file arg drives it
            capture_output=True,
            text=True,
            check=True,
        )
        content = finding.read_text()
        assert secret not in content
        assert MASK in content
        assert "src/db.ts:9" in content  # benign file:line preserved

    def test_redacts_multiple_files_in_place(self, tmp_path):
        a = tmp_path / "a.md"
        b = tmp_path / "b.md"
        a.write_text(f"key {FAKE['github_pat']}\n")
        b.write_text(f"key {FAKE['aws_access_key_id']}\n")
        subprocess.run(
            [sys.executable, str(REDACT_PY), str(a), str(b)],
            input="",
            capture_output=True,
            text=True,
            check=True,
        )
        assert FAKE["github_pat"] not in a.read_text()
        assert FAKE["aws_access_key_id"] not in b.read_text()


    def test_names_only_the_files_it_changed(self, tmp_path):
        clean, dirty = tmp_path / "title.txt", tmp_path / "body.md"
        clean.write_text("fix: keep the date\n")
        dirty.write_text(f"key {FAKE['github_pat']}\n")
        command = [sys.executable, str(REDACT_PY), str(clean), str(dirty)]
        first = subprocess.run(command, capture_output=True, text=True, check=True)
        assert first.stdout == f"redact.py: {dirty}: masked\n"
        assert subprocess.run(command, capture_output=True, text=True, check=True).stdout == ""

    def test_a_missing_file_fails(self, tmp_path):
        proc = subprocess.run(
            [sys.executable, str(REDACT_PY), str(tmp_path / "none.md")], capture_output=True, text=True, check=False
        )
        assert proc.returncode == 1 and "not redacted" in proc.stderr


class TestStopIfMasked:
    """`--stop-if-masked` ends with 3 after a mask, so a command that follows with `&&` doesn't run."""

    STOPPED = "redact.py: stopped. Show the masked lines, never the value; run this again only after a yes\n"

    @staticmethod
    def _run(*arguments) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(REDACT_PY), *map(str, arguments)]
        return subprocess.run(command, input="", capture_output=True, text=True, check=False)

    def test_clean_files_pass(self, tmp_path):
        title, body = tmp_path / "title.txt", tmp_path / "body.md"
        title.write_text("fix: keep the date\n")
        body.write_text("The export keeps the date.\n")
        proc = self._run("--stop-if-masked", title, body)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")

    def test_a_masked_file_stops_it_once(self, tmp_path):
        title, body = tmp_path / "title.txt", tmp_path / "body.md"
        title.write_text("fix: keep the date\n")
        body.write_text(f"key {FAKE['github_pat']}\n")
        proc = self._run("--stop-if-masked", title, body)
        assert (proc.returncode, proc.stdout) == (3, f"redact.py: {body}: masked\n{self.STOPPED}")
        assert MASK in body.read_text() and FAKE["github_pat"] not in body.read_text()
        again = self._run("--stop-if-masked", title, body)
        assert (again.returncode, again.stdout) == (0, "")

    def test_a_file_that_cannot_be_read_counts_as_failed(self, tmp_path):
        body = tmp_path / "body.md"
        body.write_text(f"key {FAKE['github_pat']}\n")
        proc = self._run("--stop-if-masked", tmp_path / "none.txt", body)
        assert proc.returncode == 1 and "not redacted" in proc.stderr
        assert proc.stdout == f"redact.py: {body}: masked\n{self.STOPPED}"

    def test_it_wants_a_file(self):
        proc = self._run("--stop-if-masked")
        assert proc.returncode == 2 and proc.stdout == "" and "--stop-if-masked" in proc.stderr

    def test_without_the_option_a_masked_file_ends_with_0(self, tmp_path):
        body = tmp_path / "body.md"
        body.write_text(f"key {FAKE['github_pat']}\n")
        proc = self._run(body)
        assert (proc.returncode, proc.stdout) == (0, f"redact.py: {body}: masked\n")


class TestConnectionStrings:
    """DB/service URLs with embedded credentials — the neon `query` verb's
    DATABASE_URL is the primary neon credential and slips every prefix rule."""

    def test_redacts_postgres_url_password(self):
        pw = "npg_" + "Fk3" * 6
        url = "postgresql://owner:" + pw + "@ep-cool-lab-12345678.us-east-2.aws.neon.tech/neondb"
        out = redact_text(f"DATABASE_URL={url}")
        assert pw not in out
        assert MASK in out
        assert "ep-cool-lab-12345678.us-east-2.aws.neon.tech" in out  # host stays readable

    def test_redacts_generic_scheme_userinfo(self):
        pw = "s3Kr3t" + "Pwd0rd"
        out = redact_text("redis://user:" + pw + "@redis.internal:6379")
        assert pw not in out
        assert MASK in out


class TestInlinedFlagValues:
    """Infra engines inline secrets as CLI flags; a failed command echoed
    verbatim (contract §7) leaks the value regardless of its own shape."""

    @pytest.mark.parametrize(
        "cmd",
        [
            "neonctl me --api-key " + "nk9Qz2Rt7Vw3Xy8",
            "vercel whoami --token " + "AbCd1234" + "EfGh5678" + "IjKl90",
            "modal token set --token-secret " + "as-" + "Fk3" * 6,
            "railway up --token " + "1111abcd-2222-3333-4444-555566667777",
        ],
    )
    def test_redacts_inlined_credential_flag(self, cmd):
        value = cmd.rsplit(" ", 1)[1]
        out = redact_text(f"Error: command failed: {cmd}")
        assert value not in out
        assert MASK in out


# --- #356: current credential shapes --------------------------------------------
# FAKE values, assembled from fragments like FAKE above, so no contiguous
# credential sits in the source. One case per shape: the list below IS the
# redactor's tested coverage.
FAKE_CURRENT = {
    "telegram_token_in_bot_url": "https://api.telegram.org/bot" + "8012345678" + ":" + "AA" + "_bC" * 12 + "/sendMessage",
    "github_fine_grained_pat": "github_pat_" + "11ABCDEFG" + "0" * 13 + "_" + "aB3" * 19 + "cd",
    "stripe_live_secret": "sk_" + "live_" + "aB3" * 8,
    "stripe_restricted_test": "rk_" + "test_" + "aB3" * 8,
    "stripe_webhook_secret": "whsec_" + "aB3" * 11,
    "openai_project_key": "sk-" + "proj-" + "aB3" * 16 + "_" + "Xy9" * 5,
    "anthropic_key": "sk-" + "ant-" + "api03-" + "aB3-" * 20 + "AA",
    "openrouter_key": "sk-" + "or-" + "v1-" + "ab12" * 16,
    "npm_token": "npm_" + "aB3" * 12,
    "huggingface_token": "hf_" + "aB3" * 11 + "c",
    "groq_key": "gsk_" + "aB3" * 16,
    "gitlab_pat": "glpat-" + "aB3" * 6 + "-_",
    "aws_temporary_key_id": "ASIA" + "QRST1234UVWX5678",
    "slack_refresh_token": "xox" + "e-" + "1-" + "aB3" * 8,
    "slack_app_token": "xapp-" + "1-" + "A0" * 5 + "-" + "1" * 12 + "-" + "ab" * 32,
}

# Assignments and headers whose VALUE has no vendor shape: the name or the
# context is the signal. The value after the separator must not survive.
CONTEXT_SECRETS = [
    ("SECRET_KEY=", "Fk3" * 8),
    ("GITHUB_PAT=", "Fk3" * 8),
    ("DB_PASS=", "Fk3pw" * 3),
    ("SMTP_PWD: ", "Fk3pw" * 3),
    ("SIGNING_PRIVATE_KEY=", "Fk3" * 8),
    ('{"clientSecret": "', "Fk3" * 8),
    ("Authorization: Bearer ", "aB3" * 10),
    ("Authorization: Basic ", "dXNlcjpw" + "YXNz" * 4),
    ("doctl auth init --access-token ", "dop_v1_" + "ab12" * 16),
    ("gh-cli --api-token ", "Fk3" * 8),
    ("curl -u admin:", "Fk3pw" * 3),
    ("curl -sS --user admin:", "Fk3pw" * 3),
    ("redis://:", "s3Kr3t" + "Pwd0rd"),
]

# Must survive verbatim: the new rules must not eat ordinary output.
BENIGN_CURRENT = [
    "Branch fix/1822-Heavy-Slot-Guard-Classifier-v2 is merged.",
    "PATH=/usr/local/bin:/usr/bin:/bin",
    "PWD=/home/user/project",
    "MY_PATH=/opt/tools/bin",
    "tokenizer=bert-base-uncased-v2",
    "max_tokens=4096 and TOKEN_TYPE=bearer",
    "Compare test_login_flow_Handles_Expired_Session_2 with its sibling.",
    "git push -u origin feat/add-redactor-rules",
    # `-u` names a user only on a curl or wget line; elsewhere it is a flag.
    'TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")',
    "docker run -u 1000:1000 alpine id",
    "rsync -u backup-host:/srv/data/ ./data/",
    # A key that only ends in a header's name is not that header.
    '"scorecard": {"identity-authorization": 3, "data-isolation": 2}',
]


class TestCurrentShapes:
    @pytest.mark.parametrize("sep", [";", "|", "&", "&&", "||", "\n"])
    def test_user_flags_stay_in_their_command(self, sep):
        date = "date -u +%H:%M:%S"
        line = sep.join(["curl -s example.test", date, "wget --user=a:fake", "curl -ub:other -u c:last", date])
        assert redact_text(line) == sep.join([
            "curl -s example.test", date, f"wget --user=a:{MASK}", f"curl -ub:{MASK} -u c:{MASK}", date,
        ])

    @pytest.mark.parametrize("arg", ["'a;b'", '"a&b"', r"a\|b"])
    def test_literal_separators_do_not_end_credential_masking(self, arg):
        prefix = f"curl {arg} -u demo:"
        assert redact_text(prefix + arg + " next") == prefix + MASK + " next"

    def test_quoted_credentials_stay_masked_on_a_second_pass(self):
        line = """curl -u 'demo:fake; more' --user="other:fake & tail"|date -u +%H:%M"""
        expected = f"""curl -u 'demo:{MASK}' --user="other:{MASK}"|date -u +%H:%M"""
        assert redact_text(line) == expected
        assert redact_text(expected) == expected

    @pytest.mark.parametrize("redirect", ["2>&1", "0<&3", "&>log", ">|log"])
    def test_redirect_before_user_is_in_the_same_command(self, redirect):
        prefix = f"curl -s {redirect} -u demo:"
        assert redact_text(prefix + "fakepw;date -u +%H:%M") == prefix + MASK + ";date -u +%H:%M"

    @pytest.mark.parametrize("arg", [
        "$(printf x | cat)", "$(echo $(a;b) && c)", r"$'it\'s;ok'", "`a | b`",
        '"$(printf "a=%s&b=%s" x y)"',
    ])
    def test_nested_separator_before_user_is_in_the_same_command(self, arg):
        prefix = f"curl -d {arg} -u demo:"
        assert redact_text(prefix + "fakepw;date -u +%H:%M") == prefix + MASK + ";date -u +%H:%M"

    def test_quoted_mention_before_the_command_keeps_quotes_balanced(self):
        prefix = 'echo "curl" && curl -d "a&b" -u demo:'
        assert redact_text(prefix + "fakepw;date -u +%H:%M") == prefix + MASK + ";date -u +%H:%M"

    @pytest.mark.parametrize("name", list(FAKE_CURRENT))
    def test_redacts_current_shape(self, name):
        value = FAKE_CURRENT[name]
        out = redact_text(f"captured output with {value} in it")
        assert _leaked(value, out) is None, out
        assert MASK in out

    @pytest.mark.parametrize("prefix,value", CONTEXT_SECRETS)
    def test_redacts_value_by_its_context(self, prefix, value):
        out = redact_text(f"line: {prefix}{value}@host tail" if prefix.endswith("://:") else f"line: {prefix}{value} tail")
        assert value not in out, out
        assert MASK in out

    def test_backstop_catches_a_run_after_an_underscore(self):
        # No known prefix: only the backstop can catch it, and `_` must end a run.
        run = "Zx9Kq2Wm7Pn4Rt6Vb1Yc3Df5Gh8Jk0Ll2Mn4"  # FAKE
        out = redact_text("export VENDOR_SESSION=unknownvendor_" + run)
        assert run not in out and MASK in out

    def test_keeps_the_name_of_a_masked_assignment(self):
        out = redact_text("SECRET_KEY=" + "Fk3" * 8)
        assert out.startswith("SECRET_KEY=") and MASK in out

    def test_redacts_a_pem_private_key_block(self):
        # Real base64 lines carry + and /, which split them into short runs no
        # entropy backstop sees: only a block rule can catch the key.
        body = "MIIEpAIBAAKCAQEA" + "+aB3/" * 9
        pem = "-----BEGIN " + "RSA PRIVATE KEY-----\n" + body + "\n" + "/Xy9+" * 12 + "\n-----END RSA PRIVATE KEY-----"
        out = redact_text(f"key file:\n{pem}\nnext line")
        assert body not in out and "/Xy9+" * 12 not in out
        assert "next line" in out and MASK in out

    def test_redacts_an_unterminated_pem_block(self):
        out = redact_text("-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + "b3Bl" + "+aB3/" * 12)
        assert "+aB3/" * 12 not in out and MASK in out

    def test_a_cut_off_pem_block_keeps_the_text_after_the_key(self):
        # A BEGIN line quoted in a finding, or a capture cut off after a few
        # lines: mask the key's own lines and stop at the first line that is not
        # key material. The next finding must survive, all of it.
        key = "b3Bl" + "+aB3/" * 12  # FAKE
        text = (
            "F1: config loads twice\n"
            "F2: the file starts -----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + key + "\n"
            "F3: README typo\nF4: stale link"
        )
        out = redact_text(text)
        assert key not in out and MASK in out
        assert out.startswith("F1: config loads twice\nF2: the file starts")
        assert out.endswith("\nF3: README typo\nF4: stale link")

    def test_a_begin_line_quoted_with_no_key_after_it_is_left_alone(self):
        text = 'F2: it opens with "-----BEGIN ' + 'RSA PRIVATE KEY-----" and stops\nF3: README typo'
        assert redact_text(text) == text

    @pytest.mark.parametrize("indent", ["", "    "])
    def test_a_quoted_begin_line_keeps_the_text_before_a_later_key(self, indent):
        begin, end = "-----BEGIN " + "RSA PRIVATE KEY-----", "-----END " + "RSA PRIVATE KEY-----"
        key = "+aB3/" * 12
        block = "\n".join(indent + line for line in (begin, key, end))
        prose = f"F2: the file starts with `{begin}`\nF3: README typo\nF4: dead link\n"
        out = redact_text(prose + block + "\nF5: old name")
        assert out.startswith(prose) and out.endswith("F5: old name")
        assert key not in out and MASK in out

    @pytest.mark.parametrize("prefix", ["  ", "> "])
    def test_a_cut_off_indented_or_quoted_key_before_a_whole_one_is_masked(self, prefix):
        begin, end = "-----BEGIN " + "RSA PRIVATE KEY-----", "-----END " + "RSA PRIVATE KEY-----"
        first, second = "+aB3/" * 12, "/Xy9+" * 12
        out = redact_text(f"{prefix}{begin}\n{prefix}{first}\nF3: README typo\n{begin}\n{second}\n{end}")
        assert first not in out and second not in out
        assert "\nF3: README typo\n" in out

    def test_a_cut_off_encrypted_block_is_masked_through_its_headers(self):
        # Proc-Type/DEK-Info headers and the blank line after them must not stop
        # the mask before the key body.
        key = "MIIEpAIBAAKCAQEA" + "+aB3/" * 9  # FAKE
        text = (
            "-----BEGIN " + "RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n"
            "DEK-Info: AES-128-CBC,00112233445566778899AABBCCDDEEFF\n\n" + key + "\nF3: README typo"
        )
        out = redact_text(text)
        assert key not in out and out.endswith("\nF3: README typo")

    def test_a_key_line_with_trailing_spaces_does_not_end_the_mask(self):
        first, second = "b3Bl" + "+aB3/" * 12, "/Xy9+" * 12  # FAKE
        text = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + first + "  \n" + second + "\nF3: README typo"
        out = redact_text(text)
        assert first not in out and second not in out and out.endswith("\nF3: README typo")

    def test_a_cut_off_key_inside_a_json_string_keeps_the_rest_of_the_json(self):
        # Escaped newlines (`\\n`): the mask ends with the key, not with the object.
        key = "b3Bl" + "+aB3/" * 12  # FAKE
        text = '{"key": "-----BEGIN ' + 'PRIVATE KEY-----\\n' + key + '\\n", "note": "F3 README typo"}'
        out = redact_text(text)
        assert key not in out and out.endswith('", "note": "F3 README typo"}')

    @pytest.mark.parametrize(
        "text,value",
        [
            ('{"Authorization": "Bearer ' + "aB3" * 8 + '"}', "aB3" * 8),
            ("{'Authorization': 'token " + "0123456789abcdef" * 2 + "01234567'}", "0123456789abcdef" * 2 + "01234567"),
        ],
        ids=["json", "python-dict"],
    )
    def test_a_quoted_header_name_is_masked_too(self, text, value):
        # How a headers dict prints: the value has no vendor prefix, and is too
        # short or too hex-like for the backstop.
        out = redact_text(text)
        assert value not in out and "Authorization" in out and MASK in out

    def test_preserves_benign_lines(self):
        for line in BENIGN_CURRENT:
            assert redact_text(line) == line, f"over-redacted: {line!r}"

    def test_idempotent_on_current_shapes(self):
        blob = "\n".join(FAKE_CURRENT.values())
        once = redact_text(blob)
        assert redact_text(once) == once


class TestInPlaceRobustness:
    def test_a_file_that_is_not_utf8_is_still_redacted(self, tmp_path):
        secret = FAKE["github_pat"]
        f = tmp_path / "mixed.log"
        f.write_bytes(b"\xff\xfe latin-1 bytes \xe9 then " + secret.encode() + b"\n")
        proc = subprocess.run([sys.executable, str(REDACT_PY), str(f)],
                              capture_output=True, text=True)
        data = f.read_bytes()
        assert secret.encode() not in data and MASK.encode() in data
        assert data.startswith(b"\xff\xfe latin-1 bytes \xe9")  # the other bytes are kept
        assert proc.returncode == 0

    def test_one_failure_does_not_stop_the_rest(self, tmp_path):
        missing = tmp_path / "missing.md"
        later = tmp_path / "later.md"
        later.write_text(f"key {FAKE['openai_key']}\n")
        proc = subprocess.run([sys.executable, str(REDACT_PY), str(missing), str(later)],
                              capture_output=True, text=True)
        assert FAKE["openai_key"] not in later.read_text()
        assert proc.returncode != 0 and "missing.md" in proc.stderr

    def test_a_symlink_is_not_written_through(self, tmp_path):
        target = tmp_path / "target.md"
        target.write_text(f"key {FAKE['openai_key']}\n")
        link = tmp_path / "link.md"
        link.symlink_to(target)
        proc = subprocess.run([sys.executable, str(REDACT_PY), str(link)],
                              capture_output=True, text=True)
        assert link.is_symlink()
        assert target.read_text() == f"key {FAKE['openai_key']}\n"
        assert proc.returncode != 0 and "symlink" in proc.stderr
