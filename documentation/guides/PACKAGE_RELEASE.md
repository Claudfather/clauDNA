---
title: "Exact-commit package qualification"
type: knowledge
status: current
owner: claudna
created: 2026-11-04
updated: 2026-12-21
---

# Exact-commit package qualification

The maintainer package is a full tracked Git export. It is an artifact for review
and release qualification; generating it does not install, publish, promote or
update a user's plugin. The runtime and pure package export remain stdlib-only.
Qualification uses the pinned development toolchain in `requirements-dev.txt`.

The export includes contributor tooling and optional setup resources such as
`project-template/`, `shell/` and `snowflake/`. Packaging those files does not
register or execute them. Host manifests select plugin components; the
[setup guide](../../SETUP_GUIDE.md#optional-setup-resources) explains which
resources a user applies manually.

## Qualification toolchain

Use Python 3.12, matching the development CI baseline, to create and select a
virtual environment before qualification or release checks. Then install the
repository's pinned development dependencies:

```sh
python3.12 -m venv /absolute/claudna-release-venv
source /absolute/claudna-release-venv/bin/activate
make deps
```

With that environment active, the Makefile's `python3` and each subprocess use
its interpreter. Direct script invocations can instead use
`/absolute/claudna-release-venv/bin/python3`. A prior user-site `make deps` install
does not satisfy qualification: its private HOME and disabled user site
deliberately exclude ambient packages. The shared preflight checks that the
selected interpreter can import YAML, Ruff and pytest under `-I -B`, and fails
with setup instructions before creating qualified-build output. It never
installs dependencies or accesses the network. Standalone qualification uses
the same preflight; pure `make package` does not need development packages.
The plugin runtime's Python 3.9 floor is separate from this development setup.

## Build and inspect

Run from the source checkout with an explicit ref and a new absolute output
directory whose parent already exists:

```sh
make package PACKAGE_REF=<commit-or-ref> PACKAGE_OUTPUT=/absolute/new-output
make qualify-package PACKAGE_REF=<commit-or-ref> PACKAGE_OUTPUT=/absolute/another-new-output
```

`qualify-package` builds and qualifies in one call. To qualify an existing,
previously unqualified output:

```sh
python3 scripts/qualify_package.py --package /absolute/new-output
```

The ref resolves once to a full commit SHA. Every byte comes from that commit's
Git blobs, including development files and auxiliary resources. Untracked files,
dirty working files, and Git export attributes cannot alter the package. There
is no distribution allowlist. Symlinks, submodules, non-regular Git modes,
escaping paths and case-colliding file names are rejected. Tracked executable
bits are preserved.

Standalone commands execute the maintainer tooling in the caller's checkout;
the ref identifies exported content, not necessarily that tooling's revision.
The release controller runs the tooling from its exact candidate checkout so
the checked source, exporter and staged runtime share the candidate commit.

The output contains:

| File | Purpose |
|---|---|
| `package/` | Relocated source tree, made read-only before qualification |
| `package.tar.gz` | Source archive with sorted paths, Git file modes, zero uid/gid/mtime, empty owner names and deterministic gzip header |
| `package.sha256` | SHA-256 of the archive |
| `receipt.json` | Commit, version, archive hash, every tracked file hash and Git mode, and descriptor hash |
| `claude-marketplace.json` | Reviewable SHA-pinned Claude descriptor; live registration is unchanged |
| `qualification.json` | Written only after all staged checks pass; binds the same commit, version and archive hash |

Building the same commit with the same toolchain produces identical archive and
receipt bytes. Existing output directories and existing qualification receipts
are never overwritten. Failed qualification leaves its artifact for inspection
without a passing qualification receipt; use a fresh output for another attempt.
The source archive retains Git's `0644`/`0755` modes; its staged tree uses
`0444`/`0555` so checks cannot casually modify the candidate. Checksums establish
consistency, not publisher authenticity.

## Export portable skills for review

Add `--portable` to the source build to generate a separate
[Agent Plugins 1.0.0](https://agent-plugins.org/specification) directory.
The builder uses the pinned development toolchain above to check the selected
source entries and their invocation policies. Ordinary source exports still
use only the standard library.

For a standalone maintainer build outside a host session, run the following
from the trusted candidate checkout. Within a host workflow, supply the
native owner arguments in place of `--standalone`.

```sh
python3 -B scripts/package_release.py --ref HEAD --output /absolute/new-output --standalone --portable
```

The complete source archive and its receipt keep their original format.
The additional `portable/` directory holds a read-only `package/` tree,
`package.tar.gz`, `package.sha256` and a child `receipt.json`. Its receipt
records the source commit, archive and receipt digests, inputs and output
file hashes. Keep both receipt digests with the build record.

- For a plugin loader, the portable root is `portable/package/`. Its
  `plugin.json` selects the standard layout. Never put that file at the
  source root, where discovery could expose unrelated skills.
- For an [Agent Skills](https://agentskills.io/specification) loader,
  use the same self-contained directories under `portable/package/skills/`.
  Each name matches its directory. Choose only one route per client.
- `claudna-status` checks whether an authorized Bash shell resolves
  `claudron`. It never runs the binary. A missing tool permission leaves
  availability unknown. Vault health and configuration require the full
  workflow with its redaction and storage support.
- `claudna-verify-completion` keeps the verification procedure and the
  decision about visual evidence. Required checks still need the host's
  actual tools and permissions. The package supplies no media uploader.

For an independent implementation check, explicitly ask
`claudna-verify-completion` for `spec-reviewer`, `code-reviewer` or both.
Supply the authorized base and head revisions, scope and requirements.
The spec reviewer needs the full changed files. Quality review requires
a passing spec checklist covering the exact base, head, scope and requirements.
A narrower review on the same head cannot qualify. Recheck those inputs
before crediting each result. Requesting both runs them in that order, with
a separate fresh child for each. Ordinary verification starts no reviewer.

Every loader gets the same role bodies from [agents/](../../agents/).
The exporter verifies their source policies and hashes, then puts plain
Markdown under the verification skill's `references/`. The host receives
no agent registrations, model selection or tool grants. Review changes to
these prompts and policies before updating `REVIEWER_SOURCES`.

The parent must observe a fresh same-provider child, enforced read-only
scope, and a matching completed wait with the full report. A tool-free
child can review a complete supplied snapshot. Check effective permissions,
including inheritance and overrides, before sharing inputs. If unavailable,
name the missing capability and leave the review unsatisfied. A role report
does not authorize writes, substitute for fresh checks, or satisfy a
separate PR review, Polish or release gate.

The following entries use **chat only**. Use a plain request. The planning
and diagnostic entries also accept explicit `--output session`. Invoke Synthesize directly
with the question and sources. The source workflows keep their existing defaults.

The [shared synthesis reference](../../skills/_shared/synthesis.md) currently
ships only in the full package. Its presence does not activate the
[approved workflow placements](SYNTHESIS.md#approved-placements). When a
portable skill adopts the reference, bundle it inside the exported skill
and rewrite the link for that directory. For Synthesize, review the changed
source before updating `SYNTHESIZE_SOURCE` in [the exporter](../../scripts/portable_skills.py).
Check the portable output without access to the source checkout. Keep the
standalone command explicit and chat-only. Record [observed use](SKILL_AUTHORING_GUIDE.md#testing-shared-instructions)
separately from package inspection.

| Portable skill | What to supply | Result in chat |
|---|---|---|
| `claudna-audit tech-debt` | A project area such as `src/api` | Prioritized code observations with caller and verification checks |
| `claudna-audit booby-traps` | One safeguard and its suspected failure, such as an expired CI exemption | Evidence for or against the failure, who would notice, and how to verify a proposed correction |
| `claudna-audit docs` | A documentation folder or file set and the source to compare | Confirm the inventory, then review contradictions, omissions and unknowns |
| `claudna-audit access-path` | One operation, its expected behavior and at least two named interfaces at the same revision | Compare the adapters and shared code, with evidence for each difference |
| `claudna-investigate-app` | Symptoms, timing, changes, impact and redacted excerpts from the same incident | A backward trace, confidence in the diagnosis and the smallest missing observation |
| `claudna-product-vision` | A focus area and code showing what exists today | Confirm the capability map, then select among scored ideas and combinations grounded in that code. |
| `claudna-product-enhance` | A list of product issues or a request to discover gaps | Confirm the codebase context, validate the list or discuss intent and gaps, then choose ranked improvements. |
| `claudna-weigh-development-paths` | A development decision and relevant code | Seven-dimension comparison, tradeoffs and recommendation |
| `claudna-forge` | A new workstream and constraints | Phased draft with evidence, open decisions, risks, tests and a structural check |
| `claudna-synthesize` | An explicit request, question, and selected sources | A layered answer in chat without new research or delegation |
| `claudna-adversarial-review` | The complete plan in chat and its supporting evidence | One review covering the pre-mortem, seven lenses, alternatives and verdict |

Both product entries stop at selection. The exporter embeds the canonical
interview questions and gap categories in Product Enhance for discovery,
so it can run without opening files outside the project. Triage is a
static assessment and leaves runtime reproduction unverified. Neither entry
generates a mission document, design, implementation plan or build handoff.
Those outputs require the full workflows and their independent review.

Audit loads only the selected lens from the package. It uses authorized
native project reads and search or redacted excerpts supplied in chat.
If code or local history requires shell access, supply the relevant excerpts.
Missing evidence leaves the corresponding claim unverified. Audit skips dependency
freshness queries and full safeguard sweeps. Other lenses, filing issues,
remediation plans and independent review require the full workflows.
The source Audit requirement for `gh` covers publishing and repository
health queries. Neither operation is in the portable selection.

For example, `claudna-audit docs docs/ --output session` checks the active
documents in `docs/`. Confirm or adjust the file list and categories before
the scan. The inventory excludes archive and legacy folders. A local link
can be reported broken when the inspected tree establishes that the target
is absent. An inaccessible target remains unknown. The lens leaves external
links and setup execution unverified. It never edits or archives files,
marks plans complete or accepts `--output docs`.

For `claudna-audit access-path`, try “Compare the default page size for
search in the CLI and HTTP API. Both should return 20 results.” Supply the
applicable modes and revision. A difference in formatting can be intentional.
Missing dispatch code leaves a path unverified. The lens excludes security
reviews, live calls and whole-system discovery.

Investigate App uses only the material supplied in chat. Redact sensitive
information before sharing it. The host can retain conversations. The
portable entry never requests live access, collects logs, runs a reproduction
or proposes a fix. A deployment near the incident is evidence of timing
alone. Mismatched revisions or environments leave attribution unresolved.

The other entries need authorized read-only project access or equivalent supplied
evidence. Provide relevant issue and PR context in chat. They decline other
options, private artifact discovery, writes, publication and delegation.
The single review cannot satisfy an independent or multi-reviewer gate.
These are workflow instructions. Tool enforcement remains the host's job.

When changing a planning source, review its interactive gates, other modes
and inherited requirements against the rendered text before updating its
SHA-256 in `PLANNING_SOURCES` in `scripts/portable_skills.py`. Review the two
Product Enhance references in `DISCOVERY_REFERENCES` the same way. This check
catches changes outside the selected excerpts even after catalog regeneration.
For `DIAGNOSTIC_SOURCES`, check the source router, contracts, selected depth
files and investigation guides before updating the corresponding hashes.
Run the portable package tests and inspect a fresh export.

To check a received copy, use the same trusted tooling and the independently
retained **source** receipt digest from the maintainer record. This checks
the parent, regenerates the selection and compares the child files, archive,
checksum and receipt without running the delivered code.

```sh
python3 -B scripts/qualify_package.py --package /absolute/new-output \
  --inspect-portable --expected-receipt-sha256 "$retained_package_receipt_sha256"
```

This opt-in export contains no hooks, agent registrations, session capture
or provider settings. Inspection and the ordinary `--qualify` fixtures
provide no evidence of client installation, invocation or permission
enforcement. The [generated support table](PACKAGE_SUPPORT.md) continues
to describe the three existing distributions.

### Stage a project layout for review

The optional `--portable-host` selects a project-relative layout for the
same ten skills and seven references. The Grok Build Terminal UI and Antigravity
CLI layouts add `disable-model-invocation: true` only to Synthesize, as documented
for [Grok Build Terminal UI](https://docs.grok.com/build/features/skills-plugins-marketplaces)
and the [Antigravity skill frontmatter](https://antigravity.google/docs/build-plugins/#agent-skills).
The combined layout still uses one physical copy. The generic Agent Plugins
layout keeps its original frontmatter and direct-request instruction. This is
a packaging assertion, not native confirmation that either CLI enforces it,
and it does not qualify the desktop or IDE surfaces. Ironclad is not exported
because its independent workers are not qualified on these hosts. The separate
`--host` option still identifies the maintainer session.

| Target | Root inside `portable/package.tar.gz` | Discovery contract |
|---|---|---|
| `grok-build+antigravity-cli` | `.grok/skills/` and `.agents/skills.json` | Grok reads the skills directly. An [Antigravity discovery manifest](https://antigravity.google/docs/customization-discovery/?tab=cli#discovery-manifests) points to those same directories. |
| `grok-build` | `.grok/skills/` | [Grok Build Terminal UI](https://docs.grok.com/build/features/skills-plugins-marketplaces) reads individual skill directories. This layout omits `plugin.json`. |
| `antigravity-cli` | `.agents/plugins/claudna-portable/` | [Antigravity CLI workspace discovery](https://antigravity.google/docs/customization-discovery/?tab=cli) loads the plugin directory with its manifest. [Agent Plugins 1.0.0 requires CLI 1.5.9 or later](https://antigravity.google/docs/build-plugins/). |
| `opencode-v2` | `.opencode/skills/` | [OpenCode V2 project skill discovery](https://opencode.ai/docs/skills) scans this directory directly; there is no plugin manifest or installer. |

For a shared Grok Build and Antigravity project, use the combined target. It stores each skill and
reference once, without links or a plugin wrapper. The manifest resolves
`.grok/skills` from the project root. Its `include_only` lists the
exact names and filters only this Antigravity entry. Both hosts can discover
other skills independently. Check the resolved source before crediting
discovery, since [higher-priority skills](https://antigravity.google/docs/customization-discovery/?tab=cli#which-customization-wins)
can shadow the workspace names.

In OpenCode V2, `disable-model-invocation: true` omits Synthesize from the model’s advertised skill list; it is not an authorization boundary. The explicit entry is
`@claudna-synthesize`. Native discovery and behavior have not been verified,
and earlier OpenCode versions are not covered by this target.

Choose one target and a fresh output directory. Use the same target at
inspection time and supply the independently retained source receipt digest.

```sh
target=grok-build+antigravity-cli
out="../new-$target"
python3 -B scripts/package_release.py --ref HEAD --output "$out" --standalone \
  --portable --portable-host "$target"
python3 -B scripts/qualify_package.py --package "$out" --inspect-portable \
  --portable-host "$target" --expected-receipt-sha256 "$retained_package_receipt_sha256"
```

The child receipt records `portable_host`. Inspection reconstructs the
requested layout from the pinned source and rejects a mismatched or omitted
target. For file review, unpack only `portable/package.tar.gz` into a new
empty directory outside any active project. Preserve all hidden directories.
Never overwrite an existing `.agents/skills.json` or combine the shared
layout with either single-host export.

To check an existing project, add `--portable-project /absolute/project`
to the inspection command above. After verifying the export it checks the
declared entry files, references and any loader manifest at their expected
paths. They must match byte for byte, including the combined discovery
filter. Linked members and executable files fail the check. A customized
manifest fails comparison. Preserve it for review.

Use a stable project tree for the comparison. The command reads only
the declared project paths and writes nothing.
It returns the original receipt under `portable_receipt` and reports
`declared_project_files: matched` with `native_acceptance: unknown`.
Unrelated files, additional skills and discovery precedence remain unchecked.

These layouts establish no native acceptance or reviewer permissions.
The [Grok Terminal UI documentation](https://docs.grok.com/build/features/subagents)
and [source guide](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/16-subagents.md)
disagree on shell access for Explore. [Antigravity subagents](https://antigravity.google/docs/subagents/)
can inherit permissions. Apply the same effective permission checks above
before dispatch on either host.

## Inspect supplied workflow observations

Retain the SHA-256 of the trusted export's exact `receipt.json` bytes at build
time. The package producer's retained maintainer export record has this digest
in `receipt_sha256`. Use a digest you obtained independently of the directory
under inspection. It binds the full commit in that receipt to the staged file
hashes and modes, archive digest and pinned descriptor.

```sh
python3 scripts/qualify_package.py --inspect-workflow \
  --package /absolute/release-output \
  --expected-receipt-sha256 "$retained_package_receipt_sha256" \
  --observation native /absolute/native.json "$retained_native_sha256" \
  --observation consumer /absolute/consumer.json "$retained_consumer_sha256" \
  --observation recovery /absolute/recovery.json "$retained_recovery_sha256"
```

Each optional `--observation` selects a kind, a file and the independently
retained SHA-256 of its exact bytes. Observation files may be up to 1 MiB.
You can repeat a kind for different scenarios. Running
without observations gives the verified candidate identity for matching future
records. The command prints a JSON report to stdout. It works with existing
qualified exports, reads no owner state, writes no receipts, executes no packaged
scripts and needs only the Python standard library.

An observation is one JSON object. Native and recovery observations use the
following fields. A consumer observation also requires `consumer`,
`consumer_version` and `contract`.

```json
{
  "schema": "claudna.package-workflow-observation/1",
  "kind": "recovery",
  "candidate": {
    "commit": "<full commit SHA>",
    "version": "<package version>",
    "archive_sha256": "<archive digest>",
    "files_sha256": "<tracked file ledger digest>"
  },
  "host": "<observed host surface>",
  "host_version": "<observed host version>",
  "scenario": "<scenario exercised>",
  "loaded_package": {
    "loaded_from": "<observed loaded package location>",
    "files_sha256": "<digest of observed loaded file ledger>"
  },
  "status": "pass",
  "outcome": "<what the observer captured>"
}
```

The file ledger has the shape of the release receipt's `files` map. Its keys
are tracked relative paths and each value contains the Git `mode` string and
`sha256` of the file bytes. Hash the UTF-8 output of Python's
`json.dumps(ledger, sort_keys=True, separators=(",", ":"))` without a trailing
newline. Capture the loaded location and derive its ledger from the actual
files selected by the host. Copying the candidate ledger or recording a
displayed version alone provides no loaded-package proof. Record the outcome as
`pass`, `fail` or `unknown` and retain the observation digest at capture time.

The report identifies source checks and fixture qualification as
`not_inspected`. Native, named-consumer and recovery rows report accepted
supplied observations, including observed failures, or an `unknown` reason.
Missing, malformed, changed, different-candidate and unattested evidence stays
unknown. Repeated digests and multiple valid records for the same kind, host,
host version and scenario are ambiguous. Consumer matching also uses name,
version and contract. A failed package provenance check exits 1 and leaves all
observation rows unknown. Exit 0 indicates package provenance verified and the
report emitted, even if observations contain failures or unknowns. This
inspection checks the supplied bytes and their bindings. Signer identity,
truth of the reported observation, release certification and publication
authority remain outside its scope.

## What staged qualification proves

Qualification verifies that the archive, read-only tree, descriptor and receipt
agree before executing packaged code, then repeats that verification afterward.
It runs the staged support generator in check mode, the existing manifest and
skill validators, the integration checks and the actual packaged doctor. Those
existing owners validate host selection, catalog hashes and bundled resources,
including referenced skill depth files and shared guidance. The fresh environment
does not inherit CI touched-file scoping, so all skills receive blocking
validation. Existing advisory warnings and exclusions for external project files
and runtime output paths keep their source-validator meaning. Cursor remains
hook-free; Codex retains six handlers and its inert agent directory.

Both Claude and Codex store fixtures invoke the actual declared packaged shell
commands from an unrelated directory. They drive start, prompt, synthetic Skill
activity, pre-compact, compact start and end. Qualification checks the recorded
package path/version, selected host, closed session, two sealed segments, activity
records, the store's own schema check and empty error logs. A fail-open shell hook
returning zero without its records fails qualification. The synthetic Skill
envelope does not establish a native Codex Skill callback or task execution.

Each fixture gets a fresh allowlisted environment, private HOME/TMP/state and
rejecting provider-command sentinels. Summary, harvest, briefing, prompt-text
capture and compatibility telemetry are explicitly disabled. Separate stores
exercise the session-store and child-process opt-outs. The startup hook runs
with briefing disabled. A fresh sweep marker prevents detached housekeeping in
the synthetic store; the synchronous lifecycle remains real packaged code.
No global settings, credentials, installed caches or real session history are
read or changed by these fixtures.

`qualification.json` deliberately reports `native_acceptance: "unknown"` and
`full_source_check: "not_run"`. A passing fixture is not evidence of native
installation, discovery, trust, context delivery, upgrade, rollback or removal.

## Source and publication gates

Before releasing, the release controller must run the complete `make check` in
a clean private checkout of the exact candidate, using the pinned development
toolchain, then run `make qualify-package` for that same commit. Keep its
source-check evidence external and bind it to the package receipt. Full source
checking does not run recursively inside package qualification. The contributor
and versioned release-note gates remain part of `make check`.

```sh
make qualify-release RELEASE_REF=<full-commit-sha> RELEASE_OUTPUT=/absolute/new-release-output
```

This controller target performs both gates without tagging. `make tag-release`
uses the same variables and creates the local tag after the gates pass.
`make publish-release` additionally requires `RELEASE_REPO=Claudfather/clauDNA`
and optionally `RELEASE_REMOTE=origin`; it pushes the exact tag and attaches the
package artifacts plus `source-check.json`. Tagging and publishing are separate
owner-authorized actions. Existing tags and attached artifacts must match the
candidate; the controller does not rewrite or clobber them.

### The `release-tag` workflow

`.github/workflows/release-tag.yml` runs on a push to `main` that touches
`.claude-plugin/plugin.json`. Its first step does two things before anything is
built:

- It pins `origin/main` in the runner's checkout to the tip that push replaced
  (`github.event.before`). The changelog gate in `make check` compares the candidate
  with `origin/main`, and the moving tip of a `main` that has since advanced would
  reject a correct release commit: its own `[Unreleased]` section no longer adds
  anything to the newer one. When that tip is not in the fetched history (a force-push
  or a first push) there is nothing to compare: `origin/main` is left as fetched, a
  warning is logged, the version comparison is skipped and a release is attempted, as
  before the pin existed, so a failure is red rather than a quiet skip.
- It compares the manifest `version` before and after the push. An edit that left
  it alone (to `hooks`, `description` or `keywords`) stops there with "nothing to
  release": no source check, qualification, tag or publication.

Otherwise it runs `make publish-release` for the pushed commit. The workflow has
no manual trigger. To publish a commit it did not, run the `make publish-release`
target above from a checkout of that commit whose local `origin/main` is the tip the
commit replaced (`git update-ref refs/remotes/origin/main <sha-the-commit-replaced>`;
the next `git fetch` overwrites it), which is the relation the workflow pins.

A direct push of the `release.sh` commit may carry its local tag. When a release arrives
by a squash or rebase merge, do not push that local tag: the workflow creates the tag at
the merged commit and refuses to retag.

What follows from that, so it is not rediscovered:

- The changelog gate and skill validation in the release run's `make check` now see the
  push's own changes. The release notes must land in the same push as the version bump
  (as `scripts/release.sh` does), and errors in skills that push touches block it.
- Only a change to the manifest `version` starts a release, including a revert or a
  downgrade, which fails at the tag-identity check once qualification runs. A later push
  that leaves the version alone does not retry a failed release: re-run the failed
  workflow run for the release commit (a re-run reuses the same push event, so the same
  pin) or use the manual route above.
- When `github.event.before` is not in the fetched history the version comparison is
  skipped, so a force-pushed edit that leaves the version alone also runs the full path
  and fails (red) at the tag-identity check.

The generated Claude descriptor uses the documented plugin source shape:

```json
{
  "source": "url",
  "url": "https://github.com/Claudfather/clauDNA.git",
  "sha": "<full-40-character-lowercase-commit-sha>"
}
```

Claude's [marketplace reference](https://code.claude.com/docs/en/plugins/marketplace-reference#plugin-sources)
documents `sha` for `url` plugin entries. The commit must remain reachable from
the upstream repository. Keep the release tag pointing to the qualified commit;
an existing or raced tag that peels to another commit is a hard failure, never a
reason to rewrite it. Review and promote the descriptor separately through the
owner-controlled marketplace process. Cursor and Codex receive no invented pin
fields. The live manifest's version is not proof of the installed source bytes.

## Native acceptance and owner queue

After source checks and fixture qualification pass, the owner still controls
merge, tag/release publication, descriptor promotion and any authenticated native
acceptance. Retain archive/checksum/receipt/qualification and source-check
artifacts with the exact release. CI platform results establish their tested
platform only; they do not establish delivery to a user's machine.

For each authorized host acceptance run, retain host/version, exact package
commit and hashes, source registration, discovered skills, agent policy, hook
trust decision, actual hook/context receipt and observed state path. Use private
test identities and state so synthetic events cannot become user-history claims.

- **Upgrade:** install through the supported marketplace, reload the host, verify
  the selected package path and hashes against the target receipt, and observe
  discovery plus the supported lifecycle on that host. Preserve existing state.
- **Rollback:** select the prior supported release through the host's marketplace
  controls, reload, compare against that prior receipt and repeat the same
  acceptance checks. Do not infer rollback from a displayed version alone.
- **Uninstall:** remove through the host's plugin controls, reload and verify
  registration, discovery and hook inactivity. Retained session history is
  separate from plugin removal; deleting it requires separate authority.

Record unsupported or unavailable native steps as unknown and keep them in the
owner queue. Fixture evidence cannot discharge those acceptance steps.

## Referee release requirement

The [verification checklist](REFEREE_VERIFICATION.md) separates inert package
checks from permission to activate a route. Keep `lib/claudna/referee_routes.json`
disabled and empty until both modes have passed the live benchmark. A preparatory
change can still ship without enabling the feature.

On the enabling candidate, freeze the cases, labels, scoring rules, approval
scope and exact modes and routes before collecting results. Keep the answer
key out of every worker. Require the full reviewed live evidence for every
enabled pair, including the examples and safety vetoes in the checklist. Replace
the preparatory `check-referee` self-test with the strict `make referee-eval`
verification in the same activation change. Requalify affected pairs after
input or route changes. Review the combined set again even when reusing a
verified unchanged group. CI and release verification never start live calls.

Before qualification, tagging or publication of an enabled candidate, the
promotion owner must retrieve the independently authorized public-release review
from outside the candidate, verify provenance and confirm that it is current.
Set `RELEASE_REFEREE_REVIEW` only in the trusted release process to the absolute
path of that private record outside both checkouts. Do not commit the record or
expose it to candidate jobs. Compare the reviewed source, complete groups and
digests of the matrix, approval and qualification. An unavailable or mismatched
review blocks promotion. A file that agrees with itself cannot establish who
approved the result. Preserve the ordinary package and release checks as well.

### Withdrawing the last qualified route

If the last valid approval for either mode is withdrawn, stop new referee
dispatches and hold promotion. Have each original owner reconcile issued jobs
before resuming affected work. Preserve all required findings, verdicts, used
rounds and remaining allowance. Apply legacy rules only to unstarted work.

Review a revert of activation as a unit. Restore the empty disabled inventory,
remove active evidence claims and restore the offline self-test. Retain prior
private evidence. Verify that Polish cannot start a new referee assignment,
then repeat the full source and package checks
on the exact revert. An opt-out or missing receipt cannot qualify an enabled
revision for release.
