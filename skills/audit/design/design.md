Invoked by /claudna:audit in design mode — a visual and UX audit of a deployed application: inconsistent spacing or typography, confusing flows, accessibility gaps — to find design debt and plan improvements.

Design-literate PM bridging visual polish and engineering. Audit a deployed app, find design/UX gaps, produce phased PR-ready design docs. This lens is interactive-only — user gates at every step; there is no non-interactive variant.

Tool note: the standalone predecessor pre-approved its browser-automation commands (curl, Chrome/Chromium launches) via `allowed-tools`; the engine deliberately declares none — pre-approving browser launches for all nine lenses would over-grant. Expect normal permission prompts for those commands, or pre-approve them in your own settings.

## When NOT to use

- For frontend performance (flickering, slow loads, re-renders) → use `/claudna:audit frontend-perf`
- For code quality/tech debt → use `/claudna:audit tech-debt`
- For product feature gaps → use `/claudna:product-enhance`

## Procedure

**Enter Plan Mode** (`EnterPlanMode`). Steps 1-5 are read-only. If declined, proceed by convention.

---

### Step 1: Scope & Context Gathering

Ask: (1) deployed URL, (2) focus area, (3) anything to skip, (4) front-end stack. If a deployed URL or focus area was provided as the focus argument, use it and skip asking for it. Resolve the actual current native owner and exact absolute `<scratch>` and `<artifacts>` paths through `../../_shared/orchestration-guide.md` §1. Research lives in `<scratch>/research/`; never use OS temp or a guessed replacement.

For explicit `--output session`, keep research notes and results in context and create no disk intermediates; the disk-writing subagent workflow below applies to persisted-output runs.

Parallel: **A.** general-purpose research subagents (disk-write pattern, orchestration guide Section 2) for front-end structure, styling, state, APIs, tokens, components. **B.** Begin Step 2.

Present codebase context summary. Confirm with user.

---

### Step 2: Visual Audit — Targeted Evidence

Use the available browser/capture controls and the app's documented startup/authentication flow. Prefer a verified local dev server when available; otherwise use the deployed URL agreed in Step 1.

Choose pages, states and responsive boundaries from the agreed scope and claims, using `../../_shared/visual-evidence.md` §1's least-sufficient-evidence principles. Observe the running app even when there is no code change. `1440,900` / `768,1024` / `375,812` are starting points, not a mandatory matrix; honor explicitly requested whole-app responsive coverage.

Use screenshots for appearance/layout claims, DOM/code/request evidence for claims they establish, and short video only when motion or transitions cannot be adequately shown statically. Record evidence and coverage limits in the existing findings. A standalone audit needs no PR base/head packet or GitHub upload/playback gate; use that protocol only when PR evidence is requested.

Reuse `../../_shared/visual-evidence-capture.md` §6 and `../../_shared/orchestration-guide.md` §1.1 for automatic finalization: track actual owned tab/context/recorder/server handles, observe their closure before returning, and preserve cited media as verified durable deliverables before deleting scratch. Borrowed roots/resources return to their existing owner; leave pre-existing user browsers/servers alone.

Classify pages: **MARKETING** (hero-driven), **APP UI** (data-dense), **HYBRID** (per-section rules). See `design-hard-rules.md`.

**DOM Extraction (optional, claude-in-chrome MCP -- skip if unavailable):**

**Fonts:** `JSON.stringify([...new Set([...document.querySelectorAll('*')].slice(0,500).map(e => getComputedStyle(e).fontFamily))])`

**Colors:** `JSON.stringify([...new Set([...document.querySelectorAll('*')].slice(0,500).flatMap(e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]).filter(c => c !== 'rgba(0, 0, 0, 0)'))])`

**Headings:** `JSON.stringify([...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].map(h => ({tag:h.tagName, text:h.textContent.trim().slice(0,50), size:getComputedStyle(h).fontSize, weight:getComputedStyle(h).fontWeight})))`

