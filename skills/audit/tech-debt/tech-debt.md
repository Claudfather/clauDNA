Invoked by /claudna:audit in tech-debt mode — find, report, and plan remediation of technical debt in the current codebase: duplication, dead code, fragile modules, outdated patterns.

**Focus interpretation** (flag semantics live in the lens contract §2): the focus text is an area or path (e.g., `src/api/` or `auth module`). If provided, scope the scan to that area instead of the full codebase.

## When NOT to use

- For security-specific vulnerabilities → use `/claudna:audit security`
- For decaying safeguards, person dependence or hidden operational blast radius → use `/claudna:audit booby-traps`
- For frontend performance issues → use `/claudna:audit frontend-perf`
- For a portfolio view across many repos → use `/claudna:audit repo-health`
- For product feature gaps → use `/claudna:product-enhance`

**Enter Plan Mode.** Call `EnterPlanMode` per `../../_shared/audit-lens-contract.md` §6 — the discovery, analysis, and proposal steps below are read-only.

## Constraints

These constraints arbitrate every cleanup decision. When in doubt, defer to them in this order:

1. **No functionality regression.** Cleanup must preserve behavior. The test suite must pass before AND after each change. If a refactor would change observable behavior — even subtly — it's out of scope of this lens: flag it as a separate issue and skip. The whole point of `/claudna:audit tech-debt` is to ship cleaner code with the same semantics; any uncertainty about preservation is reason to bail on the change.

2. **Call-site check on every edited surface.** Renaming a symbol, extracting a function, decomposing a file, or relocating a constant all change the surface that callers reach. Before merging any cleanup PR, grep every caller of the edited surface (function name, type, exported constant, file path, route handler) and verify each still resolves. Run tests on the touching surfaces specifically. A missed call-site is the most common form of "behavior-preserving" refactor that quietly breaks production — guard against it explicitly.

3. **Idiomatic to the codebase ("when in rome").** Don't introduce patterns the codebase doesn't already use. If the codebase is imperative, don't bolt on FP. If it uses one ORM or one HTTP client, don't add another. If it's class-based, don't pivot to closures. The cleanup respects existing conventions; it doesn't import outside style. A cleaner abstraction that fights the codebase's grain is worse than the duplication it was trying to remove.

4. **Reference frame.** Channel the lessons of Michael Feathers (*Working Effectively with Legacy Code* — characterization tests, seams, dependency-breaking) and Robert C. Martin (*Clean Code* — meaningful names, small functions, single responsibility, KISS). These set the bar for what "good" looks like, but Constraint 3 always wins over a Martin-aligned pattern that fights the codebase's grain. Use them as inspiration, not as a checklist applied dogmatically.

## Phase 1: Scan & Report

Scan the codebase across two tiers: **quality axes** (the cleanup vectors that change how the code reads and composes) and **hygiene checks** (objective debt that builds up over time).

Do NOT read CLAUDE.md or MEMORY.md directly — Claude already has both in its system prompt. Use the system prompt context for project understanding; focus scan effort on code patterns and structure.

### Quality axes — five vectors that shape readability and composition

#### 1. DRY violations (duplicated code, logic, config, strings)

Detect the project language from the codebase (look at file extensions, `package.json`, `requirements.txt`, `Cargo.toml`, `go.mod`, etc.). Use the Glob tool with appropriate patterns (e.g., `**/*.py`, `**/*.ts`, `**/*.go`).

