"""Unit tests for behavioral validation checks.

Tests the three behavioral validators added for issue #25:
1. --output github must reference output-guide.md
2. --auto must not contain AskUserQuestion
3. allowed-tools entries should be referenced in body (warnings)
"""

from __future__ import annotations

import sys
import tempfile
import importlib.util
from pathlib import Path

# Add scripts/ to path so skill_checks is importable
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from skill_checks import (
    check_allowed_tools_usage,
    check_auto_no_ask_user,
    check_description_grammar,
    check_description_trigger_convention,
    check_no_raw_gh_commands,
    check_output_github_reference,
    check_skill_references,
    check_structured_result_emission,
    collect_skill_reference_errors,
    validate_skill_md,
    warn_skill_md,
    validate_allowed_tools,
)


_integration_spec = importlib.util.spec_from_file_location(
    "integration_test", REPO_ROOT / "scripts" / "integration-test.py"
)
integration_test = importlib.util.module_from_spec(_integration_spec)
_integration_spec.loader.exec_module(integration_test)


def test_allowed_tools_parser_semantics_are_shared_with_integration():
    # Scalar blank fields are ignored; list blanks remain validator errors and
    # non-string list entries retain their indexed diagnostic.
    assert validate_allowed_tools("Bash, , Read") == []
    assert validate_allowed_tools(["Bash", " "]) == ["allowed-tools: unparseable entry ''"]
    assert validate_allowed_tools(["Read", 7]) == ["allowed-tools[1] must be a string, got int"]
    assert integration_test.extract_tool_names("Bash, , Read") == ["Bash", "Read"]
    assert integration_test.extract_tool_names(["Bash", " ", 7]) == ["Bash"]


def test_integration_unknown_tool_remains_warning_not_error():
    errors, warnings = integration_test.check_tool_names(
        "example", {"allowed-tools": "Bash, FutureTool"}
    )
    assert errors == []
    assert warnings == ["unknown tool `FutureTool` in allowed-tools (may be valid if newly added)"]


def test_integration_requires_consistency_keeps_external_cli_warning():
    errors, warnings = integration_test.check_requires_consistency(
        "example", {"allowed-tools": "Bash(git status), Bash(toolx --version)"}, ""
    )
    assert errors == []
    assert warnings == [
        "allowed-tools references external CLI(s) ['toolx'] but no `requires` field declared"
    ]


# --- check_output_github_reference ---


class TestOutputGithubReference:
    def test_no_argument_hint(self):
        fm = {"name": "test-skill", "description": "Use when testing."}
        assert check_output_github_reference(fm, "some body text") == []

    def test_no_output_github_in_hint(self):
        fm = {"argument-hint": "[--auto] [focus-area]"}
        assert check_output_github_reference(fm, "some body text") == []

    def test_output_github_with_reference(self):
        fm = {"argument-hint": "[--output github|session]"}
        body = "See output guide (`skills/_shared/output-guide.md`)."
        assert check_output_github_reference(fm, body) == []

    def test_output_github_without_reference(self):
        fm = {"argument-hint": "[--output github|session]"}
        body = "This skill does stuff but never mentions the guide."
        errors = check_output_github_reference(fm, body)
        assert len(errors) == 1
        assert "output-guide" in errors[0]

    def test_output_github_partial_reference(self):
        fm = {"argument-hint": "[--auto] [--output github|session]"}
        body = "Follow the output-guide for formatting."
        assert check_output_github_reference(fm, body) == []

    def test_argument_hint_not_string(self):
        fm = {"argument-hint": 123}
        assert check_output_github_reference(fm, "body") == []


# --- check_auto_no_ask_user ---


class TestAutoNoAskUser:
    def test_no_argument_hint(self):
        fm = {"name": "test-skill"}
        assert check_auto_no_ask_user(fm, "AskUserQuestion is here") == []

    def test_no_auto_in_hint(self):
        fm = {"argument-hint": "[--output github]"}
        body = "Step 1: AskUserQuestion to confirm."
        assert check_auto_no_ask_user(fm, body) == []

    def test_auto_without_ask_user(self):
        fm = {"argument-hint": "[--auto] [--output github|session]"}
        body = "This skill runs non-interactively. No questions asked."
        assert check_auto_no_ask_user(fm, body) == []

    def test_auto_with_ask_user(self):
        fm = {"argument-hint": "[--auto] [focus-area]"}
        body = "Step 3: Use AskUserQuestion to confirm scope."
        errors = check_auto_no_ask_user(fm, body)
        assert len(errors) == 1
        assert "AskUserQuestion" in errors[0]
        assert "--auto" in errors[0]

    def test_argument_hint_not_string(self):
        fm = {"argument-hint": 42}
        assert check_auto_no_ask_user(fm, "AskUserQuestion") == []


