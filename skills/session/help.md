# /claudna:session

Saves, resumes and looks back at your sessions.

## Usage

```
/claudna:session [<verb> [<session-id>]] [options]
```

## Verbs

| Verb | What it does |
|---|---|
| `resume` | Reads the handoff, checks live state and briefs you. |
| `handoff` | Writes the end-of-session handoff. |
| `checkpoint` | Saves new items mid-session, without the full ceremony. |
| `name` | Gives you a `/rename` command for this session. |
| `open` | What is still open in your repositories, from the newest handoff of each. |
| `unpublished` | This project's plans, audits, investigation notes and decisions with no record that they left this computer. You pick, and each goes into `documentation/` or the vault after its own yes. |
| `list` | Lists recorded sessions, newest first. |
| `show <session-id>` | One session: status, lineage and summaries. |
| `timeline <session-id>` | Every recorded event of one session, in time order. |
| `failures [<session-id>]` | Failing tool calls, newest first. |

With no verb: a fresh session with one handoff resumes it, a wrap-up phrase such as
"done for the day" runs `handoff`, and anything else prints the verbs.

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--auto` | off | flag | No questions. The verb is required; `name` refuses it. `unpublished`: the list only. |
| `--copy` | off | flag | `handoff`: also writes a copy for another person, after you have read it and said yes. It is sent to nobody. |
| `--from` | not set | file | `resume`: starts from a handoff that another person wrote for you. |
| `--since` | not set | `30m`, `12h`, `7d`, `2w`, ISO date | `list`: sessions opened or written to since then. `failures`: only failures from then on. `open`: only handoffs saved since then. |
| `--repo` | not set | repo name | `list`, `open`: one repository. |
| `--bot` | not set | bot name | `list`: one bot. |
| `--limit` | 50, 10 for `open` | number | `list`: at most this many sessions. `open`: at most this many repositories. |
| `--group` | off | flag | `failures`: folds repeats together, the most frequent first. With a session ID, only that session's. |
| `--json` | off | flag | `open`, `unpublished`, `list`, `show`, `timeline`, `failures`: data instead of text. |
| `--wait-closed` | not set | seconds | `show`: waits for the session's recorded close. |

`list`, `open`, `unpublished`, and `failures` without a session ID, leave private sessions out.

`open` shows at most 3 next steps and 2 questions per repository and counts the rest in its
last line. You see the handoffs of people; those of bots are counted.

`unpublished` shows at most 20 documents and counts the rest. A copy made by hand is not known to it.

## Examples

```
/claudna:session resume
/claudna:session handoff --auto
/claudna:session list --since 7d --limit 10
```
