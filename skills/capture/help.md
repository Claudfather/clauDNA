# /claudna:capture

Saves knowledge to the vault: your note, outside content or what this session learned.

## Usage

```
/claudna:capture [<text> | <url | file> ...] [options]
```

## Modes

| You give | What it saves |
|---|---|
| nothing | What this session learned. |
| an `http://` or `https://` URL | A summary of the page. |
| a `/` or `./` path to a file | A summary of the file. |
| any other text | The text as a note. |
| several URLs or paths, or notes you list as several | One note for each, shown in one list first. |

A note from this session's own work gets one line, `Comes from: …`. It names the plan, pull request and task the session knows, as far as every reader of the vault may see them. A search can find the note by the pull request or the plan, written as in the line (`acme/webhooks#123`, `plan "Webhook retries"`). If you publish the note later, the line goes with it.

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--type` | inferred | `knowledge`, `decision`, `runbook`, `plan`, `audit`, `review` | Sets the note type. |
| `--title` | from the content | short text | Sets the title. Not used with several inputs. |
| `--project` | inferred scope | project name | Files the note under a project. Not with `--fleet`. |
| `--fleet` | inferred scope | registered fleet name | Files it under a fleet. Not with `--project`. |
| `--tags` | inferred | comma-separated | Adds discovery tags. |
| `--full` | off | flag | URL or file: keeps the text verbatim, not a summary. |
| `--review` | off | flag | Walks you through drafts and facts waiting for your decision. Ignores the rest of the line. |
| `--auto` | off | flag | No prompts; may add to an existing note without asking. Not with `--review`. |

## Examples

```
/claudna:capture
/claudna:capture ./docs/retro.md https://example.com/article --tags ci,caching
/claudna:capture Start the service before the tests --type knowledge --project myapp
```
