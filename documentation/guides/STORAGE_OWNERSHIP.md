---
title: clauDNA storage ownership
type: knowledge
status: current
owner: claudna
created: 2026-11-11
updated: 2026-11-30
---

# Storage ownership

`R` is the absolute effective clauDNA root: `CLAUDNA_STATE_DIR` when set,
otherwise `$HOME/.claudna`. An explicit CLI `--root` selects the same contract
for that invocation. A missing home without an absolute root is an error.
Configuration chooses the root; it is not a promise of hostile-symlink isolation.
Existing ancestor directories remain trusted and are never chmodded by allocation.

## Owners and exceptions

| Owner | Location |
|---|---|
| Native session | `R/sessions/<exact-native-id>/` |
| Global preferences, coordination, compatibility observations | Named paths directly beneath `R` |
| Explicit standalone maintainer/CI operation | `R/operations/op-<32 lowercase hex digits>/` |
| Native host logs, transcripts, authentication, settings, memory and installations | Host-owned location, unchanged |
| Intentional source/configuration edits and Git worktrees | Selected project/workspace |
| Explicit artifact export/publication | Requested destination; preserve the canonical owned artifact |

No timestamp, cwd, latest-session selection, invented ID, OS-temp fallback or
operation-ID fallback supplies missing native ownership. Global coordination
may point to a session but cannot become its full payload store. This contract
extends the existing session store; it adds no analytics store or lifecycle kind.

## Manual allocation

Invoke the directory entry point from the actual loaded package, with `-B`:

```sh
python3 -B "<loaded-package>/lib/claudna/session_store" paths --host codex --session "<verified-native-id>" --kind artifacts --create
python3 -B "<loaded-package>/lib/claudna/session_store" scratch --host codex --session "<verified-native-id>" --label review
```