# --- check_structured_result_emission ---


class TestStructuredResultEmission:
    def test_auto_without_structured_result_fails(self):
        fm = {"argument-hint": "[--auto] [scope]"}
        body = "# Test\n\nSkip Plan Mode and do things.\n"
        errors = check_structured_result_emission(fm, body)
        assert len(errors) == 1
        assert "structured-result" in errors[0]

    def test_auto_with_structured_result_mention_passes(self):
        fm = {"argument-hint": "[--auto]"}
        body = "# Test\n\nEmit the structured result JSON block.\n"
        assert check_structured_result_emission(fm, body) == []

    def test_auto_with_hyphenated_structured_result_passes(self):
        fm = {"argument-hint": "[--auto]"}
        body = "# Test\n\nEmit the structured-result shape per §10.C.\n"
        assert check_structured_result_emission(fm, body) == []

    def test_auto_with_section_reference_passes(self):
        fm = {"argument-hint": "[--auto]"}
        body = "# Test\n\nSee `skills/_shared/orchestration-guide.md` §10.C for shape.\n"
        assert check_structured_result_emission(fm, body) == []

    def test_no_auto_skips_check(self):
        """Skills that don't declare --auto are not required to emit structured result."""
        fm = {"argument-hint": "[scope-path]"}
        body = "# Test\n\nNo structured result mention here.\n"
        assert check_structured_result_emission(fm, body) == []

    def test_non_string_argument_hint_skips_check(self):
        fm = {"argument-hint": None}
        body = "# Test\n"
        assert check_structured_result_emission(fm, body) == []


# --- check_no_raw_gh_commands ---


class TestNoRawGhCommands:
    def test_clean_body(self):
        assert check_no_raw_gh_commands({}, "This skill analyzes things and writes a doc.") == []

    def test_raw_gh_issue_create_fails(self):
        body = "Then run: gh issue create --title 'foo' --body 'bar'"
        errors = check_no_raw_gh_commands({}, body)
        assert len(errors) == 1
        assert "gh issue create" in errors[0]
        assert "claudna:publish" in errors[0]

    def test_raw_gh_pr_create_fails(self):
        body = "Create the PR: gh pr create --base main --title 'x'"
        errors = check_no_raw_gh_commands({}, body)
        assert len(errors) == 1
        assert "gh pr create" in errors[0]

    def test_raw_gh_issue_comment_fails(self):
        body = "Post a summary: gh issue comment 123 --body 'done'"
        errors = check_no_raw_gh_commands({}, body)
        assert len(errors) == 1
        assert "gh issue comment" in errors[0]

    def test_raw_gh_pr_comment_fails(self):
        body = "Drop a note: gh pr comment 7 --body 'see review'"
        errors = check_no_raw_gh_commands({}, body)
        assert len(errors) == 1
        assert "gh pr comment" in errors[0]

    def test_delegation_prose_passes(self):
        # A line that names the command but points to publish is delegation guidance.
        body = "Never run `gh issue create` yourself -- delegate to /claudna:publish."
        assert check_no_raw_gh_commands({}, body) == []

    def test_issue_consumption_not_flagged(self):
        # Reading/editing issues (build) is not output publishing.
        body = "Fetch via gh issue view 5; gh issue list --state open; gh label create foo"
        assert check_no_raw_gh_commands({}, body) == []

    def test_allowlisted_skill_passes_via_validate(self):
        # publish/file-github-issue/ship may use gh directly.
        body = "# Publish\n\nCreate it with gh issue create --repo o/r --title t.\n" + "x" * 200
        with tempfile.TemporaryDirectory() as d:
            skill = Path(d) / "SKILL.md"
            skill.write_text(
                '---\nname: publish\ndescription: "Output adapter that publishes docs '
                'to destinations."\n---\n' + body
            )
            errors = validate_skill_md(skill, dir_name="publish")
            assert not any("delegate GitHub output" in e for e in errors)

    def test_non_allowlisted_skill_fails_via_validate(self):
        body = "# Audit\n\nWhen done, gh issue create --repo o/r --title t.\n" + "x" * 200
        with tempfile.TemporaryDirectory() as d:
            skill = Path(d) / "SKILL.md"
            skill.write_text(
                '---\nname: my-audit\ndescription: "Audits the codebase for problems '
                'and reports them."\n---\n' + body
            )
            errors = validate_skill_md(skill, dir_name="my-audit")
            assert any("gh issue create" in e for e in errors)


