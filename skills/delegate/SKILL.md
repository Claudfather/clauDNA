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

Get an independent opinion or hand bounded work to the other provider's native CLI; retain judgment and acceptance in the parent. Either Claude or Codex can coordinate. Preserve native permissions and settings. Do not relax controls or retry until a model happens to comply.

> **Codex:** Read `../_shared/codex-tools.md` first. Same-host subagents do not cross providers.

## Choose the lens

Infer the lens from ordinary intent and announce it; the user need not write a delegation spec. Lens and provider/model selection are separate decisions. Independent perspective is useful in its own right; savings are not a prerequisite.

| Lens | Assignment and returned result |
|---|---|
| **Consult** | Read-only independent answer or critique. Return answer/verdict first, then source-backed reasons and actionable findings, alternatives/tradeoffs, and uncertainties or missing evidence. Check the opinion against the supplied sources and question. |
| **Execute** | Bounded implementation in exact owned paths. Return changed paths, behavior, actual check results and remaining limitations. |
| **Simplify** | Clean up an owned diff without changing behavior. For native Claude `/simplify` from Codex use the pinned Sonnet request below. For generic cleanup omit that field. Keep the procedure and its evidence explicit. |

Derive a compact five-part brief from the conversation and inspected source: **objective; source/base and owned scope; preservation constraints; expected output and evidence/check; time bound**. Fill known details yourself; clarify only a material ambiguity that blocks authorized work.

For example: “Consult via Codex, native default, read-only cache design and its two call sites; return a recommendation with source evidence, tradeoffs and uncertainties.” Choose a capable available model using the routing guidance in `native-clis.md`; a tiny job can stay local when handoff adds no useful value.

## Procedure

1. Resolve the actual plugin root per `../_shared/claudna-root.md` and read `native-clis.md`. Honor the user's provider, model, native account and billing mode; reuse standing authorization. No automatic account/model substitution, API billing, permission widening or provider retry.
2. On Codex, run `python3 -B -S "<claudna-root>/scripts/delegate.py" preflight` in the current session's shell. Use the returned `parent_sid` and `parent_provider` only when the outcome is `ready`. On Claude Code, identify the actual current `(agent_cli, session_id)` from the host receipt and confirm with `/claudna:session show`. Never choose the latest session or infer identity from cwd. If the parent is unavailable, report the specific reason and that Delegate launched no worker. Name any separately authorized fallback and its observed outcome. For `status`, run `scripts/delegate.py status --parent <sid>` through the bundled entry point below; no provider call.

   For Codex `parent_not_captured` with `capture_state: absent`, say “Delegate stopped before launching Claude because clauDNA has no session record for this Codex thread.” Check the native hook listing if available. If it marks the installed clauDNA `session-store.sh --host codex SessionStart` hook as modified or untrusted, add “Codex requires a fresh approval for clauDNA’s SessionStart store hook in `/hooks` before it can capture new sessions.”