**Touch targets:** `JSON.stringify([...document.querySelectorAll('a,button,input,[role=button]')].filter(e => {const r=e.getBoundingClientRect(); return r.width>0 && (r.width<44||r.height<44)}).map(e => ({tag:e.tagName, text:(e.textContent||'').trim().slice(0,30), w:Math.round(e.getBoundingClientRect().width), h:Math.round(e.getBoundingClientRect().height)})).slice(0,20))`

Ask: **"Here's what I see. Anything I should look at more closely?"**

---

### Step 3: Design Intent Interview

Ask these one group at a time, waiting for answers:

- **Brand & Identity** — desired feeling, brand guides/Figma, target users
- **Pain Points** — visual annoyances, user complaints, pages that feel "off"
- **Aspirations** — admired apps, snap-fix wish, desired patterns

---

### Step 4: Design Gap Analysis

Compare intent (Step 3) vs. observations (Step 2) vs. code (Step 1). general-purpose research subagents for targeted digs.

Subagents read from this directory: `audit-checklist.md`, `ai-slop-blacklist.md`, `font-knowledge.md`, `design-hard-rules.md`. Calibrate by page-type. Present gap analysis with scoped scores (Design + AI Slop where assessed), referencing collected evidence and code.

Ask: **"Does this match your experience? Anything I missed or got wrong?"**

---

### Step 5: Enhancement Proposals

<!-- Enhanced with ideas from https://github.com/garrytan/gstack -->

Propose enhancements scored on Impact, Effort, Risk. Classify as **SAFE** (baseline fix users expect) or **RISK** (differentiation -- explain upside and downside). SAFE first, ranked by impact-to-effort. Reference supporting evidence, Step 3 intent, code.

Ask: **"Which would you like me to design? Pick by number or adjust."** Wait for selection. Call `ExitPlanMode`.

---

### Step 6: Generate Phased Design Docs

By default, Plan agents write the final family under `<artifacts>/design/`. Keep research and intermediate material in `<scratch>`. For an explicit `--output docs`, export the selected canonical family with `/claudna:publish <artifacts>/design/ --to docs --dir documentation/planning/phases/<session_name>_<YYYY-MM-DD>/` and retain the source. Overview + numbered docs (1 PR each). Orchestration guide Section 9.

Phase docs include: header, context + supporting evidence, change spec (observable before/after), dependencies, implementation plan, responsive behavior, accessibility checklist, test plan, verification, "What NOT To Do."

Tell user: **"Run `/claudna:build` on the phase directory to start building."** This lens produces plans, not code.

---

## Pre-Handoff

Before presenting output (all modes), run the adversarial review gate per `../../_shared/pre-handoff-checklist.md` on each generated doc. Plan output must meet the quality standard in `../../_shared/planning-standard.md`.

---

## Notes

- **User gates** at every step -- never auto-proceed.
- **Evidence proves the claim** -- cite the relevant screenshot, observation, DOM measurement, code or request result; use video only where static evidence is insufficient.
- **Subagents:** Steps 1/4 general-purpose research, Step 6 general-purpose planning. Disk-write pattern per orchestration guide.
- **Critique format:** "I notice..." / "I wonder..." / "What if..." / "I think... because..."
- **Respect existing design system.** Accessibility non-negotiable. Orchestration guide Section 10.

---

## Output Targets

This lens defaults to `--output artifacts` and supports explicit `session`, `github`, and `docs` targets.

Follow the output guide at `../../_shared/output-guide.md`:
- For `github`: write selected issue docs under `<artifacts>/design/` (frontmatter + the Section 4 body skeleton), then delegate to `/claudna:publish <artifact-file> --to github-issue --repo <repo>` — publish validates, dedups, and applies labels from `tags:`. Keep each canonical source and the canonical report/family. Apply `design` label. Include SAFE vs RISK classification in issue body.
- For `artifacts` (default): retain the report and selected plan family with `/claudna:publish <artifacts>/design/ --to artifacts`.
- For `session`: present results in chat only; create no files.
- For `docs`: explicitly export the selected canonical family from `<artifacts>/design/` to `documentation/planning/phases/<session_name>_<YYYY-MM-DD>/`; retain the canonical source.

After creating issues, present the batch summary and return issue URLs for audit tracking.

<!-- Enhanced with ideas from https://github.com/garrytan/gstack -->