# --- check_allowed_tools_usage ---


class TestAllowedToolsUsage:
    def test_no_allowed_tools(self):
        fm = {"name": "test-skill"}
        assert check_allowed_tools_usage(fm, "body") == []

    def test_all_tools_referenced(self):
        fm = {"allowed-tools": "Bash(git *), Read, Grep"}
        body = "Use git to commit. Read files. Grep for patterns."
        assert check_allowed_tools_usage(fm, body) == []

    def test_unreferenced_plain_tool(self):
        fm = {"allowed-tools": "Read, Write, Glob"}
        body = "Read the file. Write the result."
        warnings = check_allowed_tools_usage(fm, body)
        assert len(warnings) == 1
        assert "Glob" in warnings[0]

    def test_unreferenced_bash_command(self):
        fm = {"allowed-tools": "Bash(git *), Bash(gh *), Bash(curl *)"}
        body = "Run git log and gh pr create."
        warnings = check_allowed_tools_usage(fm, body)
        assert len(warnings) == 1
        assert "curl" in warnings[0]

    def test_list_format(self):
        fm = {"allowed-tools": ["Bash(git *)", "Read", "Agent"]}
        body = "Use git to check status. Read the file."
        warnings = check_allowed_tools_usage(fm, body)
        assert len(warnings) == 1
        assert "Agent" in warnings[0]

    def test_empty_allowed_tools(self):
        fm = {"allowed-tools": ""}
        assert check_allowed_tools_usage(fm, "body") == []

    def test_bash_pattern_with_path(self):
        fm = {"allowed-tools": 'Bash("/Applications/Google*)'}
        body = "Launch Google Chrome at /Applications/Google Chrome."
        # The command extracted is "/Applications/Google" -- tricky path pattern
        # Should not crash
        check_allowed_tools_usage(fm, body)


# --- Integration: validate_skill_md with behavioral checks ---


class TestValidateSkillMdBehavioral:
    def _write_skill(self, frontmatter: str, body: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, prefix="skill_")
        tmp.write(f"---\n{frontmatter}---\n{body}")
        tmp.flush()
        return Path(tmp.name)

    def test_output_github_error_in_validate(self):
        fm = (
            "name: test-skill\n"
            'description: "Use when you want to test output github validation checks."\n'
            'argument-hint: "[--output github|session]"\n'
        )
        body = "x" * 250  # meets body length, no output-guide reference
        path = self._write_skill(fm, body)
        try:
            errors = validate_skill_md(path, dir_name="test-skill")
            output_errors = [e for e in errors if "output-guide" in e]
            assert len(output_errors) == 1
        finally:
            path.unlink()

    def test_auto_ask_user_error_in_validate(self):
        fm = (
            "name: test-skill\n"
            'description: "Use when you want to test auto mode constraint validation."\n'
            'argument-hint: "[--auto]"\n'
        )
        body = "x" * 200 + "\nUse AskUserQuestion to confirm.\n"
        path = self._write_skill(fm, body)
        try:
            errors = validate_skill_md(path, dir_name="test-skill")
            auto_errors = [e for e in errors if "AskUserQuestion" in e]
            assert len(auto_errors) == 1
        finally:
            path.unlink()

    def test_clean_skill_passes(self):
        fm = (
            "name: test-skill\n"
            'description: "Use when you want to verify a fully compliant skill passes validation."\n'
            'argument-hint: "[--auto] [--output github|session]"\n'
            "allowed-tools: Bash(git diff *), Read\n"
        )
        body = (
            "Run git commands. Read files. See output-guide.md for formatting. "
            "When --auto, emit the structured-result shape per orchestration-guide.md §10.C. "
            + "x" * 200
        )
        path = self._write_skill(fm, body)
        try:
            errors = validate_skill_md(path, dir_name="test-skill")
            assert errors == []
        finally:
            path.unlink()


