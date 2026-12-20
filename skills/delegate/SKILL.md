---
name: delegate
user-invocable: true
hosts: [claude-code, codex]
description: "Use when seeking other-provider opinions, execution or cleanup. For same-provider work or isolation, use /claudna:worktree."
argument-hint: "[run|status] [task]"
requires:
  - cli: python3
    reason: "Stdlib launcher; the destination's native Claude or Codex CLI must also be installed and authenticated"
---

# Delegate

Delegate one bounded task to a native worker. The coordinator owns verification and acceptance. Preserve the user's permissions, account and billing choices.

> **Codex:** Read `../_shared/codex-tools.md` first. Same-host subagents do not cross providers.

## Choose the lens

Infer the lens from ordinary intent and announce it; the user need not write a delegation spec. Lens and provider/model selection are separate decisions. Independent perspective is useful in its own right; savings are not a prerequisite.

| Lens | Assignment and returned result |
|---|---|
| **Consult** | Read-only independent answer or critique. Return answer/verdict first, then source-backed reasons and actionable findings, alternatives/tradeoffs, and uncertainties or missing evidence. Check the opinion against the supplied sources and question. |
| **Execute** | Bounded implementation in exact owned paths. Return changed paths, behavior, actual check results and remaining limitations. |
| **Simplify** | Clean up an owned diff without changing behavior. For native Claude `/simplify` from Codex or Grok Build use the pinned Sonnet request below. For generic cleanup omit that field. Keep the procedure and its evidence explicit. |

Derive a compact five-part brief from the conversation and inspected source: **objective; source/base and owned scope; preservation constraints; expected output and evidence/check; time bound**. Fill known details yourself; clarify only a material ambiguity that blocks authorized work.

## Route by native host

For `status`, go directly to Step 2. For a new task use the host running this skill, even when its chat model comes from another provider. A coordinator needs a verified way to own the job. It need not be available as a worker.

| Native coordinator | Eligible worker | Model |
| --- | --- | --- |
| Claude Code | Codex | Requested Codex model or a suitable Codex default |
| Codex | Claude Code | Requested Claude model or a suitable Claude default |
| Grok Build | Claude Code or Codex, whichever is available | Honor the requested model on its provider. Otherwise choose for the task. |

Before dispatch, apply the user's provider, model and required procedure to the eligible choices. Check only the relevant workers using [native availability](native-clis.md#route-independently-of-the-lens). If one qualifies, use it. If both qualify, choose the best fit for the brief and use verified cost as a tie-breaker. Launch one worker. If neither qualifies, report what is missing. Never switch providers after submission to resolve a failure or unknown exit.

For example, Grok Build can send an unpinned consult to Claude when Codex has exhausted its quota. A request for a specific Codex model still requires that model.

## Procedure

