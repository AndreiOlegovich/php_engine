# version 0.1.0
"""Tests for tools/ai/merge_queue.py (offline: a temporary repo with worktrees)."""

import subprocess
import sys
from pathlib import Path

import pytest

TOOLS_AI = Path(__file__).resolve().parent.parent.parent / "tools" / "ai"

sys.path.insert(0, str(TOOLS_AI))

import merge_queue  # pylint: disable=wrong-import-position,import-error  # noqa: E402

IDENT = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), *IDENT, *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    repo = tmp_path / "site"
    src = repo / "container" / "src"
    src.mkdir(parents=True)
    (repo / ".gitignore").write_text("container/reports/\n", encoding="utf-8")
    (src / "a.php").write_text("<?php\n\necho 'a';\n", encoding="utf-8")
    (src / "b.php").write_text("<?php\n\necho 'b';\n", encoding="utf-8")
    (src / "counter.txt").write_text("1\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "start")
    return repo


def worktree(repo: Path, slug: str) -> Path:
    tree = repo.parent / f"site-agent-{slug}"
    git(repo, "worktree", "add", "-q", "-b", f"agent/{slug}", str(tree), "main")
    return tree


def edit(tree: Path, name: str, text: str) -> None:
    (tree / "container" / "src" / name).write_text(text, encoding="utf-8")
    git(tree, "add", f"container/src/{name}")


def run(repo: Path, *argv: str) -> int:
    return merge_queue.main(list(argv), merge_queue.Env(repo=repo, hooks=False))


def approve(repo: Path, slug: str, tree: Path, message: str) -> int:
    return run(repo, "approve", slug, "--message", message, "--worktree", str(tree), "--no-hooks")


def test_approve_then_merge_two_tasks(repo: Path) -> None:
    one, two = worktree(repo, "one"), worktree(repo, "two")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    edit(two, "b.php", "<?php\n\necho 'B';\n")
    assert approve(repo, "one", one, "Fix a") == 0
    assert approve(repo, "two", two, "Fix b\n\nBody.") == 0
    assert run(repo, "merge", "--dry-run") == 0
    assert git(repo, "log", "--format=%s", "-1") == "start"
    assert run(repo, "merge") == 0
    assert git(repo, "log", "--format=%s", "-3").splitlines() == ["Fix b", "Fix a", "start"]
    assert not one.exists() and not two.exists()
    assert git(repo, "branch", "--list", "agent/*") == ""


def test_merge_again_skips_what_is_on_main(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    approve(repo, "one", one, "Fix a")
    assert run(repo, "merge") == 0
    assert run(repo, "merge") == 0
    assert "on main already" in capsys.readouterr().out


def test_approve_refuses_unstaged_change(repo: Path) -> None:
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    (one / "container" / "src" / "b.php").write_text("changed\n", encoding="utf-8")
    assert approve(repo, "one", one, "Fix a") == 1


def test_approve_refuses_untracked_file(repo: Path) -> None:
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    (one / "container" / "src" / "new.php").write_text("<?php\n", encoding="utf-8")
    assert approve(repo, "one", one, "Fix a") == 1


def test_merge_stops_when_staged_set_changed(repo: Path) -> None:
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    approve(repo, "one", one, "Fix a")
    edit(one, "b.php", "<?php\n\necho 'B';\n")
    assert run(repo, "merge") == 1
    assert git(repo, "log", "--format=%s", "-1") == "start"


def test_restore_paths_are_put_back(repo: Path) -> None:
    (repo / "container" / "site-profile.env").write_text('SITE_MERGE_RESTORE="container/src/counter.txt"\n', encoding="utf-8")
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    (one / "container" / "src" / "counter.txt").write_text("7\n", encoding="utf-8")
    (repo / "container" / "src" / "counter.txt").write_text("9\n", encoding="utf-8")
    assert approve(repo, "one", one, "Fix a") == 0
    assert run(repo, "merge") == 0
    assert (repo / "container" / "src" / "counter.txt").read_text(encoding="utf-8") == "1\n"


def test_overlap_warns_and_conflict_stops_cleanly(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one, two = worktree(repo, "one"), worktree(repo, "two")
    edit(one, "a.php", "<?php\n\necho 'one';\n")
    edit(two, "a.php", "<?php\n\necho 'two';\n")
    approve(repo, "one", one, "One")
    approve(repo, "two", two, "Two")
    assert "stages the same paths" in capsys.readouterr().out
    assert run(repo, "merge") == 1
    assert git(repo, "log", "--format=%s", "-1") == "One"
    assert two.is_dir() and git(two, "log", "--format=%s", "-1") == "Two"
    assert "rebase" not in git(two, "status")


def test_status_lists_tasks(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho 'A';\n")
    approve(repo, "one", one, "Fix a")
    assert run(repo, "status") == 0
    assert "waiting" in capsys.readouterr().out
    run(repo, "merge")
    run(repo, "status")
    assert "on main" in capsys.readouterr().out


def test_merge_copies_new_images_before_removing_the_worktree(repo: Path) -> None:
    (repo / ".gitignore").write_text("container/reports/\n*.jpg\n", encoding="utf-8")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore images")
    one = worktree(repo, "one")
    edit(one, "a.php", "<?php\n\necho '<img src=\"/new.jpg\">';\n")
    (one / "container" / "src" / "new.jpg").write_bytes(b"\xff\xd8\xff")
    approve(repo, "one", one, "Add a banner")
    assert run(repo, "merge") == 0
    assert (repo / "container" / "src" / "new.jpg").read_bytes() == b"\xff\xd8\xff"
    assert not one.exists()