The examples require actual resolved values. `paths` is a pure lookup unless
`--create` is supplied. Kinds are `scratch`, `artifacts`, `handoff`, `hooks`, and
`delegation`. Creating the handoff path creates only its parent, never an empty
handoff. Scratch is uniquely allocated beneath the session's `scratch/` with
an ASCII label `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. New directories are 0700 and
owned files are 0600. Allocation failure returns nonzero without a fallback.

`--host` binds the provider. A caller must first obtain its real native session
identity through the host surface. Known environment identities and retained
lifecycle provider must agree with the supplied owner. CLI syntax validation
alone does not establish that a host delivered its ID. Missing/conflicting or
unresolved identity means no persistence; interactive workflows explain the
limit and automatic writers fail open. Cursor remains hook-free.

Explicit manual artifacts work with capture disabled and never enable capture
or synthesize lifecycle records. Artifact-only directories (including interrupted
empty allocations) differ from captured sessions. Existing lifecycle, event or
projection remnants without a valid opening remain partial/corrupt and visible
to diagnostics. A later genuine session opening can preserve and adopt the
artifact directory. `exists()` and session enumeration retain their physical
meaning; readers requiring lifecycle evidence use `capture_state` explicitly.
Unknown privacy never authorizes cross-session artifact discovery. Captured
lifecycle privacy remains authoritative, as do `consumers.json` acknowledgments.
Segment retention does not delete arbitrary artifacts or handoffs.

## Standalone maintainer operations

```sh
python3 -B "<loaded-package>/lib/claudna/session_store" operation-dir --label qualification --create
python3 -B "<loaded-package>/lib/claudna/session_store" operation-dir --operation-id "<allocated-operation-id>"
```

The label form requires `--create` and generates an exclusive operation ID.
The explicit-ID form is read-only unless `--create` is supplied; creation fails
on an existing directory. Allocation returns the absolute root containing
`scratch/`, `artifacts/` and `operation.json` with version, operation ID and label
(null for explicit-ID allocation). Partial failures identify the exact retained
allocation; a retry never adopts an existing directory. No session index or
lifecycle event is created. This interface is only for explicitly invoked
standalone work, never a host workflow missing its native identity.

After the exact writer has been observed exited, its owner may remove only its
exact scratch allocation. Unknown/running writers retain their scratch.
Abrupt termination can leave private residue: no age sweep or broad deletion is
authorized. Durable artifacts and operation markers survive scratch cleanup.

## Capability and cutover gates

| Surface | Native identity source to qualify | Evidence requirement |
|---|---|---|
| Claude hook | Native event `session_id`, provider claude | Actual hook plus ordinary scratch/artifact write receipt |
| Claude local/plugin skill | Rendered `${CLAUDE_SESSION_ID}` | Actual invocation; a raw file read or shell variable is insufficient |
| Codex hook | Native event `session_id`, provider codex | Actual hook receipt, separate from Desktop skill execution |
| Codex skill | Surface-provided native thread/session ID; present aliases agree | Bind the actual surface and qualify each materially different identity-delivery mechanism |
| Cursor hook-free skill | Native identity transport remains to be established | Actual hook-free invocation and write receipt; no added hooks |

Each receipt binds loaded revision, host version and surface, identity source,
ordinary write outcome, capture-off behavior, and observed filesystem effects.
Unobserved surfaces remain unverified. Qualify each materially different identity
mechanism. Reuse a result only when the relevant source is equivalent.

The five-phase implementation landed in [#477](https://github.com/Claudfather/clauDNA/pull/477)
and shipped in [v0.35.0](https://github.com/Claudfather/clauDNA/releases/tag/v0.35.0)
under an owner-approved D6 exception. The shipped defaults cover allocation,
runtime ownership, scoped continuity, and native-session workflow artifacts.
[Post-merge evaluation](https://github.com/Claudfather/clauDNA/issues/476) tracks
deferred native, publication, consumer, and recovery checks. Future storage
cutovers need a specific qualified recovery artifact or approved forward recovery.

## Runtime writers

### Session continuity (phase03 source contract)

Continuity payloads belong to the verified native session at
`R/sessions/<native-sid>/handoff.md`. The qualified host surface supplies the
real native SID/provider; no cwd, timestamp, operation ID, or reconstructed
identifier may fill a missing value. The CLI returns the absolute handoff path.
That current artifact location is distinct from the source session identity in
a resolved predecessor or artifact reference.

`handoff-write --session <sid> --host <host> [--background] [--no-publish] --json` accepts a
complete v2 document on stdin. The runtime validates its v2 schema, absolute
cwd, UTC timestamp, and 1 MiB bound, then persists it atomically. It does not
create lifecycle records. Capture-off suppresses background writes; an explicit
manual user request may still write when native identity is verified. No writer
manages `.gitignore`.

For a compatibility window, `handoff-write` can also refresh the per-cwd file
0.34.x wrote, `<cwd>/.claude/session.md`, for readers that still use that
location (Claudfather/Claudlobby#2924). The header's cwd must resolve to the
latest recorded working directory or a directory in the same verified Git
worktree. The recorded repository name alone cannot identify a worktree.
An absent or unverified origin, including a capture-off session without
lifecycle records, skips the copy and leaves the session-owned write intact.
The copy is the same handoff, written atomically, and only over an existing
regular file in a real `<cwd>/.claude/` directory. It never creates the file or
the directory, because a repository can track `.claude/` without ignoring
`session.md`; it never follows a symlink at either, and never fails the
session-owned write. Handoffs with the
[session-owned workflow evidence section](../../skills/session/templates.md#format-rules)
stay in the session store. A private session's handoff without that section
remains eligible within its project. A block between `<!-- <name> begin -->` and
`<!-- <name> end -->` lines belongs to the host. Both the copy and the
session-owned write keep those of the file they replace, byte for byte and in
their order, at the end of the new one. The copy never adds or changes the host's
canonical references. A host refresh
envelope, ambiguous markers, or a file too large to inspect causes the copy to
report `failed` and preserves the existing file. The check inspects the current
file before the atomic replacement. A host write between those operations can
be overwritten. Turn off the compatibility copy while another writer may update
the file. Concurrent preservation requires coordination with that writer.
The result reports the outcome as `legacy_copy`.
`CLAUDNA_HANDOFF_LEGACY_COPY=0` turns it off. Resume and the SessionStart
briefing read the per-cwd file only when no scoped pointer resolves. Once
Claudlobby reads the session-owned path, a later release removes the copy, with
notice.

Scoped continuity pointers are indexed under
`R/continuity/<sha256-canonical-scope>/index.json`. Scope is an absolute realpath
workspace or an explicit stable runtime key. Resolution matches kind and scope;
ambiguous matches require a workflow selector or explicit source SID. There is
no latest selection or session-directory scan. Publishing uses compare-and-swap
when replacing an existing reference; one left by a session now marked private
needs no hash. A stale, ambiguous, or corrupt pointer
stops resolution and does not trigger legacy fallback. An entry that a session
left before it was marked private is skipped instead: with no other match the
answer is `none`, and its `reason` says that something was left out without
naming the session. Payloads remain in their
owning session and are not copied into the index. `continuity context --privacy
public|private --scope <scope>` writes artifact-only discovery metadata under
the current native session; public permits local cross-session discovery, while
captured private lifecycle privacy remains authoritative. Context publication
does not open a session or emit lifecycle events. `continuity artifact-path`
resolves artifact references separately from handoff references.

After a verified write, `handoff-write` publishes the session's own handoff
reference in the same command, so the pointer cannot lag the save it names
(#496). A non-private captured session publishes for the workspace its recorded
cwd binds, under the `session` workflow; private and capture-off sessions stay
local. The compare-and-swap expects the reference recorded when the session
opened: the store's opening SessionStart (startup, clear or fork, never resume)
writes `artifacts/continuity-start.json` in the new session, holding that
workspace's `session` handoff reference hash, or null when it had none. The
write then replaces that reference, fills an empty slot, or keeps the session's
own. A reference another session published after this one opened, or any other
session's when there is no record, stays in place and is reported as `conflict`,
which names that session only while it is public. What a session now marked
private left in the index is dropped by the next handoff write or legacy import
that reaches the index.
The result's `publish` reads `published`, `local`, `conflict`, `unavailable` or
`kept` and never changes the write's own outcome. A checkpoint passes
`--no-publish` to keep the pointer where it is. Resolution only reads.

Legacy import reads only an explicitly selected source. The caller binds the
selected bytes with `--source-sha256 <hex>`; import verifies that digest before
mutating state. The source remains read-only. The importer converts a copy to
v2, writes an immutable receipt under the destination session's
`artifacts/imports/<source-key-hash>/<source-sha256>.json`, durably writes the
handoff, then publishes the pointer. The same fingerprint is idempotent across
targets; changed content needs an explicit `reimport`, unless the only handoff
references there were left by sessions now marked private. A failed import does not
publish a pointer. These are staged source contracts; native-host and external
consumer acceptance remain pending.

The compatibility feed is global at `R/telemetry/skill-events.jsonl`, with its
prune lock/marker and sanitized file-level diagnostic sidecars. An override must
be absolute and inside R; invalid configured destinations produce a bounded
notice without feed writes or silent redirection. Existing schema, population,
null-SID rows, privacy locks, child suppression and opt-outs are preserved.
Explicit telemetry-on with capture off is a standalone observation. A canonical
skill event and its compatibility row describe the same invocation, not two uses.

Automatic startup/formatter scratch uses the native event owner. Missing identity
or allocation skips the scratch-dependent part and never falls back to OS temp.
Only the invocation's allocated directory is removed after its writers exit.
Permissions/reflection/attributable diagnostics and summary stderr live in the
session's `hooks/`; global bootstrap/whole-store diagnostics retain fixed codes
and counts. Health exposes aggregate counts without payload/private identity.

The optional startup release check shares `R/release-check.json` across projects.
It stores the last check time, stable tag or null, and per-host reminder times.
Concurrent starts skip a busy `R/.release-check.lock`. Neither file contains
project paths, session IDs or credentials.

Delegation holds `R/delegation/.lock` during admission and cleanup. The private
version-2 `active.json` index (up to 1 MiB) lists version-1 pointers containing
`version`, `job_id`, `parent_sid`, and `parent_provider`. Each points to a
32 KiB record under its parent session. A version-2 running record identifies the
canonical Git worktree, device, inode and access mode. The launcher locks that
record before publishing its pointer and keeps the lock while the worker runs.
Only live read-only jobs can share a worktree. A lost launcher leaves its worktree
protected. On observed exit the launcher writes a version-1 terminal record
and removes only that job from the index. The last removal clears the index.
Simplify records include a field that older launchers cannot interpret. The
`.simplify` suffix keeps those records out of their scan after cleanup. Use the
launching package to reconcile and settle the job. Older launchers fail closed
on a populated version-2 index.
Existing single pointers retain their original recovery rules.
Legacy full records are recognized read-only without migration. Unresolved or
unknown legacy slots are retained; known-terminal legacy coordination keeps its
existing exact-match cleanup, including absent parent history. Unknown execution,
missing payload, identity/provider mismatch, corrupt parent history and orphans
retain evidence and never cause a relaunch. An older reader treats a
new pointer as unknown. A known-terminal payload permits pointer cleanup without
recreating absent parent lifecycle history; payload/artifacts remain.

Runtime entrypoints suppress bytecode; existing caches are not deleted. Authorized
repo-list saves use `R/repo-health-repos.txt`; authorized legacy-install cleanup
backs up under `R/backups/legacy-install/<run>/`. Old saved lists/backups are
read-only inputs for explicit discovery/restore, never silently migrated.


## Workflow artifacts and explicit editions

`--output artifacts` and `/claudna:publish --to artifacts` are the defaults for
generated durable output, including with `--auto`. Repository, vault, GitHub and
Notion editions remain explicit exports. `session` remains a chat-only alias
with no intermediate file allocation. Missing native identity or ordinary write
permission makes persistence unavailable without an OS-temp or operation fallback. These Markdown contracts and static assertions do not establish
native execution or publication acceptance.

Use the shared allocator with the actual current native owner. Promotion from
scratch validates the selected document/family, atomically installs finished
files into artifacts, and verifies content before exact scratch cleanup. An
already canonical source stays in place. Publication exports only the selected
finished revision/assets and retains its canonical source on success, failure,
cancellation and uncertainty. A private receipt in current-session artifacts
binds source path/content hash, destination and actual returned result; no
export-link rewrite changes the canonical source. Unknown/running writers keep
their scratch; observed exit authorizes only the exact owned allocation's cleanup.

An explicit prior canonical plan need not have been published into the pointer
index. Validate the selected file before reading it:

```sh
python3 -B "<loaded-package>/lib/claudna/session_store" continuity artifact-path --session "<current-native-id>" --host codex --scope "runtime:<selected-key>" --from-session "<source-native-id>" --path "<absolute-canonical-plan>" --json
```

The explicit-path form requires `--from-session` and excludes `--workflow`.
The source must be a regular artifact file confined to its owning session;
other-session material additionally requires valid public scope metadata or
public captured lifecycle scope. Private/unknown/corrupt/unbound sources return
unavailable. The same owner may read its own private/manual artifact without
capture events. Validate every selected phase in a family, not just its master.
Pointer selection remains available without `--path`; neither mode selects the
latest session. Canonical plans become terminal in place, with original source
and revision authority preserved. Frozen inputs use a separate adaptation record
and the new run's ledger; repository archival applies only to explicitly selected
project/legacy plans.


## Maintainer qualification

The existing `scripts/release_toolchain.py` reuses runtime root, native owner
validation and operation allocation. Its `owner-dir --label qualification`
command selects coherent native context or an explicit `--session` / `--host`
pair. Only callers outside host workflows may pass `--standalone`; malformed
available identity never falls through to an operation. Make targets accept
these flags through `STORAGE_OWNER_ARGS`, with no fallback default. Pure
read-only floor/report operations allocate no owner.

Internal work and canonical receipts stay beneath that owner's scratch and
artifacts. Explicit package, release, routing and canary destinations remain
fresh exports. Private HOME/TMP/profile controls cannot redirect the previously
selected clauDNA root. The release script's same-directory temporary manifest
and changelog replacements are intentional project edits.

Qualification extends the existing package fixture: snapshots record paths,
types, modes and content digests before and after hooks; host settings, auth,
transcripts, memory and project sentinels remain unchanged. A writable package
exercises hooks, the actual detached sweep (observed exited), and directory CLI
helpers with bytecode caching otherwise enabled. A candidate-as-mock-recovery
fixture reads retained new-layout continuity and writes only under R. It does
not qualify a rollback artifact or native/consumer recovery acceptance.

Exported qualification reports distinguish fixture results from native and
consumer acceptance. Canonical private receipts bind the source commit, archive
hash, export digest, and write-set evidence. The fixture's storage-cutover
verdict describes the evidence in that report. The v0.35.0 exception and future
release decisions are separate records.