3. Use the lens's brief and result recipe: one objective, workspace-relative owned paths and a meaningful evidence/output contract or existing implementation check. Hand off an absolute task-owned workspace and pause parent writes until observed exit. Edits require a clean baseline. Dirty prerequisites and concurrent work remain with the caller; `/claudna:worktree` can prepare isolation before delegation. Delegate never creates/removes a workspace.
4. Feed one JSON request to `python3 -B -S <claudna-root>/scripts/delegate.py run --request -`: `parent_sid`, `parent_provider`, `provider`, `cwd`, `owned_paths` (list), `task`, `model` (explicit name or null for native default), `deadline_seconds` (1–3600), `workspace_owned: true`, `read_only` (boolean). Use the host transport below; serialize task data as JSON, never interpolate it into an executable shell command. State provider/model, owned paths and check before launch. The host's actual process timeout must exceed `deadline_seconds`; a tool yield must retain the process handle. Preserve required controls; denied required actions block acceptance.
5. Keep the actual process handle and wait. A tool yield/timeout does not prove exit; do not start a replacement. `completed` means native completion only. Inspect **all** changes, including untracked files, and verify scope and behavior. Inspect returned `permission_denials`: an optional diagnostic denial can coexist with completed work; a denied required action with no independently verified permitted result means rejection. Include the disposition of denials in acceptance evidence. Do not classify command text or accept worker prose as proof. Reuse fresh worker check evidence only when it matches the tested source. Do not add tests merely to pin implementation text.
6. Automatically record the parent decision using `scripts/delegate.py settle --request -` and the JSON transport below, with concrete check evidence. Worker prose is not approval. Failed/partial edits stay in the same workspace; rejection never resets/deletes them.
7. Report worker outcome, parent decision and cleanup separately. Launcher bookkeeping is cleaned automatically, with retry on workflow entry/session start. An unresolved worker remains protected and blocks another launch until ownership is resolved. Return to the caller's next step. Delegate never opens a PR, merges or repeats cleanup.

## Native Claude simplification

For an explicitly requested native pass, add `"native_simplify":{"base":"<full base commit>","head":"<full HEAD>"}` to Step 4. Use `provider: claude`, `model: sonnet`, `read_only: false` from Codex. Specify the exact changed paths and behavior to preserve. Omit slash commands from `task`. The launcher invokes the command and permits its four reviewers only on this route.

Require the matching `native_simplify` receipt with `reviewer_input: full_patch` in addition to Step 5. Verify the edits, inspect all changed paths and settle independently. A successful generic worker or a prose assertion gives no cleanup credit. Missing evidence leaves the requested operation unresolved. Preserve existing edits and reconcile the first job before any new attempt. See [native evidence](native-clis.md#simplification-capability).

## Host input transport

On Codex, use the exposed process API's stdin input or write-to-process control and retain the returned handle. Claude Code's Bash tool has no stdin argument: use a **single-quoted here-document** containing the serialized request on **one physical JSON line**. Encode embedded newlines and other control characters inside JSON strings; never paste an unserialized prompt. The JSON object line begins with `{`, so it cannot equal the delimiter. Quoting the delimiter disables shell expansion, including dollar signs, backticks and command substitution.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" run --request - <<'CLAUDNA_DELEGATE_JSON'
{"parent_sid":"<actual-parent>","parent_provider":"claude","provider":"codex","cwd":"/absolute/task-workspace","owned_paths":["file.py"],"task":"Bounded objective; encode embedded newlines as \n.","model":null,"deadline_seconds":300,"workspace_owned":true,"read_only":false}
CLAUDNA_DELEGATE_JSON
```

For Claude Code settlement, use the same single-line JSON transport. Existing permission checks still apply to these Bash calls; an unanswered approval blocks the call, without policy changes or retries.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" settle --request - <<'CLAUDNA_DELEGATE_EVIDENCE'
{"parent_sid":"<actual-parent>","job_id":"<actual-job>","decision":"accepted","evidence":"<commands, actual results, changed scope and denial disposition>"}
CLAUDNA_DELEGATE_EVIDENCE
```

## Limits

One foreground worker per state root. No native resume, recursive delegation, worktree factory, patch integration, recovery archives or heuristic reaper. Path ownership is an assignment, not a sandbox. `read_only` restricts local built-in tools or the local filesystem sandbox; native MCP/connectors and hooks retain their existing permissions. It does not guarantee external read-only access. Tasks requiring stronger external isolation are unsupported unless native policy already supplies it. Provider history is neither copied nor deleted; no direct vault writes. Useful lessons use `/claudna:capture` or existing session harvest with privacy and human promotion unchanged.

If coordination blocks launch, report the affected job, parent and action from `coordination`. Inspect with `python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run`. See `native-clis.md` for recovery. Keep writes paused for an unresolved worker, preserve its edits and records, and never remove the lock or change stores.
