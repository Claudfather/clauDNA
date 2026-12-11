#!/usr/bin/env python3
"""Report, and with --apply remove, merged and idle git worktrees (/claudna:worktree prune).

    python3 worktree_prune.py [--apply] [--strip-node-modules] [REPO ...]

REPO defaults to the repository holding the cwd. The report lists every worktree
with its verdict and reason. Exit 0, or 1 when a path is not a git repository or
an --apply step was refused. Nothing is changed without --apply.

A worktree is removed only when its HEAD is in origin's default branch (an
ancestor, or the head of a merged PR whose merge commit is in it), it is clean,
idle for IDLE_DAYS, has no open PR, is not locked, not the current session's
folder, not excluded, and holds no ignored files outside REGENERABLE. Removal is
`git worktree remove` without force; branches are kept.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

IDLE_DAYS = 2
EXCLUDED_PARTS = ("codex-review-worktrees", "/codex/")
# Ignored output that a worktree may lose with its folder. Cache names match at
# any depth; generic names (`build`, `dist`, ...) only as top-level entries, so a
# `results/build` keeps the worktree; paths match the whole path git reports.
REGENERABLE_ANYWHERE = (
    "node_modules", ".next", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "*.egg-info", ".turbo", ".DS_Store", "*.tsbuildinfo",
)
REGENERABLE_TOP = (".venv", "venv", "dist", "build", "coverage", "next-env.d.ts")
REGENERABLE_PATHS = ("plane/.vercel", "public/tsconnect", "claudlobby/_resources", "claudlobby/_artifact.json")
STRIP_REASONS = ("PR state unknown", "open PR", "not in ", "holds ignored files")


# Inherited repository overrides would point every call at another repository.
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def _git_env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP}
    env.update(extra)
    return env


def git(repo, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env or _git_env())


def worktrees(main: Path) -> list[dict]:
    out = git(main, "worktree", "list", "--porcelain").stdout
    records = []
    for stanza in out.strip().split("\n\n"):
        rec = {"path": None, "head": None, "branch": None, "locked": False, "prunable": False, "bare": False}
        for line in stanza.splitlines():
            key, _, value = line.partition(" ")
            if key == "worktree":
                rec["path"] = Path(value)
            elif key == "HEAD":
                rec["head"] = value
            elif key == "branch":
                rec["branch"] = value[len("refs/heads/"):] if value.startswith("refs/heads/") else value
            elif key in ("locked", "prunable", "bare"):
                rec[key] = True
        if rec["path"] is not None:
            records.append(rec)
    return records


def main_ref(main: Path) -> str:
    fetch = git(main, "fetch", "-q", "origin", env=_git_env(GIT_TERMINAL_PROMPT="0"))
    ref = git(main, "symbolic-ref", "-q", "refs/remotes/origin/HEAD").stdout.strip() or "refs/remotes/origin/main"
    if fetch.returncode != 0:
        print(f"note: fetch failed, using the local {_short(ref)}")
    return ref  # fully qualified, so a local branch or tag named origin/main cannot shadow it


def _short(ref: str) -> str:
    return ref[len("refs/remotes/"):] if ref.startswith("refs/remotes/") else ref


def _under(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _on_volume(path: Path) -> bool:
    return str(path).lower().startswith("/volumes/")


def excluded(rec: dict, main: Path, home: Path) -> str | None:
    path = rec["path"]
    text = str(path)
    if rec["bare"]:
        return "bare repository"
    if path == main:
        return "the main checkout"
    if (rec["branch"] or "").startswith("codex/"):
        return "codex/ branch (Codex owns it)"
    if any(part in text for part in EXCLUDED_PARTS) or _under(path, home / ".codex"):
        return "Codex path (Codex owns it)"
    if _under(path, main / "local"):
        return "fleet root under local/"
    if _on_volume(path):
        return "under /Volumes"
    return None


def idle_days(path: Path, now: float) -> float:
    times = [0.0]
    index = git(path, "rev-parse", "--git-path", "index").stdout.strip()
    if index:
        try:
            times.append((path / index).stat().st_mtime)
        except OSError:
            pass
    commit = git(path, "log", "-1", "--no-show-signature", "--format=%ct", "HEAD").stdout.strip()
    if not commit.isdigit():
        return 0.0  # an unreadable HEAD time counts as active
    times.append(float(commit))
    return (now - max(times)) / 86400


def is_clean(path: Path) -> bool:
    run = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(path), "status", "--porcelain",
         "--untracked-files=normal", "--ignore-submodules=none"],
        capture_output=True, text=True, env=_git_env(),
    )
    return run.returncode == 0 and not run.stdout.strip()


def held_ignored(path: Path) -> list[str]:
    """Ignored entries that are not on the regenerable list."""
    run = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(path), "status", "--porcelain", "-z",
         "--untracked-files=normal", "--ignored=traditional", "--ignore-submodules=none"],
        capture_output=True, text=True, env=_git_env(),
    )
    if run.returncode != 0:
        return ["(git status failed)"]
    held = []
    for entry in run.stdout.split("\0"):
        if not entry.startswith("!! "):
            continue
        rel = entry[3:].rstrip("/")
        name = rel.rsplit("/", 1)[-1]
        if (rel in REGENERABLE_PATHS or any(fnmatch.fnmatchcase(name, p) for p in REGENERABLE_ANYWHERE)
                or ("/" not in rel and rel in REGENERABLE_TOP)):
            continue
        held.append(rel)
    return held


def pr_state(main: Path, branch: str | None):
    if not branch:
        return "none"
    if shutil.which("gh") is None:
        return "unknown"
    run = subprocess.run(
        ["gh", "pr", "list", "--head", branch, "--state", "all", "--limit", "100",
         "--json", "state,headRefOid,mergeCommit"],
        cwd=str(main), capture_output=True, text=True, env=_git_env(),
    )
    if run.returncode != 0:
        return "unknown"
    try:
        prs = json.loads(run.stdout)
        if any(pr["state"] == "OPEN" for pr in prs):
            return "open"
        merged = [(pr["headRefOid"], (pr.get("mergeCommit") or {}).get("oid"))
                  for pr in prs if pr["state"] == "MERGED"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return "unknown"
    return ("merged", merged) if merged else "none"


def in_main(main: Path, head: str, ref: str, merged: list) -> str | None:
    if git(main, "merge-base", "--is-ancestor", head, ref).returncode == 0:
        return "ancestor"
    for head_oid, merge_oid in merged:
        if head_oid == head and merge_oid and git(main, "merge-base", "--is-ancestor", merge_oid, ref).returncode == 0:
            return "pr-merged"
    return None


def classify(main: Path, rec: dict, *, now: float, cwd: Path, home: Path, ref: str) -> tuple[str, str]:
    path = rec["path"]
    why = excluded(rec, main, home)
    if why:
        return "keep", f"excluded: {why}"
    if rec["prunable"] or not path.is_dir():
        return "missing", "directory gone (git worktree prune clears it)"
    if rec["locked"]:
        return "keep", "locked"
    if _under(cwd, path):
        return "keep", "the current session's folder"
    if not is_clean(path):
        return "keep", "uncommitted or untracked changes"
    idle = idle_days(path, now)
    if idle < IDLE_DAYS:
        return "keep", f"active within {IDLE_DAYS} days"
    state = pr_state(main, rec["branch"])
    if state == "unknown":
        return "keep", "PR state unknown (gh missing or not signed in)"
    if state == "open":
        return "keep", "open PR"
    how = in_main(main, rec["head"], ref, state[1] if isinstance(state, tuple) else [])
    if how is None:
        return "keep", f"not in {_short(ref)}"
    held = held_ignored(path)
    if held:
        return "keep", "holds ignored files: " + ", ".join(held[:5]) + (", ..." if len(held) > 5 else "")
    return "remove", f"in {_short(ref)} ({how}), clean, idle {int(idle)}d"


def strip_eligible(verdict: str, reason: str) -> bool:
    return verdict == "keep" and reason.startswith(STRIP_REASONS)


def node_modules_dirs(path: Path) -> list[Path]:
    found = []
    for root, dirs, files in os.walk(path):
        if Path(root) != path and (".git" in dirs or ".git" in files):
            dirs[:] = []  # another worktree or repository: its own record decides
            continue
        if "node_modules" in dirs:
            nm = Path(root) / "node_modules"
            rel = str(nm.relative_to(path))
            if (not nm.is_symlink() and git(path, "check-ignore", "-q", rel).returncode == 0
                    and not git(path, "ls-files", "--", rel).stdout.strip()):
                found.append(nm)
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
    return found


def size_kb(path: Path) -> int:
    run = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True)
    try:
        return int(run.stdout.split()[0])
    except (IndexError, ValueError):
        return 0


def _gb(kb: int) -> str:
    return f"{kb / 1024 / 1024:.1f} GB"


def _main_checkout(repo: str) -> Path | None:
    run = git(Path(repo).expanduser(), "rev-parse", "--path-format=absolute", "--git-common-dir")
    if run.returncode != 0:
        return None
    common = Path(run.stdout.strip())
    if common.name == ".git":
        return common.parent.resolve()
    records = worktrees(Path(repo).expanduser())
    return records[0]["path"].resolve() if records else None


def run_repo(main: Path, args, now: float, cwd: Path, home: Path) -> tuple[int, dict]:
    ref = main_ref(main)
    records = worktrees(main)
    counts: dict = {}
    reclaim = 0
    removes, strips = [], []
    for rec in records:
        rec["path"] = rec["path"].resolve() if rec["path"].exists() else rec["path"]
        verdict, reason = classify(main, rec, now=now, cwd=cwd, home=home, ref=ref)
        size = "-"
        if verdict == "remove":
            kb = size_kb(rec["path"])
            removes.append((rec, kb))
            reclaim += kb
            size = _gb(kb)
        elif args.strip_node_modules and strip_eligible(verdict, reason):
            dirs = [(nm, size_kb(nm)) for nm in node_modules_dirs(rec["path"])]
            if dirs:
                strips.extend(dirs)
                kb = sum(k for _, k in dirs)
                reclaim += kb
                size = _gb(kb) + " node_modules"
        counts[verdict] = counts.get(verdict, 0) + 1
        print("\t".join([verdict, size, str(rec["path"]), rec["branch"] or "(detached)", reason]))
    print(f"{main}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f"; reclaimable: {_gb(reclaim)}")
    if not args.apply:
        return 0, {"reclaim": reclaim, "freed": 0}
    status, freed = 0, 0
    for rec, kb in removes:
        run = git(main, "worktree", "remove", str(rec["path"]))
        if run.returncode == 0:
            print(f"removed\t{rec['path']}")
            freed += kb
        else:
            print(f"refused\t{rec['path']}\t{run.stderr.strip()}")
            status = 1
    volume = next((r["path"] for r in records
                   if _on_volume(r["path"]) and (r["prunable"] or not r["path"].is_dir())), None)
    if volume:
        print(f"prune skipped: {volume} is on an unmounted volume")
    else:
        git(main, "worktree", "prune")
    for nm, kb in strips:
        try:
            shutil.rmtree(nm)
            print(f"stripped\t{nm}")
            freed += kb
        except OSError as exc:
            print(f"refused\t{nm}\t{exc}")
            status = 1
    return status, {"reclaim": reclaim, "freed": freed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="*", help="repository paths (default: the cwd's repository)")
    parser.add_argument("--apply", action="store_true", help="remove the worktrees marked remove")
    parser.add_argument("--strip-node-modules", action="store_true",
                        help="also delete ignored node_modules/ in clean, idle worktrees that are kept")
    args = parser.parse_args(argv)
    now, cwd, home = time.time(), Path.cwd().resolve(), Path.home().resolve()
    status, done, reclaim, freed = 0, 0, 0, 0
    for repo in args.repos or ["."]:
        main_path = _main_checkout(repo)
        if main_path is None:
            print(f"worktree_prune: {repo} is not a git repository", file=sys.stderr)
            status = 1
            continue
        code, totals = run_repo(main_path, args, now, cwd, home)
        status, done = max(status, code), done + 1
        reclaim += totals["reclaim"]
        freed += totals["freed"]
    if not done:
        return status
    if args.apply:
        print(f"freed: {_gb(freed)} (APFS may report free space late)")
    else:
        print(f"total reclaimable: {_gb(reclaim)}")
        print("report only: rerun with --apply to act")
    return status


if __name__ == "__main__":
    sys.exit(main())