# --- check_description_grammar ---


class TestDescriptionGrammar:
    def test_clean_trigger_description_passes(self):
        fm = {"description": "Use when tests have race conditions or timing dependencies."}
        assert check_description_grammar(fm, "body") == []

    def test_flag_token_fails(self):
        fm = {"description": "Audits the codebase. Supports --output github and --auto."}
        errors = check_description_grammar(fm, "body")
        assert len(errors) == 1
        assert "--output" in errors[0]
        assert "argument-hint" in errors[0]

    def test_single_flag_token_fails(self):
        fm = {"description": "Use at session end to write a handoff. --auto for headless callers."}
        errors = check_description_grammar(fm, "body")
        assert len(errors) == 1
        assert "--auto" in errors[0]

    def test_spaced_double_hyphen_em_dash_passes(self):
        # " -- " used as an em-dash is prose, not a flag token.
        fm = {"description": "Use when you need dbt commands -- build, test, compile -- against Snowflake."}
        assert check_description_grammar(fm, "body") == []

    def test_unspaced_double_hyphen_prose_passes(self):
        # A double hyphen glued to a preceding word (plan--then-execute, how--to)
        # is prose punctuation, not a flag token; flags start a whitespace-delimited token.
        fm = {"description": "Use when you plan--then-execute multi-step workflows."}
        assert check_description_grammar(fm, "body") == []

    def test_flag_at_description_start_fails(self):
        fm = {"description": "--auto mode runner for headless workflows and pipelines."}
        errors = check_description_grammar(fm, "body")
        assert len(errors) == 1
        assert "--auto" in errors[0]

    def test_missing_description_ignored(self):
        assert check_description_grammar({}, "body") == []

    def test_non_string_description_ignored(self):
        assert check_description_grammar({"description": 42}, "body") == []


# --- check_description_trigger_convention (advisory) ---


class TestDescriptionTriggerConvention:
    def test_use_when_passes(self):
        fm = {"description": "Use when a frontend page has performance symptoms."}
        assert check_description_trigger_convention(fm, "body") == []

    def test_use_at_passes(self):
        fm = {"description": "Use at the end of a session to write a handoff file."}
        assert check_description_trigger_convention(fm, "body") == []

    def test_label_style_warns(self):
        fm = {"description": "Knowledge ingestion -- pull content from external sources."}
        warnings = check_description_trigger_convention(fm, "body")
        assert len(warnings) == 1
        assert "Use " in warnings[0]

    def test_missing_description_ignored(self):
        assert check_description_trigger_convention({}, "body") == []


# --- check_skill_references ---


class TestSkillReferences:
    VALID = {"publish", "build", "review-work"}

    def test_known_reference_passes(self):
        text = "Route the doc via /claudna:publish, then /claudna:build builds it."
        assert check_skill_references(text, self.VALID) == []

    def test_unknown_reference_fails(self):
        text = "Hand off to /claudna:nonexistent-skill for the next step."
        errors = check_skill_references(text, self.VALID)
        assert len(errors) == 1
        assert "nonexistent-skill" in errors[0]

    def test_placeholder_not_matched(self):
        # Authoring docs use /claudna:<skill-name> placeholders; not a real reference.
        text = "Invoke it as /claudna:<skill-name> once created."
        assert check_skill_references(text, self.VALID) == []

    def test_repeated_unknown_reference_deduplicated(self):
        text = "See /claudna:ghost-skill. Then /claudna:ghost-skill again. And /claudna:ghost-skill."
        errors = check_skill_references(text, self.VALID)
        assert len(errors) == 1

    def test_bare_prefix_form_matched(self):
        # `claudna:publish` without the leading slash still counts as a reference.
        text = "The claudna:missing-thing skill handles that."
        errors = check_skill_references(text, {"publish"})
        assert len(errors) == 1
        assert "missing-thing" in errors[0]


# --- collect_skill_reference_errors (target attribution for CI partition) ---


