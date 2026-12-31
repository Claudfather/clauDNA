# What to install

An offer of a short part for the project's CONTRIBUTING file: the lines a new colleague types to get clauDNA, and the project's vault if it has one. This step installs nothing and changes no setting on any computer. It writes one part of one file, only after a yes. The person commits it: never stage or commit the file.

With `--auto`, write nothing and ask nothing. Say one line: "Not written: a "What to install" part for CONTRIBUTING. Run /claudna:init-project without --auto to see it."

## Which file

`CONTRIBUTING.md` or `contributing.md` at the root, in `.github/` or in `docs/`. With more than one, name them and ask which. A CONTRIBUTING file that isn't Markdown stays as it is: show the part and say where it could go. With none, the offer is a new `CONTRIBUTING.md` at the root that holds only this part, and it needs its own yes.

Look with `ls -ld` at the file, or the new file's path, and at its folder. Where one of them is a link, leave the file as it is, say where the link points and show the part.

## Ask about a vault

Ask: "Does this project share a Claudron vault?" If not, leave the vault section out.

If it does, the vault's address is asked, never guessed and never read from a setting, a file or the environment. First see which repository this is and who can read it:

```bash
gh repo view --json nameWithOwner,visibility --jq '.nameWithOwner + " " + .visibility'
```

- `PUBLIC`: don't ask for an address.
- Nothing, or the read failed: ask whether the repository is public. Anything but a clear no counts as public.
- Otherwise ask: "<repository> is <private or internal>. What address does a colleague clone the vault from? It goes into CONTRIBUTING, so everyone who can read this repository can read it, and it stays in the history. Leave it empty and the part says to ask the project's owner."

Write an address only if a colleague can clone from it and it can stand in a shared file: not a folder on this computer, not one that holds a password or a token, and not one with a space or a quote. Otherwise say why and ask again, or take it as empty.

## The part

````markdown
<!-- claudna-what-to-install -->
## What to install

This project uses [clauDNA](https://github.com/Claudfather/clauDNA) skills.

In Claude Code, type:

```
/plugin marketplace add Claudfather/clauDNA
/plugin install claudna@Claudfather
```

To check it, run `claude plugin list` in a terminal. It should list `claudna@Claudfather` with `Status: ✔ enabled`.

In Codex, use its plugin marketplace interface to add `Claudfather/clauDNA` and install `claudna@Claudfather`.
<!-- /claudna-what-to-install -->
````

For a project with a vault, one of the next two goes in before the closing mark. `<project>` is the project's name with only letters, digits, `.`, `_` and `-`. With an address:

````markdown
### The project's vault

This project keeps shared notes in a [Claudron](https://github.com/Claudfather/Claudron) vault. Install Claudron with the `pipx` line in [clauDNA's Quick Start](https://github.com/Claudfather/clauDNA#quick-start). Then get this project's vault instead of making a new one:

```bash
git clone -- '<address>' ~/<project>-vault
export CLAUDRON_VAULT_PATH=~/<project>-vault
```

If you already use a vault, leave your profile as it is and type the `export` line in the terminal before you start Claude Code for this project. Otherwise put the `export` line in your shell profile too, and start Claude Code from a new terminal. `/claudna:using-claudna health` then shows the vault as connected.
````

Without one:

````markdown
### The project's vault

This project keeps shared notes in a [Claudron](https://github.com/Claudfather/Claudron) vault. For its address, ask the project's owner.
````

## Offer and write

Show the file's path and the whole part as it would be written, then ask: "Add this to <path>?", for a new file "Create CONTRIBUTING.md with this?", and where both marks are there once and in order "Replace the part in <path>?". With that question, name each line between the marks that the new part doesn't have. If the file has no marks and already has a section about installing, say so in the question. Only after a yes:

- **A new file:** the part and nothing else.
- **Both marks, each once and in order:** replace from the first mark through the second with the new part.
- **No mark:** add the part at the end, after one empty line.
- **Any other state of the marks: change nothing.** Say what is there and show the part.

Change an existing file with Edit, never rewrite it with Write: every other line stays as it was. Then say that the change isn't committed.