1. Resolve the actual plugin root per `../_shared/claudna-root.md` and read `native-clis.md`. Honor the user's provider, model, native account and billing mode. Reuse standing authorization within its scope. Never switch accounts or models automatically, opt into API billing, widen worker permissions or retry a submitted job.
2. Verify the current coordinator. For `status`, use `scripts/delegate.py status --parent <sid>` for a verified parent or `scripts/delegate.py status --host grok-build` in the Agents Window. Neither contacts a worker.

   - **Claude Code** — confirm the native `(agent_cli, session_id)` receipt with `/claudna:session show`.
   - **Codex** — run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight` in the current session's shell. Use the returned `parent_sid` and `parent_provider` only on `ready`.
   - **Grok Build Agents Window** — in this conversation's local agent shell, run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight --host grok-build`. For a pinned provider or model, add `--provider claude` or `--provider codex`. On `ready`, use the returned `parent_sid` and `parent_provider`. Choose one worker from `available` using the table above. Check any known quota or model limits before launch. See [Grok Build](native-clis.md#grok-build-agents-window) for the source pilot and CLI discovery.

   Never borrow another host's identity, choose the latest session or infer identity from cwd. If the coordinator cannot be verified, report the exact missing capability and that no worker launched. Preserve the brief for handoff.

   For Codex `parent_not_captured` with `capture_state: absent`, say “Delegate stopped before launching Claude because clauDNA has no session record for this Codex thread.” Check the native hook listing if available. If it marks the installed clauDNA `session-store.sh --host codex SessionStart` hook as modified or untrusted, add “Codex requires a fresh approval for clauDNA’s SessionStart store hook in `/hooks` before it can capture new sessions.”

3. Use the lens's brief and result recipe: one objective, workspace-relative owned paths and a meaningful evidence/output contract or existing implementation check. Hand off an absolute task-owned workspace and pause parent writes until observed exit. Edits require a clean baseline. Dirty prerequisites and concurrent work remain with the caller; `/claudna:worktree` can prepare isolation before delegation. Delegate never creates/removes a workspace.
4. Feed one JSON request to `python3 -B -S <claudna-root>/scripts/delegate.py run --request -`: `parent_sid`, `parent_provider`, `provider`, `cwd`, `owned_paths` (list), `task`, `model` (explicit name or null for native default), `deadline_seconds` (1–3600), `workspace_owned: true`, `read_only` (boolean). Use the host transport below; serialize task data as JSON, never interpolate it into an executable shell command. State provider/model, owned paths and check before launch. The host's actual process timeout must exceed `deadline_seconds`; a tool yield must retain the process handle. Preserve required controls; denied required actions block acceptance.
5. Keep the actual process handle and wait. A tool yield/timeout does not prove exit; do not start a replacement. `completed` means native completion only. Inspect **all** changes, including untracked files, and verify scope and behavior. Inspect returned `permission_denials`: an optional diagnostic denial can coexist with completed work; a denied required action with no independently verified permitted result means rejection. Include the disposition of denials in acceptance evidence. Do not classify command text or accept worker prose as proof. Reuse fresh worker check evidence only when it matches the tested source. Do not add tests merely to pin implementation text.
6. Record the parent decision yourself using `scripts/delegate.py settle --request -` and the JSON transport below, with concrete check evidence. Verify the job's decision and cleanup with `status --parent <sid>`. Worker prose is not approval. Failed/partial edits stay in the same workspace; rejection never resets/deletes them.
7. Report worker outcome, parent decision and cleanup separately. Launcher bookkeeping is cleaned automatically, with retry on workflow entry/session start. Keep an unresolved worker’s workspace protected until ownership is resolved. Return to the caller's next step. Delegate never opens a PR, merges or repeats cleanup.

## Native Claude simplification

For an explicitly requested native pass, add `"native_simplify":{"base":"<full base commit>","head":"<full HEAD>"}` to Step 4. Use `provider: claude`, `model: sonnet`, `read_only: false` from Codex or Grok Build. Specify the exact changed paths and behavior to preserve. Omit slash commands from `task`. The launcher invokes the command and permits its four reviewers only on this route.

Require the matching `native_simplify` receipt with `reviewer_input: full_patch` in addition to Step 5. Verify the edits, inspect all changed paths and settle independently. A successful generic worker or a prose assertion gives no cleanup credit. Missing evidence leaves the requested operation unresolved. Preserve existing edits and reconcile the first job before any new attempt. See [native evidence](native-clis.md#simplification-capability).

## Host input transport

**Before submission**, use the normal coordinator sandbox when it can run the worker. If the outer sandbox blocks native startup and the user authorized a [one-time launch approval](native-clis.md#one-time-launch-approval), request native review of the exact `run --request -` command and its JSON input. Keep the worker's own restrictions. Approval covers that invocation alone. Run checks and settlement separately under normal permissions.

Use the host's exposed stdin or write-to-process control and retain the returned handle. For a shell without direct stdin, including Claude Code's Bash tool, use a **single-quoted here-document** containing the serialized request on **one physical JSON line**. Encode embedded newlines and control characters inside JSON strings. Quoting the delimiter disables shell expansion.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" run --request - <<'CLAUDNA_DELEGATE_JSON'
{"parent_sid":"<actual-parent>","parent_provider":"claude","provider":"codex","cwd":"/absolute/task-workspace","owned_paths":["file.py"],"task":"Bounded objective; encode embedded newlines as \n.","model":null,"deadline_seconds":300,"workspace_owned":true,"read_only":false}
CLAUDNA_DELEGATE_JSON
```

Settlement writes the parent's session store even for a read-only consult. Use the same single-line JSON transport. If Claude Code's sandbox cannot write the store, follow [one-command settlement review](native-clis.md#recording-the-parent-decision). A worker launch approval does not grant settlement access.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" settle --request - <<'CLAUDNA_DELEGATE_EVIDENCE'
{"parent_sid":"<actual-parent>","job_id":"<actual-job>","decision":"accepted","evidence":"<commands, actual results, changed scope and denial disposition>"}
CLAUDNA_DELEGATE_EVIDENCE
```

## Limits

Each invocation owns one foreground worker. Independent Git worktrees can run concurrently. Within one worktree only consultations with `read_only: true` can overlap. An editor requires exclusive access, even for disjoint files. Subdirectories and aliases share the same worktree. Track and settle each job separately. No native resume, recursive delegation, worktree factory, patch integration, recovery archives or heuristic reaper. Path ownership is an assignment, not a sandbox. `read_only` restricts local built-in tools or the local filesystem sandbox; native MCP/connectors and hooks retain their existing permissions. It does not guarantee external read-only access. Tasks requiring stronger external isolation are unsupported unless native policy already supplies it. Provider history is neither copied nor deleted; no direct vault writes. Useful lessons use `/claudna:capture` or existing session harvest with privacy and human promotion unchanged.

Preflight does not reserve a workspace. If launch returns `workspace_conflict`, no worker started for that request. Report the affected job, parent and action from `coordination`. Inspect with `python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run`. See `native-clis.md` for recovery. Keep writes paused for an unresolved worker, preserve its edits and records, and never remove the lock or change stores.
