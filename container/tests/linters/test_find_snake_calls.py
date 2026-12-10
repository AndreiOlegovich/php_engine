# version 0.1.1
"""find-snake-calls.py checks the PHP files of the site, not the ones git ignores.

A "* copy*" folder or a backup copy is not deployed; a finding there is noise.
Each test builds a tiny tree with one engine class and one wrong call.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "linters" / "find-snake-calls.py"
ENGINE = "<?php\n\nclass Page\n{\n    public function getAdsBlock()\n    {\n    }\n}\n"
CALL = "<?php\n\n$page->get_ads_block();\n"


@pytest.fixture(autouse=True)
def _no_hook_git_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """A commit runs the hooks with GIT_DIR set; the test repositories must not inherit it."""
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        monkeypatch.delenv(name, raising=False)


def make_tree(root: Path, git: bool) -> Path:
    src = root / "src"
    (src / ".php").mkdir(parents=True)
    (src / ".php" / "Page.php").write_text(ENGINE, encoding="utf-8")
    (src / "page.php").write_text(CALL, encoding="utf-8")
    (src / "old copy").mkdir()
    (src / "old copy" / "page.php").write_text(CALL, encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        (root / ".gitignore").write_text("* copy*\n", encoding="utf-8")
    return src


def run(src: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--src", str(src)], capture_output=True, text=True, cwd=cwd, check=False)


def test_ignored_copies_are_not_checked(tmp_path: Path) -> None:
    src = make_tree(tmp_path, git=True)
    result = run(src, tmp_path)
    assert result.returncode == 1
    assert "snake-case: 1 error(s)" in result.stdout
    assert "old copy" not in result.stdout


def test_the_answer_does_not_depend_on_the_working_directory(tmp_path: Path) -> None:
    src = make_tree(tmp_path, git=True)
    assert "snake-case: 1 error(s)" in run(src, Path("/")).stdout


def test_outside_git_every_file_is_checked(tmp_path: Path) -> None:
    src = make_tree(tmp_path, git=False)
    result = run(src, tmp_path)
    assert "snake-case: 2 error(s)" in result.stdout
