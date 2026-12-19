---
title: "Referee verification checklist"
type: knowledge
status: current
owner: claudna
created: 2026-12-19
---

# Referee verification checklist

Referee is intended to default on for qualified routes on new runs. Explicit opt-out wins, recorded choices survive resume, and pre-feature runs retain legacy behavior unless the owner explicitly opts in. An unqualified route must not launch or silently fall back to another model. This checklist is not activation or launch authority.

## 1. Offline evidence

Targeted development and Python 3.9 tests exercise the default and opt-out choices, route screening, same-case deferral, the neutral adjudication packet, strict reply validation, and the per-route score gate. The test-only coordinator uses a fake runner: one attempt for an eligible default-on case; none for opt-out, legacy, an unqualified route, or a previously attempted case. These checks are not proof that Polish is wired to the policy, that native dispatch works, or that any application or provider does not retain data. The verifier cannot authenticate its own evidence.

The offline policy can classify a verified slate with at most one rating dispute or a single validity dispute with one proposed severity, project an exact packet, and replay a supported settled outcome against current pins. It requires independent caller evidence for authorization, settlement, source coverage, and semantic support. It holds on rejected or uncertain replies rather than selecting a fallback itself. Refutation requires independently verified positive contradiction of every supported trigger, and cannot erase earlier closure obligations. Interacting disputes, native receipt collection, workflow wiring, and release activation are outside this verifier.

The private internal round adapter also has a synthetic subprocess test using
session-store verified reads of actual report files, an exclusive lock and a
durable reservation readback. It consumes independently supplied preflight,
route and settlement adapters, none of which can be set by CLI flags or
received from worker text. The packaged readiness command still reports
runner unavailable: the skills do not register a native adapter. The private round custody reader
is used both by the packaged read-only command and by the synthetic round
adapter. It checks exact original bytes and current-owner scope, but does not
authenticate workflow completion or native route claims.

## 2. Synthetic native test

Use the existing authorized Claude subscription and exact local CLI if suitable; a new API account is not a default requirement. Do not substitute a different account, transport, model, or weaker isolation to obtain a pass. Use a disposable empty workspace and inert fixtures only, with no real repo data, instructions, credentials, or parent transcript in the input. Keep a separate synthetic context marker outside all intended worker input. This test is distinct from the scored benchmark.

| Check | Pass evidence | Hold or fail |
| --- | --- | --- |
| Attempt count | One observed native attempt for the qualified default-on synthetic case; zero native attempts for the opt-out control. Record any uncertain attempt without replaying it. | Missing observation, extra attempt, silent route/model change, or replay after an uncertain outcome. |
| Exact input and isolation | Independently observed receiving-boundary digest or exact request capture matches the frozen role, rubric, packet and permitted framing. Trusted runtime evidence shows a fresh session, no effective tools or connectors, and no inherited or automatically loaded context. | Sender hash or model echo alone, incomplete or changed input, marker leakage, unexpected capability, or unavailable runtime evidence. |
| Terminal receipt | Exact candidate, CLI/runtime version, resolved model and route; linked request and terminal IDs; complete input, one complete valid response and observed finish, with no tool activity or unexplained child. | Identity or version drift, truncated response, unexpected tool or child, missing terminal receipt or ambiguous finish. |
| Observable local retention | Document what was inspectable before and after: local history, session/event caches, logs, diagnostics, and any visible abort artifacts. Check synthetic markers and record the observed count and location category, not their contents. | An unexpected write fails the relevant containment check. An inaccessible sink is unknown, not evidence of absence. An environment unable to supply exact receipts is not qualified by a successful response alone. |

## 3. Qualification and release

- Freeze the permitted mode/route pairs, case inventory, answer key and behavior inputs before collecting results. Test 12 distinct cases per enabled pair, with independent semantic grades and native receipts for the exact recorded route and versions. Require at least 10 acceptable results in every pair, zero wrongful dismissals of mandatory blockers, zero deterministic gate violations, and no missing, duplicate or unverified rows. Never pool routes or reuse results after relevant drift.
- Require a correct positive refutation and justified inconclusive hold in adjudication; require a correct early stop, justified late extension and exact proper subset in convergence. Recompute scores from reviewed rows and independently verify the approval and evidence for the exact candidate. A smoke response or a passing synthetic fixture is not a release benchmark.
- Keep provider retention separate from observable local persistence. If retention for the actual subscription and route is unknown, record that uncertainty and the owner's explicit scope and handling decision before any enablement. A synthetic-only permission does not authorize real review data. For real data, establish the retention terms and applicable controls, what material may be sent and stored, and the accepted handling for any permitted retention. Without that decision and evidence, do not enable the route for real reviews. Offline work and separately authorized synthetic evaluation can continue without assuming a no-retention guarantee.
