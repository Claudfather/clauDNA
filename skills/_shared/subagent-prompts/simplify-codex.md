# Codex simplification procedure

Use after verification, at the caller's existing diff threshold. This is clauDNA's
procedure; it does not assume a native Codex `/simplify` command. Read
`../../_shared/codex-tools.md` before dispatching.

Use [Delegate isolated cleanup](../../delegate/SKILL.md#isolated-cleanup) once on the owned changes. Prefer native Claude Simplify on Sonnet. When Claude is unavailable and the procedure is unpinned, assign one Codex Sol worker (`gpt-6.2-sol`) the same behavior-preserving goal. The following are considerations for that worker. Leave implementation choices to it.

- **Reuse:** Find duplicated logic or existing helpers that remove repetition
  without coupling unrelated responsibilities. Cite the reusable implementation.
- **Simplification:** Find unnecessary branches, state, wrappers or abstractions.
  Propose the smallest equivalent behavior and identify constraints it must preserve.
- **Efficiency:** Find avoidable repeated work, unbounded operations or unnecessary
  allocations in changed paths. Require a concrete trigger; avoid speculative tuning.
- **Altitude:** Check responsibilities and boundaries. Remove implementation detail
  from higher-level policy and keep shared contracts in their owning layer. Do not
  introduce a framework to solve a local problem.

Review the returned edits against the original input. Apply only justified in-scope changes, rerun the caller’s checks and settle the job. Preserve the caller’s work and any unresolved edits on failure. Record the procedure, model, changed paths and verification. A separately required independent review still needs a fresh reviewer.