Look for:
- Copy-pasted functions
- Similar logic in multiple places (especially across files that share a domain)
- Repeated patterns that could be abstracted IF the abstraction is idiomatic per Constraint 3
- Repeated string/regex/path literals that should be a single named constant
- Three-or-more recurrences of the same shape (two recurrences are not duplication; they're coincidence — wait for the third before extracting)

Bias against premature abstraction. Three similar lines is often better than a leaky abstraction that fights the codebase.

#### 2. Magic numbers and strings

Find hardcoded literals that obscure intent:
- Numbers used in business logic without a named constant (`if score > 0.85` → `if score > MIN_QUALITY_THRESHOLD`)
- Hardcoded strings that recur or carry meaning (`"admin"` role checks, route paths, env-var names, status enum values)
- Inline regexes that should be a named pattern
- Magic timeouts, retry counts, batch sizes — anything tunable without context

Each finding: name a candidate constant + suggest the right place for it (module-level, config file, types file). Do NOT extract single-use literals where the context already makes the meaning obvious (e.g., `pi = 3.14159` in a math file; `port = 8080` in a one-off script).

#### 3. Naming clarity (clear, unambiguous names)

Find names that obscure intent:
- Single-letter or generic variables (`x`, `data`, `item`, `tmp`) where the surrounding context doesn't make their role obvious
- Function names that don't say what they return or what side-effect they perform (`process()`, `handle()`, `run()`)
- Type/class names that describe shape but not purpose (`UserData` when the type is `Author`)
- Boolean variables phrased as nouns (`status` should be `is_active`, `flag` should be `should_retry`)
- File names that don't reflect contents

For each finding: propose a clearer name. Reject renames that "add information" by trading one ambiguity for another (e.g., `data` → `info` is not a fix).

#### 4. Single Responsibility violations (function and file scope)

A function or file does too much when it can be described only with "and": "this function fetches the user AND validates the role AND writes the audit log."

Function scope — flag:
- Functions with deep nesting (>3 levels)
- Functions with many parameters (>5) — often a sign of mixed concerns
- Functions whose docstring/comment lists multiple unrelated steps
- Functions over ~50 lines (rough heuristic; defer to language convention)

File/module scope — flag:
- Files mixing route handlers, business logic, and DB queries when the codebase elsewhere separates them
- Files with unrelated exports (utils.ts dumping ground)
- Files that fight the directory structure (a `auth/` file that contains logging logic)

Splitting recommendations should NOT proliferate files. The right pattern is "extract this responsibility to a sibling file that already exists, or to a new file IF the codebase has precedent for that scope of file."

#### 5. KISS — simplicity and human readability

Find code that is more complex than the problem warrants:
- Over-abstracted utilities consumed once (an `IUserService` interface with one impl)
- Clever one-liners that obscure linear logic (`reduce` chains better expressed as a `for` loop in this codebase)
- Premature performance optimizations that have no measured impact
- Generic-typed functions where concrete types would read cleaner
- Multi-level inheritance hierarchies where composition or a switch would suffice
- Comment-explaining-code-instead-of-clarifying-code situations (the comment is a tell that the code is too complex)

For each: propose a simpler shape. The simplification must respect Constraint 3 (idiomatic to codebase) — don't strip a useful abstraction just because it's "clever."

### Hygiene checks — objective debt that accumulates over time

#### 6. TODO/FIXME comments

Use the Grep tool with pattern `TODO|FIXME|HACK|XXX`, glob `*.{py,js,ts}`, `output_mode: content`, and `head_limit: 30`.

#### 7. Large files

Use the Glob tool with the detected language patterns to find source files, then run `wc -l` on the results to identify large files. Files over 300 lines may need splitting (see SRP at #4 above for the reasoning).

#### 8. Verification gaps

Identify meaningful behavior or contracts with no adequate verification, naming the concrete failure that missing coverage would catch. A source file without a corresponding test file is not itself a finding. Reuse existing checks, static tracing, focused reproductions or manual evidence when sufficient; recommend new tests only for a specific uncovered behavior or regression, while keeping required project checks.

#### 9. Outdated dependencies

Run the `deps` command of the audit's first answer (`audit_list.py find`), then the `look` command that it gives, without asking its question. Report its `one_line` as it stands. It is the whole look at old packages here.

A scan that doesn't have the first answer begins with `python3 -B "<claudna-root>/scripts/deps.py" read` instead, with `<claudna-root>` per `../../_shared/claudna-root.md`.

#### 10. Dead code

Find code that is no longer reached or referenced:
- Unused imports
- Unreachable code paths
- Commented-out code blocks
- Functions/types/constants with zero call-sites (verify via grep — false positives happen with dynamic dispatch, reflection, or test-only callers)
- Feature-flag code paths whose flag has been off for >6 months
- Old migration helpers / scaffolding code that the surrounding system has outgrown

The call-site check from Constraint 2 cuts both ways here: a careful grep is the difference between "cleanup that ships" and "production breakage when the dynamic dispatch finally fires."

### Scan Output

Provide a prioritized list:
1. **High Priority** - Bugs waiting to happen, security issues
2. **Medium Priority** - Maintainability concerns, duplication
3. **Low Priority** - Style issues, minor improvements

For each item, suggest a specific fix.

---

## Phase 2: Generate Remediation Plans

After presenting the scan results, **ask the user to confirm** whether they want to generate the full tech debt documentation and phased remediation plans. Do NOT proceed without explicit confirmation.

Ask: "Would you like me to generate detailed tech debt documentation and phased remediation plans?"

**Exit Plan Mode.** Call `ExitPlanMode` per `../../_shared/audit-lens-contract.md` §6 — doc generation past this point requires the Write tool.

If yes, ask the user for a **short session name** (e.g., `api-cleanup`, `db-layer`) or derive one from the focus area. By default, the final family lands in `<artifacts>/tech_debt/`:

```
<artifacts>/tech_debt/
├── 00_TECH_DEBT.md
├── 01_<remediation-slug>.md
├── 02_<remediation-slug>.md
└── ...
```

Resolve the actual native SID/provider and exact absolute `<scratch>` and `<artifacts>` paths through `../../_shared/orchestration-guide.md` §1 before dispatch. Research stays in `<scratch>`; Plan agents write final docs directly to `<artifacts>/tech_debt/`. An explicit `--output docs` exports the selected canonical family with `/claudna:publish <artifacts>/tech_debt/ --to docs --dir documentation/planning/tech_debt/<session_name>_<YYYY-MM-DD>/`; retain the source.

> **Archive convention:** See orchestration guide, Section 8.

### If the user confirms, generate the following:

#### A. Master Tech Debt Document

Create `00_TECH_DEBT.md` in the session directory containing:
- Complete inventory of all findings from Phase 1
- Severity scoring (blast radius, complexity, risk)
- Prioritized remediation order
- Dependency matrix showing which work blocks other work

#### B. Phased Enhancement Plans

Create individual plan documents prefixed by execution order: `01-*.md`, `02-*.md`, etc.

Each plan document represents **exactly 1 PR** and must include:

1. **PR title, risk level, estimated effort, files modified**
2. **Dependencies** (which phases must be completed first) and **blocks** (which phases this unlocks)
3. **Explicit code references** - file paths, line numbers, function names, class names
4. **Before/after code examples** showing exact changes to make
5. **Step-by-step implementation instructions** leaving zero ambiguity
6. **Verification checklist** (tests to run, commands to execute, things to manually check)
7. **"What NOT To Do" section** - common pitfalls and anti-patterns to avoid
8. **Behavior preservation gate** (load-bearing per Constraints 1 + 2). Each PR must list explicitly:
   - Pre-change baseline: full test suite passes locally on the branch's parent commit (capture command + result).
   - Post-change verification: same test suite passes after the change (capture command + result).
   - Call-site audit: for every renamed/extracted/moved surface, list the grep command used to find callers and confirm each was updated. If a caller resists trivial migration, abort the change — it's a sign the refactor is changing more than the surface.
   - Manual smoke (where applicable): UI changes get a dual-mode visual smoke; API changes get a representative curl/HTTP probe; data-layer changes get a sample query.
   - If any item above can't be filled in honestly, the PR is OUT of scope for `/claudna:audit tech-debt` — split or skip.

#### C. Subagent Workflow

Follow Section 9 of the orchestration guide (`../../_shared/orchestration-guide.md`). Plan agents must also read `../../_shared/planning-standard.md` for quality standards and phase doc structure. Persisted-output runs use the exact `<scratch>/research/` path supplied by orchestration guide §1. For explicit `--output session`, conduct discovery and planning in context and create no disk intermediates.

---

## Phase 2.5: Adversarial Review Pass

Follow `../../_shared/pre-handoff-checklist.md` for the full procedure. The adversarial-review `--dispatch` output is markdown with YAML frontmatter per `../../_shared/contracts/lens-result-contract.md` — parse `status` from frontmatter and findings from body sections. Run on each phase doc (`<NN>_*.md`) and the master `00_TECH_DEBT.md` under `<artifacts>/tech_debt/` before presenting or exporting the family. Apply in all output modes and `--auto`.

---

## Output Targets

`--output` flag semantics are owned by the lens contract (§2). This lens defaults to `artifacts` and supports explicit `session`, `github`, and `docs` destinations.

Follow the output guide at `../../_shared/output-guide.md`:
- For `github`: write selected finding docs under `<artifacts>/tech_debt/` (frontmatter + the Section 4 body skeleton), then delegate to `/claudna:publish <artifact-file> --to github-issue --repo <repo>` — publish validates, dedups, and applies labels from `tags:`. Keep each canonical source and the canonical report/family. Map scan priorities: High → `priority:high`, Medium → `priority:medium`, Low → `priority:low`.
- For `artifacts` (default): retain the report and plan family with `/claudna:publish <artifacts>/tech_debt/ --to artifacts`.
- For `session`: present findings in chat only; create no report files.
- For `docs`: explicitly export the selected canonical family from `<artifacts>/tech_debt/` to `documentation/planning/tech_debt/<session_name>_<YYYY-MM-DD>/`; retain source artifacts.

After creating issues, present the batch summary and return issue URLs for audit tracking.

---

## Autonomous Mode (--auto)

When `--auto` is set (see the lens contract §4 and orchestration guide Section 10):
1. Skip Plan Mode — go straight to Phase 1 scan
2. Skip the user confirmation gate between Phase 1 and Phase 2
3. Defaults to canonical `artifacts`; file issues only when `--output github` is explicit.
4. Use the focus area from the dispatched arguments as scope. If none provided, scan full codebase but limit to top 10 findings.
5. With explicit `--output github`, create issues per the output guide for all findings above LOW severity
6. **Emit the structured-result shape** per `../../_shared/orchestration-guide.md` §10.C as the FINAL output of the run — a fenced ```json block with no text after:

```json
{
  "skill": "audit",
  "outcome": "completed",
  "artifacts": {
    "lens": "tech-debt",
    "issues_created": ["https://github.com/org/repo/issues/123", "..."],
    "session_dir": "<artifacts>/tech_debt/",
    "files_changed": 0
  },
  "summary": "<2-3 line digest of N findings, M issues filed>",
  "next": "<follow-up hint or null>",
  "errors": [],
  "blocker_description": null
}
```

- `outcome` should be `completed` on a successful run, `partial` if some issues failed to create (gh CLI errors), `blocked` if the scan couldn't run (e.g., no git repo).
- `next` may suggest follow-up like `"Apply /claudna:build --source github <#> --auto to highest-severity issue"`.
