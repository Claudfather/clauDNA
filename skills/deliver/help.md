# /claudna:deliver

Delivers or resumes a whole goal, spec or epic, slice by slice.

## Usage

```
/claudna:deliver <goal | plan | --resume selected-run> [options]
```

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--resume` | not set | the selected run | Picks up that run and its saved review settings. |
| `--review-target` | 1 | positive whole number | First review round that defers Low and Medium findings. |
| `--continue-above-target` | high | `high`, `critical` | Lowest severity still fixed from that round on. With `critical`, a High finding left over is held for the owner. |
| `--rounds` | not set | positive whole number | Hard limit on review rounds. |
| `--no-referee` | off | flag | Opts out of the referee. No referee route is active yet. |
| `--auto` | off | flag | Skips prompts and reports what it could not decide. |
| `--merge` | off | flag | Allows ordinary merges within scope. Not with `--admin`. |
| `--admin` | off | flag | Admin merges; needs explicit, scoped authority. Not with `--merge`. |

Without authority to merge, pull requests stay open. Merging does not mean deploying.

## Examples

```
/claudna:deliver add rate limiting to the public API
/claudna:deliver documentation/planning/rate-limits.md --merge
/claudna:deliver --resume <selected-run> --review-target 2
```
