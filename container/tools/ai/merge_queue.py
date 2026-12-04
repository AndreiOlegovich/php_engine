#!/usr/bin/env python3
# version 0.1.0
"""Approve reviewed worktrees, then merge them all into main with one command.

The supervisor (Claude Code or OpenCode on the host) reviews a worker's
worktree, stages exactly the reviewed paths and runs `approve`. The owner runs
`merge`, once, for every approved task. `merge` can be run again after any
stop: what is already on main is skipped, so a second run never fails on the
work of the first one.

  approve SLUG --message TEXT | --message-file FILE [--worktree PATH]
      Records the staged set of the task's worktree and the commit message in
      container/reports/delegate/SLUG/approved.json. Refuses when a path is
      changed but not staged, when an untracked file is not ignored, or when
      nothing is staged. Runs the commit hooks on the staged set
      (`pre-commit run`), the same check the commit will run, so a hook
      failure shows up now and not on the owner's side. Warns when another
      approved task stages one of the same paths: merge them in order, the
      later one is rebased onto the earlier.
  merge [SLUG ...] [--dry-run]
      For each approved task (default: all, in approval order): skip it when
      its commit is on main already; otherwise check that the staged set is
      still the approved one, commit, rebase onto main, fast-forward main,
      copy the worker's new images (git-ignored, so the merge does not carry
      them) into the main checkout with copy_worktree_images.py, remove the
      worktree and delete the branch. Stops at the first problem
      with the reason and what to do. --dry-run checks every task and changes
      nothing: run it before you hand the merge command to the owner.
  status
      Every approved task: waiting, merged (with the commit) or gone.

Files a page writes while it is rendered (visit counters and the like) are
tracked in some sites and change in every worktree that renders pages. List
them in SITE_MERGE_RESTORE of container/site-profile.env, separated by
spaces, paths from the repository root; approve and merge put each back to
its committed state (git checkout) before they look at the worktree, and
merge does the same in the main checkout.

The worktree of a task comes from delegate.py's state.json; --worktree gives
it for a branch that delegate.py did not make. The task's branch is the
worktree's branch. The main checkout must be on main (--main NAME for
another name).

Exit: 0 done (or nothing to do), 1 a check failed (the message says which),
2 bad arguments.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
SLUG_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-")
# Untracked files of a worktree that are ours, not the worker's: a link to
# the venv of the main checkout. They are removed before the worktree is.
OWN_LINKS = ("container/.venv",)


class QueueError(RuntimeError):
    """A check failed; the message says what to do. Exit 1."""


@dataclass
class Env:
    repo: Path = REPO_ROOT
    main: str = "main"
    hooks: bool = True

    @property
    def state_root(self) -> Path:
        return self.repo / "container" / "reports" / "delegate"


def git(path: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(path), "-c", "core.quotepath=off", *args], capture_output=True, text=True, check=False)
    if check and result.returncode:
        raise QueueError(f"git {' '.join(args)} in {path}: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def git_ok(path: Path, *args: str) -> bool:
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, check=False).returncode == 0


def now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def read_profile(repo: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    path = repo / "container" / "site-profile.env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def restore_paths(env: Env) -> list[str]:
    return read_profile(env.repo).get("SITE_MERGE_RESTORE", "").split()


def restore(env: Env, tree: Path) -> None:
    """Put the SITE_MERGE_RESTORE paths of tree back to their committed state."""
    for rel in restore_paths(env):
        if git_ok(tree, "ls-files", "--error-unmatch", "--", rel):
            if git(tree, "status", "--porcelain", "--", rel):
                git(tree, "checkout", "HEAD", "--", rel)
        elif (tree / rel).is_file() and not git_ok(tree, "check-ignore", "-q", "--", rel):
            (tree / rel).unlink()


def staged(tree: Path) -> list[str]:
    """The staged set as name-status lines, sorted."""
    out = git(tree, "diff", "--cached", "--name-status")
    return sorted(line for line in out.splitlines() if line)


def staged_paths(lines: list[str]) -> set[str]:
    return {part for line in lines for part in line.split("\t")[1:]}


def unstaged(tree: Path) -> list[str]:
    return [line for line in git(tree, "diff", "--name-only").splitlines() if line]


def untracked(tree: Path) -> list[str]:
    out = git(tree, "ls-files", "--others", "--exclude-standard")
    return [line for line in out.splitlines() if line and line not in OWN_LINKS]


def check_slug(slug: str) -> str:
    if not slug or len(slug) > 48 or not set(slug) <= SLUG_CHARS or slug.startswith("-"):
        raise argparse.ArgumentTypeError(f"slug {slug!r}: use lower-case letters, digits and dashes, at most 48")
    return slug


def approved_file(env: Env, slug: str) -> Path:
    return env.state_root / slug / "approved.json"


def load(env: Env, slug: str) -> dict[str, Any]:
    path = approved_file(env, slug)
    if not path.is_file():
        raise QueueError(f"{slug} is not approved: review it, stage the reviewed paths, then run approve {slug}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def save(env: Env, entry: dict[str, Any]) -> None:
    path = approved_file(env, entry["slug"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def all_entries(env: Env) -> list[dict[str, Any]]:
    if not env.state_root.is_dir():
        return []
    entries = [json.loads(p.read_text(encoding="utf-8")) for p in env.state_root.glob("*/approved.json")]
    return sorted(entries, key=lambda e: (e["approved"], e["slug"]))


def task_worktree(env: Env, slug: str, given: Path | None) -> Path:
    if given is not None:
        return given.resolve()
    state = env.state_root / slug / "state.json"
    if not state.is_file():
        raise QueueError(f"no delegate task {slug}: pass --worktree PATH")
    return Path(json.loads(state.read_text(encoding="utf-8"))["worktree"])


def on_main(env: Env, entry: dict[str, Any]) -> str:
    """The commit on main that holds this task, or ''."""
    sha = entry.get("merged", "")
    if sha and git_ok(env.repo, "merge-base", "--is-ancestor", sha, env.main):
        return str(sha)
    found = git(env.repo, "log", "--format=%h", "--fixed-strings", f"--grep={entry['message'].splitlines()[0]}", env.main)
    return found.splitlines()[0] if found else ""


def check_worktree(env: Env, tree: Path, expect: list[str] | None) -> list[str]:
    restore(env, tree)
    left = unstaged(tree)
    if left:
        raise QueueError(f"{tree}: changed but not staged (stage what you reviewed, or put the rest back):\n  " + "\n  ".join(left))
    extra = untracked(tree)
    if extra:
        raise QueueError(f"{tree}: untracked files that are not ignored (stage, delete or ignore them):\n  " + "\n  ".join(extra))
    lines = staged(tree)
    if not lines:
        raise QueueError(f"{tree}: nothing is staged")
    if expect is not None and lines != expect:
        added = sorted(set(lines) - set(expect))
        gone = sorted(set(expect) - set(lines))
        raise QueueError(f"{tree}: the staged set changed since approve; review it again, then approve again.\n  new: {added or '-'}\n  missing: {gone or '-'}")
    return lines


def run_hooks(tree: Path) -> None:
    result = subprocess.run(["pre-commit", "run"], cwd=tree, capture_output=True, text=True, check=False)
    if result.returncode:
        failed = [line for line in result.stdout.splitlines() if not line.rstrip().endswith(("Passed", "Skipped"))]
        raise QueueError("the commit hooks fail on the staged set; fix that first:\n" + "\n".join(failed[-60:]))


def command_approve(env: Env, args: argparse.Namespace) -> int:
    slug = args.slug
    tree = task_worktree(env, slug, args.worktree)
    if not tree.is_dir():
        raise QueueError(f"{tree} does not exist")
    message = args.message if args.message is not None else Path(args.message_file).read_text(encoding="utf-8")
    message = message.strip()
    if not message:
        raise QueueError("the commit message is empty")
    lines = check_worktree(env, tree, None)
    if env.hooks:
        run_hooks(tree)
        lines = check_worktree(env, tree, None)  # a hook may have fixed a file
    branch = git(tree, "branch", "--show-current")
    if not branch or branch == env.main:
        raise QueueError(f"{tree} is on {branch or 'a detached HEAD'}: a task needs its own branch")
    entry = {"slug": slug, "worktree": str(tree), "branch": branch, "message": message, "staged": lines, "approved": now(), "merged": ""}
    mine = staged_paths(lines)
    for other in all_entries(env):
        if other["slug"] != slug and not on_main(env, other):
            common = sorted(mine & staged_paths(other["staged"]))
            if common:
                print(f"WARNING: {other['slug']} (approved earlier) stages the same paths; merge keeps the order, and {slug} is rebased onto it. Shared: {', '.join(common[:10])}{' ...' if len(common) > 10 else ''}")
    save(env, entry)
    print(f"approved {slug}: {len(lines)} staged path(s) on {branch}")
    print("check: python3 container/tools/ai/merge_queue.py merge --dry-run\nowner: python3 container/tools/ai/merge_queue.py merge")
    return 0


def copy_images(tree: Path) -> bool:
    """Copy the worker's new images (git-ignored) into the main checkout; False keeps the worktree."""
    tool = Path(__file__).resolve().parent / "copy_worktree_images.py"
    if not tree.is_dir() or not tool.is_file():
        return True
    result = subprocess.run([sys.executable, str(tool), str(tree)], capture_output=True, text=True, check=False)
    if result.stdout.strip():
        print(result.stdout.rstrip())
    if result.returncode:
        print(f"images: an image differs from the main checkout's; the worktree {tree} stays. Decide, then:\n  python3 {tool} {tree} --overwrite   (or keep main's), then run merge again")
        return False
    return True


