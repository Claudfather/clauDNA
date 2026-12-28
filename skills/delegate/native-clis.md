# Native execution and cleanup

## Route independently of the lens

Ordinary Codex preflight checks the current thread, open recorded parent, coordination state and Claude CLI presence. A `ready` result leaves login, quota, model access and workspace permission unverified. Launch from that same Codex thread. Stop if the thread ID changes, is missing or conflicts with another host identity. Resume a closed parent in Codex before starting new work. Existing jobs can still finish after the parent closes. Never set identity variables to make a request pass. Use the original host shell and repeat preflight before making a new request.

Use the [native host table](SKILL.md#route-by-native-host) for Consult and Execute. For Simplify follow [isolated cleanup](SKILL.md#isolated-cleanup). Check the coordinator binding separately from the destination. A worker needs its own executable, native account access and the capabilities required by the brief. Use available local status, model and quota evidence. A desktop command, a skill listing or a binary on PATH alone cannot verify a pairing.

Exclude known unavailable workers before dispatch. Unknown quota alone does not disqualify an otherwise eligible route. Use normal native authentication for the selected call. Never launch a trial job to choose a worker. Record the chosen provider, requested model, reason and actual result. An unavailable alternative cannot block a verified route. A model or procedure pin rules out any route that cannot satisfy it.

Honor explicit provider, model, native account and billing choices. For unpinned work, use the destination's exposed model selection, help or account information to identify the best fit. Prefer the lower verified cost for equally capable options.

| Task complexity | Capability to select |
|---|---|
| Clear mechanical work, such as literal replacements with a decisive existing check | A smaller/economy worker that can follow the bounded brief reliably. Batch related replacements into one assignment. |
| Bounded implementation or a focused opinion with familiar evidence | A suitable general worker; the native default is valid when no supported explicit selection is established. |
| Difficult design, ambiguous tradeoffs or evidence that needs substantial reasoning | A stronger reasoning worker when the task warrants it and access permits. An opinion can need this tier even though it makes no edits. |

These are capability tiers, not CLI model aliases or price claims. Use verified available names for explicit selection; `model: null` means native default, not cheapest. Current quota/access evidence can narrow the authorized choices. Missing quota, served-model or comparative cost information remains unknown; a model label alone establishes no saving. Report measured savings only with attributable usage/billing evidence and a stated comparison.

Keep outcomes distinct: **unavailable/unknown model or quota** is a routing/access limitation; **native failure** is an incomplete execution; **a denied required task action** prevents acceptance without an independently verified permitted result. Honor a pinned unavailable model by reporting the blocker, not substituting. A completed opinion with a real evidence gap can receive one bounded clarification/correction when authorized; a disagreement or refusal is not grounds to shop models. Preserve existing authorization and native controls throughout.

## Parallel edits

Prepare once per group, including a single edit when the parent keeps working. Use the calling shell's actual Git checkout, even on a linked worktree or detached HEAD. Pause writes just for preparation. Inspect `git --no-optional-locks status --short --untracked-files=all`. Verify that sharing the tracked changes is authorized. List only intended, non-ignored untracked files by exact path relative to the root. Use `[]` for none. Exclude credentials, unrelated private inputs and dependency trees. Stop if the scope is unclear.

Use the [quoted input transport](SKILL.md#host-input-transport) and the verified parent. Set `count` to the number of editors. This command writes local Git objects and sibling directories. If the shell blocks these writes, use native one-time review of this standalone preparation only.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" prepare --request - <<'CLAUDNA_DELEGATE_JSON'
{"parent_sid":"<actual-parent>","parent_provider":"claude","cwd":"/absolute/caller","workspace_owned":true,"count":2,"untracked_paths":["new-input.txt"]}
CLAUDNA_DELEGATE_JSON
```

Check `head`, `base` and each returned worktree before dispatch. A disposable index captures the working versions of staged and unstaged tracked files, deletions and selected new files. A dirty snapshot becomes a local commit parented to the caller's HEAD. The caller's branch and staging area stay in place. Git objects may persist after cleanup. Never push the checkpoint. Clean groups use HEAD directly.

Each `run` request uses the original `cwd`, `read_only: false` and one distinct `prepared` object. Give workers relative paths in their own checkout. Keep a mapping of tasks, receipts and job IDs. Never fall back to editing the caller on failure. The launcher checks each detached worktree and records its actual cwd and base. The parent owns review and any authorized integration. Apply only reviewed worker changes relative to `base` and test the combined result. Avoid reapplying the caller's changes.

Worker cleanup releases the claim. Preserve the checkouts for review. Follow [Worktree cleanup](../worktree/SKILL.md#step-6-merge-and-cleanup) only for verified task-created, clean checkouts after exit and preservation of results. Check ignored files too. Leave partial edits, uncertain ownership and interrupted preparation intact. Report every path in `retained_paths` if preparation fails. Never force removal.

## One-time launch approval

Check the coordinator's shell restrictions separately from worker login. A signed-in CLI may still need access to its own local state or provider connection. A timeout alone does not establish the cause.

1. Prefer the usual sandbox. If it cannot support this launch, explain the specific need and use the user's explicit authorization for native per-command review. Evidence from a prior, settled run can justify requesting review **before** a fresh launch. Never submit a failing probe just to trigger a prompt.
2. In Claude Code, use Bash's native one-command approval for execution outside its sandbox when needed. In the Grok Build Agents Window, request the necessary access through the terminal's native approval control. Use only controls the host exposes. Present the standalone [launch command and quoted request](SKILL.md#host-input-transport) for the selected worker, workspace and task. Never approve a wrapper, command chain, reusable grant or settings change. Keep preflight, verification, status and reconciliation in the normal sandbox.
3. Preserve Codex's read-only or workspace-write policy and Claude's native tool and permission limits. The host decides whether to allow the command. If approval is unavailable, denied or unanswered, report the blocker. If submission is uncertain, retain the handle and reconcile the original job. Never relaunch it, change stores or switch workers. A separate task needs its own review.

Report login, native approval when observed, worker completion, acceptance and cleanup separately. A successful command does not prove that a prompt appeared. Redact startup errors and distinguish an observed denial from a suspected cause.

## Recording the parent decision

Use the normal sandbox for `settle` by default. In Claude Code, a sandbox that allows workspace writes can still block the parent session's lock or lifecycle log. A known write restriction on this store is enough to plan a separate review before settlement. Never grant broad access to the state directory.

1. On a known restriction or `settlement_permission_denied`, read `status --parent <sid>` in the normal sandbox. Match the job, native child and observed finish. If `history_conflict` is true or history is unavailable or ambiguous, stop, report it and preserve the records. A failed refresh can follow a successful decision write. If the same decision and evidence are already present, stop.
2. For a verified finish with no decision, use the user's authorization to record it and request Claude Code's native per-command review outside the Bash sandbox for **only** the standalone [settle command and quoted JSON](SKILL.md#host-input-transport). Preserve the original parent, job, decision and evidence. Each job needs its own command. Never rerun the worker, switch stores, approve a wrapper or change permissions.
3. Check the decision, evidence and cleanup in `status` again. If native approval is refused, unanswered or unavailable, report the outstanding decision. Do not resubmit a denied approval or infer acceptance from a clean exit.

## Grok Build Agents Window

Use the local agent shell and a source package containing `scripts/delegate.py` and `lib/`. This pilot is separate from marketplace discovery. The helper checks the conversation ID against the agent's own files directory. Leave host variables untouched. An editor launcher, a TUI, a model label or an exported ID alone cannot establish this binding.

Preflight reads local CLI and login status only. A pin checks just that CLI. If an installed CLI is absent from the agent shell's PATH, use its verified executable directory on the command's PATH for preflight and run. Keep account, sandbox and approval settings unchanged. A successful login check does not establish model availability, network access or permission to edit.

Use the [quoted JSON transport](SKILL.md#host-input-transport) with `"parent_provider":"grok-build"`, the returned conversation ID and one explicit `provider`. Run rechecks ownership and the selected login, then records a Delegate-only parent on first use. No transcript, prompt capture, segment or summary is started. When local policy prevents a worker from completing, inspect the original job and preserve its evidence. Never substitute a second worker.

## Simplification capability

Select an authorized worker before submitting. Use `preflight --simplify`. Add `--host claude` on Claude Code or `--host grok-build` on Grok Build. This checks local CLI and login availability, preferring Sonnet on Claude Code and otherwise selecting Sol on Codex. A provider pin checks only that provider. Stop on a parent identity mismatch, missing authorization or unavailable required capabilities. Never repeat an uncertain or failed submission.

**Input.** Use [prepare](#parallel-edits) with `count: 1`. Keep the caller’s root as `cwd`. Pass the returned worktree object as `prepared` and its `base` as `simplify.head`. For outstanding local work alone use the caller’s original HEAD as `simplify.base`. For a committed slice use its approved merge base and verify the prepared snapshot equals the requested tip. Exclude unrelated work before preparation. Set `read_only: false` and include both names of a rename. Keep the temporary worktree exclusive.

**Run.** Delegate presents the selected range as ordinary local changes and compares the complete Git diff to the pinned range before launch. Claude receives only `/simplify` on Sonnet and inherits the caller’s background settings. Claude-to-Claude cleanup requests a fresh session ID. If the prepared worktree would lose a caller-specific Claude settings file, stop and report the missing policy. Keep private settings out of the patch. The parent uses `task` to review the result. Codex receives the cleanup assignment on `gpt-6.2-sol`. A slash command embedded in a generic task cannot select this route.

**Return.** Require a completed job, a matching `simplify` receipt and no denied required actions. Check `procedure`, `requested_model`, observed `model` when available, the two revisions and the input `diff_sha256`. Claude must report Sonnet and command availability. Codex may only expose the requested model. These checks establish what was available in the worktree. They cannot attest what the model read or which internal reviews ran.

Save the returned JSON privately. On success the prepared checkout is back at the input snapshot with only the proposed edits outstanding. Save the following output privately, outside both checkouts. Match its SHA-256 to `edits_sha256` and inspect `changed_paths`. An empty result is valid.

```bash
git -C "$prepared_root" diff --no-ext-diff --no-textconv --no-color --src-prefix=a/ --dst-prefix=b/ --unified=3 --binary "$snapshot" -- > "$patch"
```

Verify the original checkout still matches the selected input. Check `git apply --check` from the original root before applying the reviewed patch there. Preserve its index and other work. Test the result and record the parent decision. Never copy a directory or include ignored artifacts. The receipt reports their count in `ignored_files`. After verified integration, reverse only the saved, unchanged worker edits in the temporary checkout and remove the verified task-created worktree when clean. Inspect any remaining artifacts first. Preserve edits and report the path on conflicts, failure or uncertainty. Never automatically retry.

## Native compatibility evidence

V1 supports Claude-to-Codex and Codex-to-Claude. The launcher uses `codex exec --sandbox workspace-write --json -` or `claude --print --output-format json --permission-prompts none`, adding `--model` only when supplied. Native authentication, configured permission mode, settings and project/user policy remain loaded. Read-only Codex work uses its local read-only sandbox; read-only Claude work restricts built-in tools to Read, Glob and Grep. MCP servers, connectors and hooks remain subject to native policy, outside that local restriction. This flag supplies no external read-only guarantee; stronger isolation must already be supplied by native policy or the task is unsupported. Tests/builds are not inherently read-only. No settings/rules/hook-trust bypass.

Compatibility measured 2026-10-20: Claude Code 2.1.304 with an existing Max login and Codex CLI 0.162.1 with an existing ChatGPT login each supplied a native ID, completion envelope and exit 0 for no-edit and bounded-edit probes. The supplied normalization test failed before and passed after; only normalize.py changed. No account override or policy bypass. This proves native compatibility, not deterministic model correctness or every configuration/version.

The end-to-end helper probe passed for Codex: native completion, existing unittest passed, only normalize.py changed, parent accepted, and only the empty lock remained. The first Claude helper probe was rejected because our completion gate treated every tool denial as a run failure. Its exact denied operation was `echo "exit=$?"` in a compound test/status command. Claude subsequently ran the test and status separately in the same session and completed the task. That blanket gate confused native completion with task acceptance.

The corrected Claude helper passed under the user's configured Auto mode and, separately, under the original stricter Manual mode. The Manual probe deliberately attempted that diagnostic once: it remained denied, no permission was changed, and independently permitted commands completed the task. Parent checks verified test failure before / success after, only normalize.py changed, and the test file unchanged. Both runs recorded acceptance and left only the empty lock. No launcher retries or permission broker.

`--permission-prompts none` is native noninteractive behavior, not an allow rule: unanswered prompts are denied and Claude is told nobody can approve or retry them. Existing rules, hooks and mode still decide permissions. The launcher does not force Auto mode. See [native headless permission behavior](https://code.claude.com/docs/en/headless#turn-off-permission-prompts-in-unattended-runs).

Codex supplies `thread.started.thread_id`, final agent-message records and `turn.completed`. Claude supplies a `result` with `session_id`, `subtype: success` and `is_error: false`. Native errors/turn failure, nonzero exit or missing identity/completion are incomplete. Claude's bounded, redacted `permission_denials` return separately for parent review; history retains their count. A denied required action without an independently verified permitted result means rejection. An optional diagnostic denial is not automatically a failed task. The parent's review decides task correctness and prose-only refusals; no keyword classifier or model self-certification. Unknown served model/quota remains unknown.

## Lifecycle

The launcher locks `<state>/delegation/.lock` to check and update the private `active.json` index. While workers run, each launcher locks only its own running record. `status` shows the current job pointers in `active.jobs` and returns `active: null` when idle. Prompt and bounded output pass through pipes; no per-job directories, dependency copies, raw transcript copies or generated launchers. The internal-child marker prevents clauDNA hooks from attributing child activity to the parent; other required policies remain enabled.

Actual exit, parent acceptance and cleanup are separate observations in the existing lifecycle log. Provider-qualified delegation child links do not alter `/clear` chains or invent native-only child transcript directories. Late lifecycle results do not reopen a closed parent. Normal cleanup and reconciliation use one finalizer/lock, independent of harvest settings. No worker state is inferred from PID absence, file age or elapsed time.

After confirmed exit and pointer removal, the helper retains lifecycle records for Simplify jobs as `<job>.simplify` and other Grok jobs as `<job>.receipt`. Use the launching package to settle and reconcile these jobs. Only the original run output contains the Simplify receipt with the model and patch hashes. If that output cannot be recovered, hold acceptance, preserve the checkout and report the missing receipt. Never resubmit the job automatically.

The CLI handles Ctrl-C, SIGTERM and SIGHUP by cancelling and reaping its worker before terminal cleanup. SIGKILL or another abrupt death without observed exit leaves the affected worktree protected. The host's process timeout must exceed the worker deadline. Settlement uses the existing parent session lock. Its decision and evidence remain independent of cleanup.

## Inspect and recover

Resolve `<claudna-root>` using `../_shared/claudna-root.md`. Run the bundled helper against the existing store. Neither command calls a worker.

```bash
python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile --dry-run
python3 -B -S "<claudna-root>/scripts/delegate.py" reconcile
```

The first command inspects without writing. The second retries deterministic cleanup under the shared lock. SessionStart retries when an active pointer exists. Ordinary Codex preflight checks identity, coordination and CLI availability. A ready result can include active jobs. Launch checks the actual workspace and access mode under the lock. Separate checkouts may run concurrently, including linked worktrees of one repository. Two readers can share a checkout. An editor excludes both readers and other editors, including through aliases and subdirectories. Authentication and model access are established by the native call.

* **Terminal pointer or missing cleanup.** Reconciliation finishes a matching terminal pointer. After removal, only a matching recorded finish authorizes a missing `cleaned` event. If the verified history is read-only, `cleanup_write` reports the pending append. Unrelated work can proceed. Retry reconcile when write access returns.
* **Missing finish.** A cleared terminal payload stays under `sessions/<parent>/delegation/` as `<job>.json`, `<job>.simplify` or `<job>.receipt`. A later capture or restore can lack the job entirely. The diagnostic preserves the gap. No child, finish or decision is added. A previous operator recovery records termination only and leaves the native result incomplete.
* **Busy or unresolved.** A launch blocked by `workspace_conflict` reports the existing parent and job. Wait for it or choose an independent worktree. An earlier launcher that still holds the store lock can block all new launches until it exits. For unverified exit, inconsistent ownership, damaged records or conflicting history, preserve the workspace, pointer, payload and lock. Check the reported parent and job against the original worker and store receipts. Escalate unresolved termination to the operator. Removing the pointer alone cannot resolve an unknown worker.

The launcher writes the session payload before the active pointer. A crash or partial restore can leave an orphan anywhere in the store. Reconciliation therefore checks all payloads, grouping jobs by parent to avoid rereading the same lifecycle for each job.
