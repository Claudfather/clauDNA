Invoked by /claudna:audit in deps mode — which of a project's packages are old, and what of that matters.

The script `deps.py` does the look. It reads the project's lock files and asks public registries about the packages they name. It starts no program but git, installs nothing and changes nothing. Its answers say what comes next; this page says what you do with them.

## Lens arguments (beyond contract §2)

- `[focus]` — none: the list covers the whole project.
- **auto: yes** — the question of step 2 isn't asked then.

## Procedure

### Step 1: Read the project

Run the `deps` command of the first answer, the one that `audit_list.py find` gave. Without such an answer: `python3 -B "<claudna-root>/scripts/deps.py" read`, with `<claudna-root>` per `../../_shared/claudna-root.md`. Then do what its `next` says. The commands it gives run as they stand.

### Step 2: Ask, where the answer has a `question`

Ask it once, word for word, with every name in it, and wait for the answer. What the person says decides which command runs:

| The person says | Command |
|---|---|
| a clear yes | `with_unknown` |
| the numbers that stay private | `with_private`, with those numbers in place of NUMBERS, such as `2,5` or `4-9` |
| a clear no | `with_none` |
| anything else, such as an answer that could mean either | `look` |

With `--auto`, or where nobody can answer, run `look`.

### Step 3: Look

Where the first answer has `entries` that were left, add them to the command: `--left` with the `n` that each of these packages has in step 1's answer, and the word `small` for the entry about the small raises, such as `--left 7,small`. An entry whose package isn't in step 1's answer any more is gone.

Where the command is refused or can't run, say that no package was looked at, and give the person the command. That ends the look.

### Step 4: Show

Show the lines of `show` as they stand, from the first to the last. They are the report. Every version, date and reason in your report comes from `show`. The commands in `show` are for the person. Run none of them. `show` ends with where known faults are looked for. Add nothing to that.

After them comes the part "Since the audit of DATE", where there is a kept list: `last-list.md` has its form, and `left` in the script's answer has each left one's line as it is today.

Then go on with `closing.md`. Its findings are ready: write `findings` from the script's answer to `<scratch>/findings.json`, and add only what `closing.md` asks for about the last list. The list keeps the numbered lines.

## Output targets

- `artifacts` (default): the lines of step 4 as `<artifacts>/00_DEPS_AUDIT.md`, through `/claudna:publish <artifacts>/00_DEPS_AUDIT.md --to artifacts`. `session`: in the chat only.
- `github`: one issue for each numbered finding, through `/claudna:publish`. An issue holds its own finding and nothing from "Not looked at": names that the person kept private can stand there.
- With `--auto`: the same look without the question, then the structured result per `../../_shared/orchestration-guide.md` §10.C (skill: `audit`, `"lens": "deps"` inside `artifacts`), with `one_line` as its summary.