def remove_worktree(env: Env, tree: Path, branch: str) -> None:
    if not copy_images(tree):
        return
    for rel in OWN_LINKS:
        link = tree / rel
        if link.is_symlink():
            link.unlink()
    if tree.is_dir():
        git(env.repo, "worktree", "remove", str(tree))
    if git_ok(env.repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        git(env.repo, "branch", "-d", branch)


def merge_one(env: Env, entry: dict[str, Any], dry_run: bool) -> None:
    slug, tree, branch = entry["slug"], Path(entry["worktree"]), entry["branch"]
    sha = on_main(env, entry)
    if sha:
        print(f"{slug}: on {env.main} already ({sha})")
        if not dry_run and (tree.is_dir() or git_ok(env.repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")):
            remove_worktree(env, tree, branch)
            if not tree.is_dir():
                print(f"{slug}: worktree and branch removed")
        return
    if not tree.is_dir():
        raise QueueError(f"{slug}: {tree} is gone and its commit is not on {env.main}")
    if git(tree, "branch", "--show-current") != branch:
        raise QueueError(f"{slug}: {tree} is not on {branch} any more")
    head_msg = git(tree, "log", "-1", "--format=%B").strip()
    committed = head_msg == entry["message"]
    if not committed:
        check_worktree(env, tree, entry["staged"])
    if dry_run:
        print(f"{slug}: ready ({len(entry['staged'])} path(s){', committed' if committed else ''})")
        return
    if not committed:
        result = subprocess.run(["git", "-C", str(tree), "commit", "-q", "-F", "-"], input=entry["message"], text=True, capture_output=True, check=False)
        if result.returncode:
            raise QueueError(f"{slug}: the commit failed (hooks?); nothing was committed:\n{result.stdout}{result.stderr}")
    rebase = subprocess.run(["git", "-C", str(tree), "rebase", "-q", env.main], capture_output=True, text=True, check=False)
    if rebase.returncode:
        subprocess.run(["git", "-C", str(tree), "rebase", "--abort"], capture_output=True, check=False)
        raise QueueError(f"{slug}: the rebase onto {env.main} conflicts (another task changed the same lines). The commit stays on {branch}; the supervisor resolves it and approves again.\n{rebase.stdout}{rebase.stderr}")
    git(env.repo, "merge", "-q", "--ff-only", branch)
    entry["merged"] = git(env.repo, "rev-parse", "--short", "HEAD")
    save(env, entry)
    print(f"{slug}: merged as {entry['merged']}")
    remove_worktree(env, tree, branch)
    if not tree.is_dir():
        print(f"{slug}: worktree and branch removed")


def command_merge(env: Env, args: argparse.Namespace) -> int:
    entries = [load(env, slug) for slug in args.slugs] if args.slugs else all_entries(env)
    if not entries:
        print("nothing approved")
        return 0
    current = git(env.repo, "branch", "--show-current")
    if current != env.main:
        raise QueueError(f"{env.repo} is on {current or 'a detached HEAD'}, not {env.main}")
    restore(env, env.repo)
    dirty = git(env.repo, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise QueueError(f"{env.repo} has uncommitted changes; commit or put them back first:\n{dirty}")
    for entry in entries:
        merge_one(env, entry, args.dry_run)
    print("dry run: nothing changed" if args.dry_run else git(env.repo, "log", "--oneline", f"-{min(len(entries) + 1, 10)}"))
    return 0


def command_status(env: Env, _args: argparse.Namespace) -> int:
    entries = all_entries(env)
    if not entries:
        print("nothing approved")
    for entry in entries:
        sha = on_main(env, entry)
        state = f"on {env.main} ({sha})" if sha else ("waiting" if Path(entry["worktree"]).is_dir() else "worktree gone, not merged")
        print(f"{entry['slug']:<32} {state:<28} {entry['message'].splitlines()[0][:60]}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="merge_queue.py", description=__doc__.split("\n", 1)[0], allow_abbrev=False)
    parser.add_argument("--main", default="main", help="the branch the tasks merge into (default: main)")
    sub = parser.add_subparsers(dest="command", required=True)
    approve = sub.add_parser("approve", help="record the reviewed staged set and the commit message", allow_abbrev=False)
    approve.add_argument("slug", type=check_slug)
    group = approve.add_mutually_exclusive_group(required=True)
    group.add_argument("--message", help="the commit message")
    group.add_argument("--message-file", help="a file with the commit message")
    approve.add_argument("--worktree", type=Path, help="the worktree, when delegate.py did not make it")
    approve.add_argument("--no-hooks", action="store_true", help="skip the pre-commit run (tests only)")
    merge = sub.add_parser("merge", help="commit and merge every approved task (the owner runs it)", allow_abbrev=False)
    merge.add_argument("slugs", nargs="*")
    merge.add_argument("--dry-run", action="store_true", help="check only, change nothing")
    sub.add_parser("status", help="every approved task and where it is", allow_abbrev=False)
    return parser


def main(argv: list[str] | None = None, env: Env | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    env = env or Env()
    env.main = args.main
    if getattr(args, "no_hooks", False):
        env.hooks = False
    commands = {"approve": command_approve, "merge": command_merge, "status": command_status}
    try:
        return commands[args.command](env, args)
    except QueueError as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
