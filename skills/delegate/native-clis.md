# Native execution and cleanup

## Route independently of the lens

Use the [native host table](SKILL.md#route-by-native-host) for consult, execute and generic cleanup. Check the coordinator binding separately from the destination. A worker needs its own executable, native account access and the capabilities required by the brief. Use available local status, model and quota evidence. A desktop command, a skill listing or a binary on PATH alone cannot verify a pairing.

Exclude known unavailable workers before dispatch. Unknown quota alone does not disqualify an otherwise eligible route. Use normal native authentication for the selected call. Never launch a trial job to choose a worker. Record the chosen provider, requested model, reason and actual result. An unavailable alternative cannot block a verified route. A model or procedure pin rules out any route that cannot satisfy it.

Honor explicit provider, model, native account and billing choices. For unpinned work, use the destination's exposed model selection, help or account information to identify the best fit. Prefer the lower verified cost for equally capable options.

| Task complexity | Capability to select |
|---|---|
| Clear mechanical work, such as literal replacements with a decisive existing check | A smaller/economy worker that can follow the bounded brief reliably. Batch related replacements into one assignment. |
| Bounded implementation or a focused opinion with familiar evidence | A suitable general worker; the native default is valid when no supported explicit selection is established. |
| Difficult design, ambiguous tradeoffs or evidence that needs substantial reasoning | A stronger reasoning worker when the task warrants it and access permits. An opinion can need this tier even though it makes no edits. |

These are capability tiers, not CLI model aliases or price claims. Use verified available names for explicit selection; `model: null` means native default, not cheapest. Current quota/access evidence can narrow the authorized choices. Missing quota, served-model or comparative cost information remains unknown; a model label alone establishes no saving. Report measured savings only with attributable usage/billing evidence and a stated comparison.

Keep outcomes distinct: **unavailable/unknown model or quota** is a routing/access limitation; **native failure** is an incomplete execution; **a denied required task action** prevents acceptance without an independently verified permitted result. Honor a pinned unavailable model by reporting the blocker, not substituting. A completed opinion with a real evidence gap can receive one bounded clarification/correction when authorized; a disagreement or refusal is not grounds to shop models. Preserve existing authorization and native controls throughout.

## One-time launch approval

Check the coordinator's shell restrictions separately from worker login. A signed-in CLI may still need access to its own local state or provider connection. A timeout alone does not establish the cause.

1. Prefer the usual sandbox. If it cannot support this launch, explain the specific need and use the user's explicit authorization for native per-command review. Evidence from a prior, settled run can justify requesting review **before** a fresh launch. Never submit a failing probe just to trigger a prompt.
2. In Claude Code, use Bash's native one-command approval for execution outside its sandbox when needed. In the Grok Build Agents Window, request the necessary access through the terminal's native approval control. Use only controls the host exposes. Present the standalone [launch command and quoted request](SKILL.md#host-input-transport) for the selected worker, workspace and task. Never approve a wrapper, command chain, reusable grant or settings change. Keep preflight, verification, status, reconciliation and settlement in the normal sandbox.
3. Preserve Codex's read-only or workspace-write policy and Claude's native tool and permission limits. The host decides whether to allow the command. If approval is unavailable, denied or unanswered, report the blocker. If submission is uncertain, retain the handle and reconcile the original job. Never relaunch it, change stores or switch workers. A separate task needs its own review.

Report login, native approval when observed, worker completion, acceptance and cleanup separately. A successful command does not prove that a prompt appeared. Redact startup errors and distinguish an observed denial from a suspected cause.

## Grok Build Agents Window

Use the local agent shell and a source package containing `scripts/delegate.py` and `lib/`. This pilot is separate from marketplace discovery. The helper checks the conversation ID against the agent's own files directory. Leave host variables untouched. An editor launcher, a TUI, a model label or an exported ID alone cannot establish this binding.

Preflight reads local CLI and login status only. A pin checks just that CLI. If an installed CLI is absent from the agent shell's PATH, use its verified executable directory on the command's PATH for preflight and run. Keep account, sandbox and approval settings unchanged. A successful login check does not establish model availability, network access or permission to edit.

Use the [quoted JSON transport](SKILL.md#host-input-transport) with `"parent_provider":"grok-build"`, the returned conversation ID and one explicit `provider`. Run rechecks ownership and the selected login, then records a Delegate-only parent on first use. No transcript, prompt capture, segment or summary is started. When local policy prevents a worker from completing, inspect the original job and preserve its evidence. Never substitute a second worker.

## Simplification capability

Name the requested procedure and actual execution shape: **native Claude `/simplify`**, **clauDNA's equivalent generic cleanup procedure**, or an ordinary bounded cleanup assignment. Equivalent describes the cleanup goal, not proof of native command execution or independent review.

Generic assignments carry `No subagents`. Including a slash command in their prose cannot select a native procedure. For native Claude cleanup from Codex or Grok Build, request `native_simplify` as described in [Delegate](SKILL.md#native-claude-simplification). The worker receives a leading `/simplify` with a specific committed three-dot range and permission for its four native reviewers. Keep the original merge base, current head and all changed paths pinned on a clean, isolated branch. Include both names of a rename. Use the existing identity, one foreground slot, deadline and settlement process.

The Sonnet route uses verbose stream JSON and the normal permission policy. Check the leading command, command availability, served Sonnet model, pinned Git call and matching output, then four distinct Agent calls each supplied with the full matching patch in its prompt and completed tasks for reuse, simplification, efficiency and altitude. `reviewer_input: full_patch` proves assignment of the patch. It cannot attest the quality of a review. The receipt reports revisions, model, a diff fingerprint (text with one terminal newline removed) and task IDs. The CLI does not separately attest internal command expansion. Preserve that distinction and report unsupported evidence if a caller requires such an attestation. Inspect the resulting diff and test it before acceptance. A truncated or different patch, missing event, permission denial or unsuccessful exit cannot qualify the pass. Never replay work on the strength of a missing receipt alone.

Only release worker capacity after observed exit and coordination cleanup. A later parent decision gates that slice independently. Never substitute this cleanup for subsequent independent code review.

## Native compatibility evidence

V1 supports Claude-to-Codex and Codex-to-Claude. The launcher uses `codex exec --sandbox workspace-write --json -` or `claude --print --output-format json --permission-prompts none`, adding `--model` only when supplied. Native authentication, configured permission mode, settings and project/user policy remain loaded. Read-only Codex work uses its local read-only sandbox; read-only Claude work restricts built-in tools to Read, Glob and Grep. MCP servers, connectors and hooks remain subject to native policy, outside that local restriction. This flag supplies no external read-only guarantee; stronger isolation must already be supplied by native policy or the task is unsupported. Tests/builds are not inherently read-only. No settings/rules/hook-trust bypass.

Compatibility measured 2026-10-20: Claude Code 2.1.304 with an existing Max login and Codex CLI 0.162.1 with an existing ChatGPT login each supplied a native ID, completion envelope and exit 0 for no-edit and bounded-edit probes. The supplied normalization test failed before and passed after; only normalize.py changed. No account override or policy bypass. This proves native compatibility, not deterministic model correctness or every configuration/version.

The end-to-end helper probe passed for Codex: native completion, existing unittest passed, only normalize.py changed, parent accepted, and only the empty lock remained. The first Claude helper probe was rejected because our completion gate treated every tool denial as a run failure. Its exact denied operation was `echo "exit=$?"` in a compound test/status command. Claude subsequently ran the test and status separately in the same session and completed the task. That blanket gate confused native completion with task acceptance.

The corrected Claude helper passed under the user's configured Auto mode and, separately, under the original stricter Manual mode. The Manual probe deliberately attempted that diagnostic once: it remained denied, no permission was changed, and independently permitted commands completed the task. Parent checks verified test failure before / success after, only normalize.py changed, and the test file unchanged. Both runs recorded acceptance and left only the empty lock. No launcher retries or permission broker.

`--permission-prompts none` is native noninteractive behavior, not an allow rule: unanswered prompts are denied and Claude is told nobody can approve or retry them. Existing rules, hooks and mode still decide permissions. The launcher does not force Auto mode. See [native headless permission behavior](https://code.claude.com/docs/en/headless#turn-off-permission-prompts-in-unattended-runs).

Codex supplies `thread.started.thread_id`, final agent-message records and `turn.completed`. Claude supplies a `result` with `session_id`, `subtype: success` and `is_error: false`. Native errors/turn failure, nonzero exit or missing identity/completion are incomplete. Claude's bounded, redacted `permission_denials` return separately for parent review; history retains their count. A denied required action without an independently verified permitted result means rejection. An optional diagnostic denial is not automatically a failed task. The parent's review decides task correctness and prose-only refusals; no keyword classifier or model self-certification. Unknown served model/quota remains unknown.

## Referee isolation

No referee route is qualified. Ordinary Delegate requests cannot select the
private synthetic candidate. Do not substitute a read-only job, reuse a
conversation, run a trial to select a model, or change account, hooks or
settings. Adjudication holds when unavailable. For unavailable convergence,
Polish applies its existing limits. An uncertain submission blocks the affected
work until its original outcome is known.

Claude Code 2.1.353 exposes an empty `--tools` list, strict MCP selection,
stream replay, hook events, effort and a fresh session ID. Replay acknowledges
CLI input. The CLI help supplies no independent inventory of inherited
instructions, effective connectors, hook effects or the exact message loaded
by the model. Bare mode also changes subscription authentication. Neither the
current Claude controls alone nor Codex's read-only sandbox establishes the
required isolation. Same-host workers and other host pairs remain unsupported.

The isolated Codex-to-Claude test driver needs a captured, open private
parent, its current scoped synthetic selection and a trusted host observer.
The observer must verify the exact executable, model, billing, fresh context,
empty tool inventory and loaded input independently of worker prose. A fake
observer exercises only offline transport and recovery. Production and release
still require separate native qualification and reviewed live benchmark results.

The candidate uses the existing foreground slot and reserves its job before
launch. The original private session retains a bounded answer or safe rejection.
The operation binds the exact artifact and digest separately from the v1 job.
Retain the returned binding digest independently. Only the original coordinator
with current authority can settle through the candidate after an observed
finish. Ordinary `settle` refuses these jobs. A missing binding, changed
selection, absent finish or transfer to another coordinator holds the case.
Never rebuild trust from a newly computed digest or resubmit an uncertain job.

## Lifecycle

`<state>/delegation/` holds one stable empty `.lock` and, while unresolved, private `active.json` (at most 32 KiB). Prompt and bounded output pass through pipes; no per-job directories, dependency copies, raw transcript copies or generated launchers. The internal-child marker prevents clauDNA hooks from attributing child activity to the parent; other required policies remain enabled.

Actual exit, parent acceptance and cleanup are separate observations in the existing lifecycle log. Provider-qualified delegation child links do not alter `/clear` chains or invent native-only child transcript directories. Late lifecycle results do not reopen a closed parent. Normal cleanup and reconciliation use one finalizer/lock, independent of harvest settings. No worker state is inferred from PID absence, file age or elapsed time.

Grok jobs keep the shared lock, active pointer and ordinary JSON payload until release. After confirmed exit and pointer removal, the helper retains the job as `<job>.receipt`. This lets older launchers resume their own work without trying to interpret a Grok parent. For `receipt_pending` or a Grok job interrupted during cleanup, run `reconcile` with the Grok-capable package. Preserve both the lifecycle log and the receipt.

The CLI handles Ctrl-C, SIGTERM and SIGHUP by cancelling and reaping its worker before terminal cleanup. SIGKILL or another abrupt death without observed exit leaves the slot protected. The host's process timeout must exceed the worker deadline. Settlement uses the existing parent session lock. Its decision and evidence remain independent of cleanup.

## Inspect and recover

Resolve `<claudna-root>` using `../_shared/claudna-root.md`. Run the bundled helper against the existing store. Neither command calls a worker.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run
python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile
```

The first command inspects without writing. The second retries deterministic cleanup under the shared lock. SessionStart retries when an active pointer exists. Codex preflight checks identity, coordination and CLI availability. It reserves no slot. Launch checks coordination again under the lock and validates the actual workspace and request. Authentication and model access are established by the native call.

* **Terminal pointer or missing cleanup.** Reconciliation finishes a matching terminal pointer. After removal, only a matching recorded finish authorizes a missing `cleaned` event. If the verified history is read-only, `cleanup_write` reports the pending append. Unrelated work can proceed. Retry reconcile when write access returns.
* **Missing finish.** A cleared terminal payload stays under `sessions/<parent>/delegation/` as `<job>.json` or a Grok `<job>.receipt`. A later capture or restore can lack the job entirely. The diagnostic preserves the gap. No child, finish or decision is added. A previous operator recovery records termination only and leaves the native result incomplete.
* **Busy or unresolved.** Wait for the current owner. For unverified exit, inconsistent ownership, damaged records or conflicting history, preserve the workspace, pointer, payload and lock. Check the reported parent and job against the original worker and store receipts. Escalate unresolved termination to the operator. Removing the pointer alone cannot resolve an unknown worker.

The launcher writes the session payload before the active pointer. A crash or partial restore can leave an orphan anywhere in the store. Reconciliation therefore checks all payloads, grouping jobs by parent to avoid rereading the same lifecycle for each job.
