---
name: delegate
user-invocable: true
hosts: [claude-code, codex]
description: "Use when asking another agent for a second opinion, simplification advice, implementation or cleanup."
argument-hint: "[run|status] [task]"
requires:
  - cli: python3
    reason: "Cross-provider launcher. The destination's native Claude or Codex CLI must also be installed and authenticated."
---

# Delegate

Delegate one bounded task. Honor the user's permissions, provider, model, account, billing choices and required procedure.

> **Codex:** Read `../_shared/codex-tools.md` first. Same-host subagents do not cross providers.

## Choose the lens

Infer the lens from the request and announce it. Choose the provider and model separately.

| Lens | Assignment and returned result |
|---|---|
| **Consult** | Read-only advice, including simplification findings. Ask for the answer, reasons, concrete suggestions with locations, and limitations. |
| **Execute** | Bounded implementation in exact owned paths. Return changed paths, behavior, actual check results and remaining limitations. |
| **Simplify** | Apply authorized cleanup to an owned diff without changing behavior. For native Claude `/simplify` from Codex or Grok Build use the pinned Sonnet request below. For generic cleanup omit that field. Keep the procedure and its evidence explicit. |

**For Consult**, pass the findings back with the worker's name. Include unverified suggestions and flag obvious errors separately. The report ends the task unless the caller explicitly requires review or settlement. Never apply advice automatically. Verify a suggestion before making an authorized edit.

A Consult never satisfies a required native `/simplify` or Polish cleanup. If that procedure conflicts with read-only access, report the blocker before launch.

Give the worker the objective, source and scope, behavior to preserve, expected result and time limit. Include required checks. Clarify only a material ambiguity that blocks authorized work.

## Route by native host

For `status`, go directly to Step 2. Route new work by the host running this skill, even when its chat model comes from another provider.

**Same provider.** Use the host's native subagent controls to spawn and wait. Skip the launcher. Consult read-only in the current checkout. Give each editor a clean, exclusive checkout, using /claudna:worktree for isolation as needed. Verify edits and honor the caller's acceptance policy. Report any missing capability or unconfirmed completion. A subagent alone cannot satisfy a required native command.

**Cross-provider.** Use the launcher below.

| Native coordinator | Eligible worker | Model |
| --- | --- | --- |
| Claude Code | Codex | Requested Codex model or a suitable Codex default |
| Codex | Claude Code | Requested Claude model or a suitable Claude default |
| Grok Build | Claude Code or Codex, whichever is available | Honor the requested model on its provider. Otherwise choose for the task. |

