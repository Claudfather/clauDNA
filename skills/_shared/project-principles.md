# Project principles

Use project-owned facts and preferences to guide engineering decisions, not to
add a mandatory set of files or a new process gate.

- Product: find the stated outcomes, target users, non-goals and product tradeoffs
  in the existing `PROJECT_MISSION.md`, `PRODUCT.md` or equivalent.
- Design: consult `DESIGN.md`, the existing design system and relevant user
  flows before changing visible behavior.
- Security: consult `SECURITY.md`, the project's threat model or equivalent
  for the assets, trust boundaries, authorization, privacy, recovery and
  realistic failure assumptions relevant to the change.
- Discover the canonical paths from the repo's instruction files and docs
  (root, `docs/`, `documentation/`, or existing domain-specific guidance).
  Read only relevant sections. Reuse existing authoritative docs; do not create duplicate
  files just to satisfy a convention. When initializing, add concise
  references in the existing project instructions, or propose missing
  principles based on verified facts and owner choices. Do not invent policies.
- A documented threat model does not relax host safety policies, permissions,
  applicable security requirements, or required review. Escalate genuine
  conflicting or missing consequential decisions; resolve routine choices
  within the stated constraints.
- For an assigned goal, turn relevant principles into concrete acceptance
  criteria in the existing plan or task. Keep unrelated principles out of
  the working context; update source guidance only when authorized.
