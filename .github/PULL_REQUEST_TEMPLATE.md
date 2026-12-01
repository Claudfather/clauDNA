## What changed

<!-- Describe the change in 1-3 sentences. What does this PR do? -->

## Why

<!-- What problem does this solve? Link to an issue if applicable: Closes #123 -->

## Testing done

<!-- How did you verify this works? -->

- [ ] Smoked the change on the affected host where applicable
- [ ] `make check` passes (the primary CI check-set)

## Checklist

- [ ] CHANGELOG.md updated under `[Unreleased]`
- [ ] Version bump in **all three** `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json` and `.codex-plugin/plugin.json` (if this changes user-facing behavior — all three must match)
- [ ] No hardcoded paths, tokens, or credentials