class TestCollectSkillReferenceErrors:
    """Reference errors must carry the TARGET name so validate-skills.py can
    register them as cross-skill errors. Without target attribution, a PR that
    deletes skills/<X>/ marks only X as touched, dangling refs in untouched
    skills demote to warnings, and CI passes exactly when the check matters."""

    def test_returns_target_and_message_pairs(self):
        text = "Hand off to /claudna:ghost-skill next."
        pairs = collect_skill_reference_errors(text, {"publish"})
        assert pairs == [
            (
                "ghost-skill",
                "reference to unknown skill 'claudna:ghost-skill' -- no skills/ghost-skill/ directory",
            )
        ]

    def test_known_reference_yields_nothing(self):
        assert collect_skill_reference_errors("See /claudna:publish.", {"publish"}) == []

    def test_multiple_unknown_targets_sorted_and_deduplicated(self):
        text = "See claudna:zeta and claudna:alpha, then claudna:zeta again."
        pairs = collect_skill_reference_errors(text, {"publish"})
        assert [t for t, _ in pairs] == ["alpha", "zeta"]

    def test_check_skill_references_stays_consistent(self):
        # The legacy string API must remain a pure projection of the pairs.
        text = "claudna:gone-one and claudna:gone-two"
        pairs = collect_skill_reference_errors(text, set())
        assert check_skill_references(text, set()) == [msg for _t, msg in pairs]


# --- validate_skill_md picks up description grammar ---


class TestValidateSkillMdDescriptionGrammar:
    def test_flag_in_description_error_in_validate(self):
        body = "x" * 250
        with tempfile.TemporaryDirectory() as d:
            skill = Path(d) / "SKILL.md"
            skill.write_text(
                '---\nname: test-skill\ndescription: "Use when auditing. Supports '
                '--output github for issues."\n---\n' + body
            )
            errors = validate_skill_md(skill, dir_name="test-skill")
            assert any("--output" in e for e in errors)

    def test_clean_description_no_grammar_error(self):
        body = "x" * 250
        with tempfile.TemporaryDirectory() as d:
            skill = Path(d) / "SKILL.md"
            skill.write_text(
                '---\nname: test-skill\ndescription: "Use when you want a compliant '
                'description with no flag tokens."\n---\n' + body
            )
            errors = validate_skill_md(skill, dir_name="test-skill")
            assert not any("argument-hint" in e for e in errors)


# --- warn_skill_md integration ---


class TestWarnSkillMd:
    def _write_skill(self, frontmatter: str, body: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, prefix="skill_")
        tmp.write(f"---\n{frontmatter}---\n{body}")
        tmp.flush()
        return Path(tmp.name)

    def test_warns_on_unreferenced_tool(self):
        fm = 'name: test-skill\ndescription: "Use when testing."\nallowed-tools: Bash(git *), Agent\n'
        body = "Use git to commit." + "x" * 200
        path = self._write_skill(fm, body)
        try:
            warnings = warn_skill_md(path)
            assert len(warnings) == 1
            assert "Agent" in warnings[0]
        finally:
            path.unlink()

    def test_no_warnings_when_all_referenced(self):
        fm = 'name: test-skill\ndescription: "Use when testing."\nallowed-tools: Bash(git *), Read\n'
        body = "Use git and Read." + "x" * 200
        path = self._write_skill(fm, body)
        try:
            warnings = warn_skill_md(path)
            assert warnings == []
        finally:
            path.unlink()

    def test_missing_file_returns_empty(self):
        path = Path("/tmp/nonexistent_skill_xyz.md")
        assert warn_skill_md(path) == []


def test_orphan_check_reads_the_skill_s_other_files(tmp_path):
    skill = tmp_path / "demo"
    (skill / "lens").mkdir(parents=True)
    (skill / "docs").mkdir()
    (skill / "lens" / "lens.md").write_text("Read `categories.md`, then `docs/docs.md`.\n")
    (skill / "lens" / "categories.md").write_text("x\n")
    (skill / "docs" / "docs.md").write_text("x\n")
    (skill / "lens" / "alone.md").write_text("I am `alone.md`.\n")
    (skill / "help.md").write_text("x\n")
    (skill / "run.sh").write_text("x\n")
    # A sibling wins over the same name at the root, which stays an orphan.
    (skill / "categories.md").write_text("x\n")
    body = "Read `lens/lens.md` and [help](./help.md#top). Run `run.sh`.\n"
    (skill / "SKILL.md").write_text(body)

    errors, warnings = integration_test.check_reference_resolution("demo", skill, body)

    assert errors == []
    assert warnings == [
        "orphaned file: `categories.md` exists but no file of this skill names it",
        "orphaned file: `lens/alone.md` exists but no file of this skill names it",
    ]
