Invoked by /claudna:session in handoff mode, after step 8 of `handoff.md`, when the person asked for a copy for another person: with `--copy`, or in their own words ("hand it to Kim", "a handoff for my colleague"). When it isn't clear that another person goes on with the work, make no copy.

The person's own handoff is written as always, and nothing here changes it. The copy is a file. This skill writes it and stops there: it never sends, posts, commits or pushes it. With `--auto` no copy is made.

## Steps

### 1. Look

Run in parallel:
- `git status --porcelain=v2 --branch`
- `git stash list`
- `git rev-parse --show-toplevel --git-common-dir`
- `git rev-parse --abbrev-ref origin/HEAD`
- `git rev-parse --symbolic --branches --remotes`
- `git rev-parse --branches --remotes`, the commits of those names, in the same order
- `date -u +%Y-%m-%dT%H:%M:%SZ`

When a read fails and step 2 names no other way, its line is left out of the copy. Only "Not pushed" says what could not be read.

### 2. Write the draft

Make `<scratch>` as [`../_shared/orchestration-guide.md`](../_shared/orchestration-guide.md) §1 says, and write the draft to `<scratch>/copy.md`. Take it from the handoff that you just wrote and from this conversation, in words that somebody who has seen none of it understands:

```markdown
# Handoff for another person

Repository: <name>
Written: <YYYY-MM-DD>
Branch: <branch>, at <full commit>
Main branch: <name without its remote>, at <full commit>

## What this is about
<two to four sentences>

## Done
- <what was done>

## Decisions
- <decision, and why>

## Open questions
- <what nobody has answered yet>

## Next steps
- <what is still to do, the first step first>

## Not pushed
- <commits, changed files, stashes>

## Stayed with me
- <name>: <kind>
```

- **Repository** is the name of the folder that holds the common `.git`, not its path.
- **Branch** reads `none, at <full commit>` when the status says `(detached)`.
- **Main branch** is what `origin/HEAD` names, else `main` or `master` from the list, with the commit of its remote entry.
- **Not pushed** has the commits, every changed or new file by its path, and the number of stashes, if there are any. For the commits, look at the branch's own entries among the remote names, such as `origin/<branch>`:
  - One stands at the branch's commit: no line about commits.
  - They stand at another commit, and `branch.upstream` names one of them: the number from `branch.ab +N`, or no line when it is 0. Otherwise `On the remote, the branch <branch> stands at another commit, as far as this computer knows.`
  - There is none, with or without a `branch.upstream` line: `No remote has a branch <branch>, as far as this computer knows.`
  - `(detached)`: no line when a remote entry stands at this commit, else `This commit may not be pushed: no branch of the remote stands at it, as far as this computer knows.`
- **Stayed with me** has what this session used and what isn't committed in this repository: an ignored file, a file outside it, a note in a vault. Each has its name and kind (`note`, `plan`, `audit` or `vault note`), never its text.
- These two sections are always there, with `Nothing.` when they are empty. Leave out any other empty section. A list of more than 20 lines ends after 20 with `and <N> more`.
- A next step that needs something from "Not pushed" says so.
- Paths are relative to the repository. A file outside it stands by its name alone. No home folder, session ID, computer name or account name, and no key, token or password.
- Pull requests and issues stand by their number alone, whoever opened them: no title, no text, no comment. Quote no commit subject either.

### 3. Check the draft

Run the check on it, with `<claudna-root>` as [`../_shared/claudna-root.md`](../_shared/claudna-root.md) resolves it:

```bash
python3 -B "<claudna-root>/scripts/redact.py" <scratch>/copy.md
```

When it fails or isn't found, show nothing, write nothing and say `The copy could not be checked for secrets, so none was written.` Otherwise read the file once more against the rules of step 2. After any change to the draft, run the check again.

### 4. Choose the place

The place is the one the person named, else `handoff-<repository>-<YYYY-MM-DD>.md` in the home folder. In a folder that they named, the file gets this name too. In the name, `-` stands for every character that isn't a letter, a digit, `.`, `_` or `-`. A path with a single quote in it can't be used: ask for another. Write it as a full path: in quotes, `~` stays a `~`.

- Look with one `ls -ld` at its folder and at every folder above it. One of them is a link (`-> <target>`): put its target in its place and look again, until none is one. The place is the path without links.
- Look with `ls -ld '<place>'`. Something stands there: take the next free name, such as `…-2.md`. A file is never replaced.
- Does the place lie in a repository? Look with one `ls -d` for `.git` in its folder and in every folder above it. Go by the paths that it prints: it ends with an error as soon as one of them is missing. The look failed only when it says something other than `No such file or directory`.
- It lies in this session's repository: `git check-ignore -- '<place>'` ends with 0 when Git ignores it. When Git doesn't, `gh repo view --json visibility --jq .visibility` tells whether the repository is public. The host may ask before it runs.

### 5. Show it and ask

Show the whole text of the draft, with nothing left out. When the check printed `masked`, say first that a secret may have stood in it, and where. Then ask, on one line:

`Write this copy to <place>? It lies outside every repository. I send it to nobody. [y/N]`

When the place isn't outside, one of these stands there instead of the second sentence:

- `It lies in the repository <name>, so a commit can take it in.`
- Public: `It lies in the repository <name>, which is public, so a commit can publish it.`
- Another repository than this session's, or no answer about this one: `It lies in the repository <name>, so a commit can take it in. Whether it is public could not be read.`
- Ignored: `It lies in the repository <name>, where Git ignores it.`
- The look for `.git` failed: `Whether it lies in a repository could not be read.`

Only a clear yes writes. They name another place: look at it as step 4 says and ask again. They want another text: change the draft, go back to step 3 and show the whole text again. After any other answer say `No copy was written.` and go to the end of step 6.

### 6. Write it and compare

In two calls, one after the other:

```bash
cp -n '<scratch>/copy.md' '<place>'
diff -q '<scratch>/copy.md' '<place>'
```

The first can end well without writing anything. Only when `diff` ended with 0, say `Written to <place>.` Otherwise say `The copy was not written: <why>.` and leave what stands there as it is.

After "Written", say too:
- `You give it to Kim yourself. Kim starts with /claudna:session resume --from <file>, in their own checkout of <repository>.` Leave `<file>` as it stands here: it is where Kim saves the copy. Use the name that the person used. They named nobody: `You give it to the other person yourself. The other person starts with …`
- "Not pushed" names something: `Only on this computer, so Kim can't see it: <what it names>.` For a line with `as far as this computer knows` say `Kim may not have this commit: <full commit>.` instead.
- The place is one that the other person can open too: look with `ls -l '<place>'`. Nobody but its owner can read it: `Only your account can read the file.`

At the end, written or not, clean up `<scratch>` as §1.1 of the guide says.