Check [native availability](native-clis.md#route-independently-of-the-lens) only for eligible workers. Choose one that meets the brief, using verified cost as a tie-breaker. If none qualify, report what is missing. Never switch providers after submission to resolve a failure or unknown exit.

For example, Grok Build can send an unpinned consult to Claude when Codex has exhausted its quota. A request for a specific Codex model still requires that model.

## Procedure

1. Resolve the actual plugin root per `../_shared/claudna-root.md` and read `native-clis.md`. Reuse standing authorization within its scope. Never switch accounts or models automatically, opt into API billing, widen worker permissions or retry a submitted job.
2. Verify the current coordinator. For `status`, use `scripts/delegate.py status --parent <sid>` for a verified parent or `scripts/delegate.py status --host grok-build` in the Agents Window. Neither contacts a worker.

   - **Claude Code** — confirm the native `(agent_cli, session_id)` receipt with `/claudna:session show`.
   - **Codex** — run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight` in the current session's shell. Use the returned `parent_sid` and `parent_provider` only on `ready`.
   - **Grok Build Agents Window** — in this conversation's local agent shell, run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight --host grok-build`. For a pinned provider or model, add `--provider claude` or `--provider codex`. On `ready`, use the returned `parent_sid` and `parent_provider`. Choose one worker from `available` using the table above. Check any known quota or model limits before launch. See [Grok Build](native-clis.md#grok-build-agents-window) for the source pilot and CLI discovery.

   Never borrow another host's identity, choose the latest session or infer identity from cwd. If the coordinator cannot be verified, report the exact missing capability and that no worker launched. Preserve the brief for handoff.

   For Codex `parent_not_captured` with `capture_state: absent`, say “Delegate stopped before launching Claude because clauDNA has no session record for this Codex thread.” Check the native hook listing if available. If it marks the installed clauDNA `session-store.sh --host codex SessionStart` hook as modified or untrusted, add “Codex requires a fresh approval for clauDNA’s SessionStart store hook in `/hooks` before it can capture new sessions.”

3. List nonempty `owned_paths` relative to the caller's root. For Consult, name the files to inspect, set `read_only: true` and omit `native_simplify`. Readers can share a checkout. For editors, [prepare isolated worktrees](native-clis.md#parallel-edits) once from the calling checkout if edits run in parallel, the caller is dirty or the parent will continue working. A lone editor may reuse a clean, exclusive workspace. Keep the pinned native simplification route separate.
4. Feed one JSON request to `python3 -B -S <claudna-root>/scripts/delegate.py run --request -`: `parent_sid`, `parent_provider`, `provider`, `cwd`, `owned_paths` (list), `task`, `model` (explicit name or null for native default), `deadline_seconds` (1–3600), `workspace_owned: true`, `read_only` (boolean). Use the host transport below; serialize task data as JSON, never interpolate it into an executable shell command. For each isolated editor keep `cwd` set to the caller and pass a **different** returned `worktrees[i]` object verbatim as `prepared`. State provider/model, owned paths and check before launch. The host's actual process timeout must exceed `deadline_seconds`; a tool yield must retain the process handle. Preserve required controls; denied required actions block acceptance.
5. Launch independent requests concurrently. Retain each process handle and wait for observed exit before writing to that worker's checkout. Never replace a worker after a tool yield or timeout. `completed` means native completion only. Review `permission_denials`. Report blocked work and unexpected changes. For Consult, confirm the checkout stayed unchanged, including untracked files. **Ordinary advice goes straight to Step 7.** For edits, inspect **all** changes against the base, including untracked files. Verify scope and behavior. Reuse checks only for the tested source. Do not add tests merely to pin implementation text.
6. **For editing jobs or explicitly required settlement**, follow the caller's acceptance policy. Never accept a denied required action unless its permitted result was independently verified. Record the parent decision per job using `scripts/delegate.py settle --request -` with concrete check evidence and the disposition of any denials. If settling mixed advice, state which findings were verified and what was excluded. Worker prose is not approval. Verify the decision and cleanup with `status --parent <sid>`. Preserve failed or partial edits.
7. Report worker outcome, any decision and launcher cleanup separately. Bookkeeping is cleaned automatically, with retry on workflow entry/session start. Keep an unresolved worker’s workspace protected until ownership is resolved. Return to the caller's next step. Delegate never opens a PR, merges or repeats cleanup.

## Native Claude simplification

For an explicitly requested native pass, add `"native_simplify":{"base":"<full base commit>","head":"<full HEAD>"}` to Step 4. Use `provider: claude`, `model: sonnet`, `read_only: false` from Codex or Grok Build. Specify the exact changed paths and behavior to preserve. Omit slash commands from `task`. The launcher invokes the command and permits its four reviewers only on this route.

Require the matching `native_simplify` receipt with `reviewer_input: full_patch` in addition to Step 5. Verify the edits, inspect all changed paths and settle independently. A successful generic worker or a prose assertion gives no cleanup credit. Missing evidence leaves the requested operation unresolved. Preserve existing edits and reconcile the first job before any new attempt. See [native evidence](native-clis.md#simplification-capability).

## Host input transport

**Before submission**, use the normal coordinator sandbox when it can run the worker. If the outer sandbox blocks native startup and the user authorized a [one-time launch approval](native-clis.md#one-time-launch-approval), request native review of the exact `run --request -` command and its JSON input. Keep the worker's own restrictions. Approval covers that invocation alone. Run checks and any required settlement separately under normal permissions.

Use the host's exposed stdin or write-to-process control and retain the returned handle. For a shell without direct stdin, including Claude Code's Bash tool, use a **single-quoted here-document** containing the serialized request on **one physical JSON line**. Encode embedded newlines and control characters inside JSON strings. Quoting the delimiter disables shell expansion.

For example, a Codex parent requesting Sonnet findings on CSV quoting can send this request.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" run --request - <<'CLAUDNA_DELEGATE_JSON'
{"parent_sid":"<actual-parent>","parent_provider":"codex","provider":"claude","cwd":"/absolute/task-workspace","owned_paths":["src/csv.py","tests/test_csv.py"],"task":"Suggest simpler CSV quoting. Preserve empty fields and embedded quotes. Return file:line findings only.","model":"sonnet","deadline_seconds":300,"workspace_owned":true,"read_only":true}
CLAUDNA_DELEGATE_JSON
```

For example, “Sonnet suggests combining the guards at `src/csv.py:2–5` and removing quote escaping at lines 6–8. I haven’t checked the first suggestion. The second would break the embedded-quote test at `tests/test_csv.py:6`.”

### Settlement for an editing job

Settlement writes the parent's session store. A launch approval does not grant settlement access. If Claude Code's sandbox blocks that write, follow [one-command settlement review](native-clis.md#recording-the-parent-decision). Use the same single-line JSON transport with your actual checks and results.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" settle --request - <<'CLAUDNA_DELEGATE_EVIDENCE'
{"parent_sid":"<actual-parent>","job_id":"<actual-edit-job>","decision":"accepted","evidence":"Only src/parser.py changed. Reviewed the guard refactor. All 12 parser tests passed, including malformed input. No denials."}
CLAUDNA_DELEGATE_EVIDENCE
```

## Limits

Each run owns one foreground worker. An editor needs exclusive access to its checkout, including aliases and subdirectories. Track each job separately. No native resume, recursive delegation, automatic integration, recovery archives or heuristic reaper. Path ownership is an assignment, not a sandbox. `read_only` restricts local built-in tools or the local filesystem sandbox; native MCP/connectors and hooks retain their existing permissions. It does not guarantee external read-only access. Tasks requiring stronger external isolation are unsupported unless native policy already supplies it. Provider history is neither copied nor deleted; no direct vault writes. Useful lessons use `/claudna:capture` or existing session harvest with privacy and human promotion unchanged.

Preflight does not reserve a workspace. If launch returns `workspace_conflict`, no worker started for that request. Report the affected job, parent and action from `coordination`. Inspect with `python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run`. See `native-clis.md` for recovery. Keep writes paused for an unresolved worker, preserve its edits and records, and never remove the lock or change stores.
