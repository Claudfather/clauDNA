# Agent Contract

This is the binding contract for every agent in clauDNA. Adding or modifying an agent means satisfying these rules. The primary CI job runs [`scripts/validate-agents.py`](./scripts/validate-agents.py) through `make check`.

If you want to understand *what* an agent is conceptually, read this file. If you want to know *whether* an agent is valid, run the validator.

---

## 1. File layout

Every agent is a single Markdown file at `agents/<name>.md`. Unlike skills (which live in directories), agents are standalone files — each file is the complete agent definition.

The filename (without `.md`) **must match** the `name` field inside the file exactly. Keep agent definitions directly in `agents/`. The validator discovers immediate `.md` entries only, so it does not detect definitions nested in subdirectories.

---

## 2. Frontmatter

Each agent file begins with YAML frontmatter delimited by `---` lines, followed by a markdown body.

### Required fields

| Field | Type | Rules |
|---|---|---|
| `name` | string | Letters (any case), digits, and hyphens only. Must match the filename (minus `.md`) exactly. Globally unique across the repo. Convention is `kebab-case`. |
| `description` | string | One sentence describing the agent's role. Length: 20–500 characters. Surfaces in the agent picker — keep it specific. |

### Optional fields

| Field | Type | Rules |
|---|---|---|
| `model` | string | Model hint for the agent runtime (e.g. `opus`, `sonnet`, `haiku`). |
| `memory` | string | Memory scope can be `none`, `user`, or `project`. An explicit `Bash` entry in `tools` rules out `memory: user` in foreground and background agents. |
| `tools` | list | List of tool names available to the agent (e.g. `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit`). Must be a YAML list of strings. |
| `background` | boolean | Claude Code background execution hint. The validator checks the type when the value is non-null. |
| `isolation` | string | Claude Code isolation mode. `worktree` runs the agent in a temporary Git worktree. Omit the field to work in the caller's checkout. |
| `omitClaudeMd` | boolean | `true` starts the agent without the caller's `CLAUDE.md` files and memory index, so a rule it has to follow belongs in its own body or in the brief. A `CLAUDE.md` in a subfolder of the working directory still loads when the agent reads a file there. Claude Code 2.1.271 or later; an older one ignores the field. |

### Frontmatter example

```yaml
---
name: code-reviewer
description: "Code quality reviewer. Evaluates implementation for correctness, clean design, test coverage, and maintainability."
memory: none
model: opus
tools:
  - Read
  - Grep
  - Glob
  - Bash
---
```

---

## 3. Body

Codex treats bundled agent files as prompts for read-and-dispatch. The execution host supplies the tools and permissions. See the [Codex role mapping](skills/_shared/codex-tools.md#read-and-dispatch-roles).

The body is markdown. There is no rigid template, but the following conventions hold across the canonical set:

1. **Lead with an H1 heading** that names the agent role.
2. **Purpose section** explaining what the agent does and its boundaries.
3. **Procedure or process section** with the agent's investigation/execution steps.
4. **Key knowledge or reference tables** for domain-specific information (CLI commands, failure modes, platform details).
5. **Best practices** for how the agent should operate.
6. **Example** showing a typical interaction flow.

Minimum body length: 200 characters of non-frontmatter content. Agents shorter than that are stubs and fail validation.

---

## 4. Naming conventions

- Agent names use `kebab-case`: `code-reviewer`, `railway-ops`, `dbt-engineer`.
- Agents that wrap a third-party platform end in `-ops` (SRE persona) or `-analyst` (data persona): `modal-ops`, `neon-analyst`.
- Agents focused on code review end in `-reviewer`: `code-reviewer`, `spec-reviewer`.

Naming is not validator-enforced today — it's a guideline.

---

## 5. Validation

Run locally:

```bash
python scripts/validate-agents.py
```

The validator checks all discovered agent files and returns non-zero on errors. The primary CI job runs it through `make check` (target `check-agents`) on pull request open, synchronize, reopen and label events, and on pushes to `main`.

The agents' summed name and description listing also has a ceiling, `agents` in `scripts/catalog-budget.json`, checked by `scripts/validate-skills.py` (`make check-skills`): an agent added, a description lengthened or a tool list grown raises it in the same PR ([SKILL_CONTRACT.md §5.1](./SKILL_CONTRACT.md), Catalog budget).

---

## 6. Changing this contract

This file is authoritative. If you want to relax, tighten, or add a rule:

1. Update `AGENT_CONTRACT.md` with the new rule and rationale.
2. Update `scripts/validate-agents.py` to enforce it.
3. Run the validator and fix any pre-existing violations.
4. Note the change in `CHANGELOG.md` under the next release.
