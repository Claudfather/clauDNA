---
name: delegate
user-invocable: true
hosts: [claude-code, codex]
description: "Use for cross-provider opinions, implementation, parallel edits, or simplifying changes in isolation with Claude or Codex."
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
| **Simplify** | Clean up an owned diff without changing behavior. Use [isolated cleanup](#isolated-cleanup) and return only the proposed improvements to the caller. |

Derive a compact five-part brief from the conversation and inspected source: **objective; source/base and owned scope; preservation constraints; expected output and evidence/check; time bound**. Fill known details yourself; clarify only a material ambiguity that blocks authorized work.

## Route by native host

For Simplify, use [isolated cleanup](#isolated-cleanup) instead of the Consult and Execute table. For `status`, go directly to Step 2. For a new task use the host running this skill, even when its chat model comes from another provider. A coordinator needs a verified way to own the job. It need not be available as a worker.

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
   - **Codex** — run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight` in the current session's shell. For cleanup add `--simplify` and any provider pin. Use the returned `parent_sid` and `parent_provider` only on `ready`.
   - **Grok Build Agents Window** — in this conversation's local agent shell, run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight --host grok-build`. For a pinned provider or model, add `--provider claude` or `--provider codex`. For cleanup add `--simplify`. On `ready`, use the returned `parent_sid` and `parent_provider`. Use the selected cleanup worker or choose one worker from `available` for ordinary tasks. Check any known quota or model limits before launch. See [Grok Build](native-clis.md#grok-build-agents-window) for the source pilot and CLI discovery.

   Never borrow another host's identity, choose the latest session or infer identity from cwd. If the coordinator cannot be verified, report the exact missing capability and that no worker launched. Preserve the brief for handoff.

   For Codex `parent_not_captured` with `capture_state: absent`, say “Delegate stopped before launching Claude because clauDNA has no session record for this Codex thread.” Check the native hook listing if available. If it marks the installed clauDNA `session-store.sh --host codex SessionStart` hook as modified or untrusted, add “Codex requires a fresh approval for clauDNA’s SessionStart store hook in `/hooks` before it can capture new sessions.”

3. Assign one objective, caller-root-relative paths and a meaningful check per worker. Share read-only consultations. For parallel edits, a dirty caller or a parent continuing work, automatically [prepare isolated worktrees](native-clis.md#parallel-edits) once from the calling checkout. A lone editor may reuse a clean, exclusive workspace. Simplify always uses one prepared checkout.
4. Feed one JSON request to `python3 -B -S <claudna-root>/scripts/delegate.py run --request -`: `parent_sid`, `parent_provider`, `provider`, `cwd`, `owned_paths` (list), `task`, `model` (explicit name or null for native default), `deadline_seconds` (1–3600), `workspace_owned: true`, `read_only` (boolean). Use the host transport below; serialize task data as JSON, never interpolate it into an executable shell command. For prepared editors, keep `cwd` set to the caller and pass a **different** returned `worktrees[i]` object verbatim as `prepared`. State provider/model, owned paths and check before launch. The host's actual process timeout must exceed `deadline_seconds`; a tool yield must retain the process handle. Preserve required controls; denied required actions block acceptance.
5. Launch independent requests concurrently. Retain each process handle and wait for observed exit before writing to that worker's checkout. Never replace a worker after a tool yield or timeout. `completed` means native completion only. Inspect **all** changes against its base, including untracked files. Verify scope and behavior. Review `permission_denials` and include their disposition in acceptance evidence. Reject a denied required action unless its permitted result was independently verified. Do not treat command text or worker prose as proof. Reuse checks only for the tested source. Do not add tests merely to pin implementation text.
6. Record the parent decision yourself using `scripts/delegate.py settle --request -` and the JSON transport below, with concrete check evidence. Verify the job's decision and cleanup with `status --parent <sid>`. Worker prose is not approval. Failed/partial edits stay in the same workspace; rejection never resets/deletes them.
7. Report worker outcome, parent decision and cleanup separately. Launcher bookkeeping is cleaned automatically, with retry on workflow entry/session start. Keep an unresolved worker’s workspace protected until ownership is resolved. Return to the caller's next step. Delegate never opens a PR, merges or repeats cleanup.

## Isolated cleanup

Use one worker, even when the caller uses the same provider. Prefer Claude Code on Sonnet with native `/simplify`. When Claude is unavailable before submission, use Codex on Sol (`gpt-6.2-sol`) for equivalent cleanup if authorized. Honor an explicit model, provider or procedure. A request for Claude’s native command requires Claude. Never switch workers after submission.

1. Verify the parent and permissions as above. Run `preflight --simplify` before preparing the checkout. Add `--host claude` on Claude Code or `--host grok-build` on Grok Build. Add `--provider claude` or `--provider codex` for a pin. Require `ready` and the verified parent identity. Use the returned provider and model.
2. [Prepare one checkout](native-clis.md#parallel-edits) from the caller, even when the caller is a worktree. For Step 4 include that `prepared` receipt and `"simplify":{"base":"<approved merge base>","head":"<prepared base>"}`. Own exactly the paths in this range. Claude gets only `/simplify`. Keep the behavior to preserve and the checks in the parent’s brief. Codex receives the task directly.
3. Follow the [return procedure](native-clis.md#simplification-capability) and Steps 5–7. Verify and test accepted edits in the original checkout. An explicit independent review remains separate.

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

Each run owns one foreground worker. An editor needs exclusive access to its checkout, including aliases and subdirectories. Track and settle each job separately. No native resume, recursive delegation, automatic integration, recovery archives or heuristic reaper. Path ownership is an assignment, not a sandbox. `read_only` restricts local built-in tools or the local filesystem sandbox; native MCP/connectors and hooks retain their existing permissions. It does not guarantee external read-only access. Tasks requiring stronger external isolation are unsupported unless native policy already supplies it. Provider history is neither copied nor deleted; no direct vault writes. Useful lessons use `/claudna:capture` or existing session harvest with privacy and human promotion unchanged.

Preflight does not reserve a workspace. If launch returns `workspace_conflict`, no worker started for that request. Report the affected job, parent and action from `coordination`. Inspect with `python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run`. See `native-clis.md` for recovery. Keep writes paused for an unresolved worker, preserve its edits and records, and never remove the lock or change stores.
