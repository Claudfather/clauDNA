# /claudna:polish

Reviews open pull requests and fixes them until they are independently approved.

## Usage

```
/claudna:polish <PR... | build handoff> [options]
```

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--review-target` | 1 | positive whole number | First review round that defers Low and Medium findings. |
| `--continue-above-target` | high | `high`, `critical` | Lowest severity still fixed from that round on. With `critical`, a High finding left over is held for the owner. |
| `--rounds` | not set | positive whole number | Hard limit on review rounds. |
| `--no-referee` | off | flag | Opts out of the referee. No referee route is active yet. |
| `--auto` | off | flag | Skips prompts. |

A resumed review keeps its saved settings. Polish never merges; `/claudna:ship` does.

## Examples

```
/claudna:polish 123
/claudna:polish 123 124 --review-target 2
/claudna:polish 123 --rounds 3 --auto
```
