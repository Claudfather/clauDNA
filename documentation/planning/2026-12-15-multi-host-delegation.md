---
title: "Multi-host plan — Grok Build as a Delegate coordinator"
type: plan
status: active
owner: "clauDNA maintainers"
created: 2026-12-15
updated: 2026-12-16
---

## Summary

**Routing decision, 2026-12-15.** Claude Code delegates to Codex. Codex delegates to Claude Code. Grok Build can coordinate either native worker, based on availability and the task. Grok needs no worker implementation of its own. Keep this work in multi-host support, independent of the delivery workflow.

The [Delegate table](../../skills/delegate/SKILL.md#route-by-native-host) owns the routing rule. The coordinator is the application running Delegate, even when its selected chat model comes from another provider. Honor explicit provider, model, procedure, account and billing choices. Select once before dispatch.

## Evidence

- The multi-host integration baseline at `e936c85` derives discovery probes from the intersection of three shipped manifests. Cursor excludes Delegate, so this also excluded it from an unrelated Grok Build probe. The explicit [discovery fixture](../../scripts/discovery_fixture.py) now includes Delegate on request. Its contents are for inspection only.
- [Delegate](../../lib/claudna/delegation.py) checks the recorded parent, starts a native process and records completion, cleanup and acceptance separately. [Session events](../../lib/claudna/session_store/events.py) distinguish Grok Build session ownership from the two native worker transports. The shipped selections are unchanged.
- On the pilot machine, `grok-build --help` identified the Cursor editor. An executable name cannot establish the current chat identity, available agent controls or worker access.

## Implementation Plan

### Dependencies

Use the multi-host package inventory and isolated discovery fixtures. Verify the actual Grok Build surface, current native session identity, process input, wait and exit observation. Check access to each native worker independently. A working Claude route can qualify while Codex is unavailable, and vice versa.

### Blocks

Only the affected Grok Build pairing waits for its own evidence. Existing Claude Code and Codex routes remain usable. Grok worker support, background summaries, transcript parsing and changes to Cursor hooks are outside this work.

### Steps

1. **Discovery and instructions.** Test the named Grok Build Delegate fixture and its companion file without exposing other restricted skills. Keep the default comparison set and shipped selections unchanged.
2. **Coordinator identity.** Bind a verified Grok Build session to the existing parent record. Accept native evidence available at invocation without requiring unrelated hook features. If the host cannot supply trustworthy ownership, retain the brief and identify the missing step. Never guess an ID, borrow another host's session or fabricate capture.
3. **Launch and recovery.** Separate coordinator recognition from worker transports in session events, request validation and recovery. Reuse Delegate's existing foreground lock, workspace checks, native commands and settlement. Select an eligible provider before creating a job. Check only that worker's requirements. Preserve an unresolved job by identity through interruption. A lost response never authorizes a second launch.
4. **Qualify each direction.** Exercise a read-only consult and a bounded edit per available pairing in a disposable workspace. Verify actual host, worker identity, requested and observed model where known, changed paths, tests, exit, settlement and cleanup. Record gaps separately. Only advertise a route once it works on the named surface.

## Test Plan

| Case | Expected result |
| --- | --- |
| Claude Code or Codex coordinates while both CLIs are present | Send one job to the opposite provider. |
| Grok Build has one eligible worker | Choose it even if the other is missing, signed out or out of quota. Exercise both directions. |
| Grok Build has both | Respect explicit selection. Otherwise use task fit and verified cost, then choose one. |
| Neither qualifies, or the pinned provider or model is unavailable | State the specific limitation. Launch zero jobs. |
| Missing parent evidence or only an editor command | Preserve the brief. Launch zero jobs. |
| Timeout, lost reply or late completion | Reconcile the original job. Never dispatch a replacement on uncertainty. |

## Verification Checklist

- [x] The routing table and the explicit Grok Build discovery probe have local coverage.
- [x] The local Grok Build Agents Window verified the same conversation across multiple shell calls, launched both native CLIs, and recorded both unsuccessful exits, rejections and cleanup.
- [x] In that same window, four offline worker cases passed, covering a read and a bounded edit for each protocol.
- [x] A native Grok Build session owns an observed Claude job through acceptance and cleanup.
- [x] A native Grok Build session owns an observed Codex job through acceptance and cleanup.
- [x] Existing directions and interrupted-job recovery have deterministic coverage, including a lost reply that blocks switching workers.

## Local qualification, 2026-12-15

The source pilot used the **Agents Window on This Mac** in the Cursor 3.32.25 application. The shell supplied `CURSOR_AGENT=1`, a conversation UUID, and a matching directory in `CURSOR_AGENT_STORE_FILES_DIR`. Only the conversation identity and ordinary job metadata are needed. Delegate opens one parent with source `delegate` on first dispatch. It records no transcript or activity segment. The separate Grok TUI and marketplace distribution remain unqualified.

The two native workers were Claude Code 2.1.348 and Codex CLI 0.178.0-alpha.5. Both login checks exited zero in Grok. The Codex executable directory was added to the individual test process's PATH. Each case requested the native default model. The served model was unknown. No account, hook, permission or global PATH changes were made.

| Coordinator | Worker | Read-only consult | Bounded edit |
| --- | --- | --- | --- |
| Codex | Claude Code | Exact random line returned, accepted | Only `normalize.py` changed, failing check passed, accepted |
| Claude Code | Codex | App-server initialization denied, exit 1, rejected | Held after unsuccessful read |
| Grok Build | Claude Code | 150-second timeout, observed exit −9, rejected. Cause unknown | Held after unsuccessful read |
| Grok Build | Codex | App-server initialization denied, exit 1, rejected | Held after unsuccessful read |
| Grok Build | Offline CLI fixtures | Both returned the exact random line | Both changed only `normalize.py` and passed the failing check |

The coordinator checked the committed base, tracked, untracked and ignored paths, native completion and child identity, then verified the settlement and cleared coordination pointer. Each worker direction had its own pinned test. No failed job was redirected. All observed exits settled and cleaned up. In the initial Codex → Claude edit, an ignored Ruff cache failed the scope check. That rejection stands. The accepted case used a fresh fixture with the cache outside the measured checkout. Grok denied initialization of a nested Git repository before launch, so the test used prepared checkouts.

**Mixed versions.** The installed 0.36.3 launcher and the integration baseline rejected even a released Grok JSON record during reconciliation. The pilot now keeps every unresolved job visible to those readers and retains released Grok records as `.receipt` files. The pilot rechecked all six Grok jobs across two isolated stores. Both older readers then reported idle, and the new reader verified all six records. Recover interrupted Grok jobs with the new helper.

For a new qualification, use a disposable checkout with a committed input, an intentionally failing normalization check and a clean tree. From the actual agent shell, use the [Delegate procedure](../../skills/delegate/SKILL.md#procedure) with one pinned provider. Ask for an exact read of an unpredictable single line. After acceptance, assign only the normalization function, run the check independently and verify the complete diff. Inspect `status --host grok-build` and `reconcile --dry-run` before leaving. An unavailable worker or sandbox denial leaves that direction open. Offline results cannot qualify a live route.

## Local requalification, 2026-12-16

Fresh checkouts used the same CLI versions and the [one-time launch procedure](../../skills/delegate/native-clis.md#one-time-launch-approval). Each coordinator requested native access for each standalone launch with its exact input. Verification, settlement and recovery checks ran under normal permissions. The hosts allowed execution. Whether either host displayed a prompt is unknown. No persistent permission or worker policy changed.

| Coordinator | Worker | Read-only consult | Bounded edit |
| --- | --- | --- | --- |
| Claude Code | Codex | Exact random line, accepted | Only `normalize.py` changed, check passed, accepted |
| Grok Build on This Mac | Claude Code | Exact random line, accepted | Only `normalize.py` changed, check passed, accepted |
| Grok Build on This Mac | Codex | Exact random line, accepted | Only `normalize.py` changed, check passed, accepted |

All six jobs exited zero with distinct child IDs, no reported denials and cleared coordination records. Grok Build used one conversation for both workers. Each edit started from a failing check. An empty ignored Claude directory predated the Claude coordinator's edit job. It contained no worker files. All three routes requested the worker's native default model. The served models were unknown.

This qualifies the local source package on the named hosts. Codex → Claude Code passed on December 15 and was outside this rerun. The earlier failed jobs remain rejected. The successful Grok Build → Claude Code run leaves the cause of the earlier timeout unknown.

## What NOT To Do

Do not switch accounts, widen worker permissions, grant persistent exceptions, send trial jobs to choose a provider, treat a model label as a session identity or change the delivery skills to compensate for a missing coordinator.

## Context

This is a separate phase of the multi-host effort. The user chose the routing policy. Native qualification and release remain separate decisions.
