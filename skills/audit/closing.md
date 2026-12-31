# How an audit closes

Read this after the lens's last step, when what the lens asks at its end is asked and answered. Its findings, plans and result stay as they are. "The first answer" is what `audit_list.py find` said before the lens began. Its `commands` run as they stand, with only `<scratch>` to fill in. Don't look first whether a script is there: such a look can be refused where the command itself isn't.

## Three things for this week

Pick at most three of the findings, fewer when fewer are worth it, none to fill the list. Never a left one, and never one that the audit itself calls a hypothesis or unverified.

```
Three things for this week
1. <finding>, `<file>` — <what it costs to leave it>; <how much work it is, in words: one line, one file, several files>. <Plan NN, where there is one>
```

Both halves of the reason come from the finding itself. No minutes, hours or days, and no other figure that nobody measured. With no finding, say that nothing is due this week.

## The list for the next audit

Right after the three things, in the same answer, prepare the list and ask about it. A no to the lens's plans is no answer to it: ask then too. The audit ends without it, and nothing is kept, only where there is neither a finding nor an entry in the kept list, where the first answer couldn't be had, with `--output session`, or where no `<scratch>` can be had.

1. Leave plan mode first where it is still on. Run the `folder` command; the path it prints is `<scratch>`. Where this audit has a `<scratch>` already, use that one. Without a `folder` command, `../_shared/orchestration-guide.md` §1 says how to get one.
2. Write all findings of this audit to `<scratch>/findings.json` with the Write tool:

   ```json
   {"findings": [{"file": "src/pay.py", "lines": "40-48", "name": "refund()", "kind": "duplicated code", "finding": "One line in plain words", "security": false, "was": 1}], "kept": [3], "gone": [2]}
   ```

   Only `was` and `lines` can be missing. `lines` is one stretch, `17` or `40-48`, the one the finding is about; without a file, `file` names the page or place it was seen at. `name` is one name as it stands in the file, such as the function, class, setting or heading, or the file's own name where the finding is about all of it. Where it is about several, take the first one's name. `security` is true for everything that somebody could misuse, whatever the lens. `was` is the `n` of the entry the finding stands for. `kept` holds the entries carried on as they are, the left ones and those not looked at, and `gone` the others.
3. Run the `page` command. On an `error`, correct what it names and run it again. Only where the person names a place, add `--place vault` or `--place documentation`.
4. **End your answer with `show`,** every line as it stands, from the first to the last: the list with its numbers, who can read it, and the one question. An answer to it means those numbers. Without a `keep` in the answer there is nothing to ask: `show` says why.

What the person says decides:

- **Yes:** run `keep`, the command that the `page` command answered. With findings to leave: first put `"left": "<the reason in their words>"` on those in the findings file, run the `page` command again and then the `keep` of that answer. A finding named without a reason: ask for the reason, once; without one it stays open. A left one that they take up again goes into `gone`, and its finding stands without `was`.
- **Anything that isn't a clear yes:** nothing is written and nothing is noted as left.

A file in `documentation/` is written, not committed. Where `claudron capture` answers with the `action` `suggest_update` or `suggest_supersede`, nothing was written: run it once more with `--force`. Say in one line where the list is now.

At the very end remove the folder, if you made it for this list: `rm -rf -- "<scratch>"`.

## With `--auto`, or called by another skill

The three things stand in the report. Nothing is asked, nothing is noted as left and the list isn't written. A single fenced result, where the lens ends with one, stays the last thing and keeps its fields.
