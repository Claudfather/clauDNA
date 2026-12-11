"""Tests for scripts/worktree_prune.py — `/claudna:worktree prune`.

Every repository here is a throwaway in `tmp_path`: a bare `origin.git`, a clone
`main` pushed to `origin/main`, and worktrees under `main-worktrees/`. Commits are
dated five days back and each worktree's index is aged to match, so a tree is
idle unless a test makes it fresh. PR state is faked by monkeypatching
`pr_state`, or by a fake `gh` on `PATH`; nothing touches the network.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import worktree_prune as wp  # noqa: E402

SCRIPT = REPO_ROOT / "scripts" / "worktree_prune.py"
OLD = time.time() - 5 * 86400


@pytest.fixture(autouse=True)
def _isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@example.com")
        monkeypatch.setenv(f"GIT_{who}_DATE", f"@{int(OLD)} +0000")
    monkeypatch.chdir(tmp_path)


def _git(repo: Path, *args: str, **env: str) -> str:
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                         env={**os.environ, **env})
    assert run.returncode == 0, run.stderr
    return run.stdout.strip()


def _commit(repo: Path, name: str, text: str, **env: str) -> str:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    _git(repo, "add", "-f", name)
    _git(repo, "commit", "-q", "-m", name, **env)
    return _git(repo, "rev-parse", "HEAD")


def _age_index(wt: Path, when: float = OLD) -> None:
    index = wt / _git(wt, "rev-parse", "--git-path", "index")
    os.utime(index, (when, when))


@pytest.fixture
def repo(tmp_path: Path):
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    main = tmp_path / "main"
    _git(tmp_path, "clone", "-q", str(origin), str(main))
    _git(main, "checkout", "-q", "-b", "main")
    _commit(main, ".gitignore", "node_modules/\n.next/\nlocal/\nbuild/\n")
    _commit(main, "README.md", "hello\n")
    _git(main, "push", "-q", "-u", "origin", "main")
    main = main.resolve()

    def add(name: str, branch: str | None = None, at: Path | None = None) -> Path:
        path = at or (main.parent / "main-worktrees" / name)
        _git(main, "worktree", "add", "-q", "-b", branch or name, str(path))
        _age_index(path)
        return path.resolve()

    return main, add


def _classify(main: Path, path: Path, **kw):
    rec = next(r for r in wp.worktrees(main) if r["path"].resolve() == path)
    rec["path"] = path
    opts = {"now": time.time(), "cwd": main.parent, "home": Path(os.environ["HOME"]), "ref": "refs/remotes/origin/main"}
    opts.update(kw)
    return wp.classify(main, rec, **opts)


@pytest.fixture
def no_prs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wp, "pr_state", lambda main, branch: "none")


@pytest.fixture
def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/sh\nprintf \'%s\' "$FAKE_GH_OUT"\nexit "${FAKE_GH_EXIT:-0}"\n')
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def set_prs(prs, code: int = 0) -> None:
        monkeypatch.setenv("FAKE_GH_OUT", json.dumps(prs))
        monkeypatch.setenv("FAKE_GH_EXIT", str(code))

    return set_prs


def test_merged_clean_idle_worktree_is_removable_by_ancestry(repo, no_prs):
    main, add = repo
    wt = add("done")
    verdict, reason = _classify(main, wt)
    assert verdict == "remove" and "(ancestor)" in reason


def _squash(main: Path, wt: Path) -> tuple[str, str]:
    head = _commit(wt, "feature.txt", "feature\n")
    _age_index(wt)
    merge = _commit(main, "feature.txt", "feature\n", GIT_COMMITTER_DATE=f"@{int(OLD) + 60} +0000")
    assert merge != head
    _git(main, "push", "-q", "origin", "main")
    return head, merge


def test_squash_merged_pr_head_equal_to_head_is_removable(repo, fake_gh):
    main, add = repo
    wt = add("squashed")
    head, merge = _squash(main, wt)
    fake_gh([{"state": "MERGED", "headRefOid": head, "mergeCommit": {"oid": merge}}])
    verdict, reason = _classify(main, wt)
    assert verdict == "remove" and "(pr-merged)" in reason


def test_pr_head_differs_from_head_is_kept(repo, fake_gh):
    main, add = repo
    wt = add("later")
    head, merge = _squash(main, wt)
    _commit(wt, "after.txt", "post-merge work\n")
    _age_index(wt)
    fake_gh([{"state": "MERGED", "headRefOid": head, "mergeCommit": {"oid": merge}}])
    assert _classify(main, wt) == ("keep", "not in origin/main")


def test_a_local_branch_named_origin_main_does_not_shadow_the_remote_ref(repo, no_prs, capsys):
    main, add = repo
    wt = add("shadowed")
    head = _commit(wt, "unmerged.txt", "not on origin/main\n")
    _age_index(wt)
    _git(main, "branch", "origin/main", head)  # a local ref that would contain HEAD
    assert _classify(main, wt) == ("keep", "not in origin/main")
    assert wp.main([str(main)]) == 0
    assert "remove\t" not in capsys.readouterr().out


def test_uncommitted_and_untracked_changes_are_kept(repo, no_prs):
    main, add = repo
    modified, untracked = add("modified"), add("untracked")
    (modified / "README.md").write_text("changed\n")
    (untracked / "new.txt").write_text("new\n")
    for wt in (modified, untracked):
        assert _classify(main, wt) == ("keep", "uncommitted or untracked changes")


def test_open_pr_is_kept(repo, fake_gh):
    main, add = repo
    wt = add("review")
    fake_gh([{"state": "OPEN", "headRefOid": "x", "mergeCommit": None}])
    assert _classify(main, wt) == ("keep", "open PR")


def test_active_within_two_days_is_kept(repo, no_prs):
    main, add = repo
    fresh_index = add("fresh-index")
    _age_index(fresh_index, time.time())
    fresh_commit = add("fresh-commit")
    now = f"@{int(time.time())} +0000"
    _commit(fresh_commit, "new.txt", "new\n", GIT_AUTHOR_DATE=now, GIT_COMMITTER_DATE=now)
    _age_index(fresh_commit)
    for wt in (fresh_index, fresh_commit):
        assert _classify(main, wt) == ("keep", "active within 2 days")


def test_locked_and_current_cwd_are_kept(repo, no_prs):
    main, add = repo
    locked, here = add("locked"), add("here")
    _git(main, "worktree", "lock", str(locked))
    assert _classify(main, locked) == ("keep", "locked")
    (here / "sub").mkdir()
    assert _classify(main, here, cwd=here / "sub") == ("keep", "the current session's folder")


def test_exclusions(repo, no_prs, tmp_path: Path):
    main, add = repo
    home = Path(os.environ["HOME"])
    assert _classify(main, main)[1] == "excluded: the main checkout"
    trees = [
        add("codex-branch", branch="codex/x"),
        add("review", at=tmp_path / "codex-review-worktrees" / "x"),
        add("codex-dir", at=tmp_path / "codex" / "x"),
        add("app", at=home / ".codex" / "worktrees" / "x"),
        add("fleet", at=main / "local" / "x"),
    ]
    for wt in trees:
        verdict, reason = _classify(main, wt)
        assert verdict == "keep" and reason.startswith("excluded:"), (wt, reason)
    volume = {"path": Path("/Volumes/disk/x"), "branch": "x", "bare": False}
    assert wp.excluded(volume, main, home) == "under /Volumes"
    volume["path"] = Path("/volumes/disk/x")
    assert wp.excluded(volume, main, home) == "under /Volumes"


def test_gh_missing_or_failing_means_unknown_and_kept(repo, fake_gh, monkeypatch):
    main, add = repo
    wt = add("unknown")
    want = ("keep", "PR state unknown (gh missing or not signed in)")
    fake_gh([], code=1)
    assert _classify(main, wt) == want
    monkeypatch.setenv("FAKE_GH_EXIT", "0")
    monkeypatch.setenv("FAKE_GH_OUT", "not json")
    assert _classify(main, wt) == want
    monkeypatch.setattr(wp.shutil, "which", lambda name: None)
    assert _classify(main, wt) == want


def test_ignored_output_outside_the_regenerable_list_is_kept(repo, no_prs):
    main, add = repo
    held, regenerable = add("held"), add("regenerable")
    (held / "local").mkdir()
    (held / "local" / "out.bin").write_text("results\n")
    for wt in (held, regenerable):
        (wt / "node_modules").mkdir()
        (wt / "node_modules" / "x.js").write_text("x\n")
        (wt / ".next").mkdir()
    (regenerable / "build").mkdir()
    (regenerable / "build" / "out.js").write_text("x\n")
    assert _classify(main, held) == ("keep", "holds ignored files: local")
    assert _classify(main, regenerable)[0] == "remove"


def test_regenerable_names_like_build_count_only_at_the_top_level(repo, no_prs):
    main, add = repo
    _commit(main, "results/README.md", "tracked, so git reports results/build/ itself\n")
    _git(main, "push", "-q", "origin", "main")
    wt = add("results")
    (wt / "results" / "build").mkdir()
    (wt / "results" / "build" / "run.csv").write_text("data\n")
    assert _classify(main, wt) == ("keep", "holds ignored files: results/build")


def test_ignored_output_is_seen_when_config_hides_untracked_files(repo, no_prs):
    main, add = repo
    _git(main, "config", "status.showUntrackedFiles", "no")
    wt = add("hidden")
    (wt / "local").mkdir()
    (wt / "local" / "data").write_text("results\n")
    assert _classify(main, wt) == ("keep", "holds ignored files: local")
    untracked = add("untracked-hidden")
    (untracked / "new.txt").write_text("work\n")
    assert _classify(main, untracked) == ("keep", "uncommitted or untracked changes")


def test_apply_removes_without_force_keeps_branch_and_prunes(repo, no_prs, capsys):
    main, add = repo
    done, gone = add("done"), add("gone")
    shutil.rmtree(gone)  # a stale record whose directory is gone
    assert wp.main(["--apply", str(main)]) == 0
    out = capsys.readouterr().out
    assert f"removed\t{done}" in out and f"missing\t-\t{gone}" in out
    assert not done.exists()
    assert "done" in _git(main, "branch", "--list", "done")
    listed = _git(main, "worktree", "list", "--porcelain")
    assert str(done) not in listed and str(gone) not in listed


def test_apply_refusal_is_reported_and_exit_1(repo, no_prs, monkeypatch, capsys):
    main, add = repo
    wt = add("dirty")
    (wt / "untracked.txt").write_text("work\n")
    monkeypatch.setattr(wp, "is_clean", lambda path: True)  # dirty after classification
    assert wp.main(["--apply", str(main)]) == 1
    assert f"refused\t{wt}" in capsys.readouterr().out
    assert (wt / "untracked.txt").exists()


def test_report_changes_nothing(repo, no_prs, capsys):
    main, add = repo
    trees = [add("one"), add("two")]
    before = _git(main, "worktree", "list", "--porcelain")
    assert wp.main([str(main)]) == 0
    out = capsys.readouterr().out
    assert out.rstrip().endswith("report only: rerun with --apply to act")
    assert out.count("remove\t") == 2
    assert _git(main, "worktree", "list", "--porcelain") == before
    assert all(t.is_dir() for t in trees)


def test_strip_node_modules_deletes_only_ignored_node_modules(repo, no_prs, capsys):
    main, add = repo
    kept, dirty = add("unmerged"), add("dirty")
    _commit(kept, "src/node_modules/keep.txt", "tracked\n")
    _age_index(kept)
    for wt in (kept, dirty):
        (wt / "node_modules").mkdir()
        (wt / "node_modules" / "x.js").write_text("x\n")
    (dirty / "untracked.txt").write_text("work\n")
    assert wp.main(["--apply", "--strip-node-modules", str(main)]) == 0
    capsys.readouterr()
    assert not (kept / "node_modules").exists()
    assert (kept / "src" / "node_modules" / "keep.txt").exists()
    assert (dirty / "node_modules" / "x.js").exists()


def test_strip_does_not_walk_into_a_nested_worktree(repo, no_prs, capsys):
    main, add = repo
    outer = add("outer")
    _commit(outer, "outer.txt", "unmerged\n")
    _age_index(outer)
    inner = add("inner", at=outer / "local" / "inner")
    (inner / "node_modules").mkdir()
    (inner / "node_modules" / "x.js").write_text("x\n")
    (inner / "untracked.txt").write_text("work\n")
    assert wp.node_modules_dirs(outer) == []
    assert wp.main(["--apply", "--strip-node-modules", str(main)]) == 0
    capsys.readouterr()
    assert (inner / "node_modules" / "x.js").exists()


def test_bare_run_outside_a_repo_exits_1_without_traceback(tmp_path: Path):
    work = tmp_path / "work"
    work.mkdir()
    run = subprocess.run([sys.executable, str(SCRIPT)], cwd=work, capture_output=True, text=True,
                         env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)})
    assert run.returncode == 1
    assert "is not a git repository" in run.stderr and "Traceback" not in run.stderr
