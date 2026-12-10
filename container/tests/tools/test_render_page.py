# version 0.1.0
"""Tests for tools/render_page.php, run with the host's PHP CLI (skipped without one)."""

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent.parent / "tools" / "render_page.php"
PHP = shutil.which("php")

pytestmark = pytest.mark.skipif(PHP is None, reason="no php on PATH")


def render(root: Path, url: str) -> tuple[str, str, int]:
    assert PHP is not None
    result = subprocess.run([PHP, str(SCRIPT), str(root), url], capture_output=True, text=True, check=False)
    return result.stdout, result.stderr, result.returncode


def test_whole_page_and_query_reaches_get(tmp_path: Path) -> None:
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "index.php").write_text("<?php\necho '<html><body>', htmlspecialchars($_GET['q'] ?? ''), ' ', basename(getcwd()), ' ', $_SERVER['DOCUMENT_ROOT'] === realpath('..') ? 'root' : 'bad', '</body></html>';\n", encoding="utf-8")
    out, err, code = render(tmp_path, '/p/?q="><script>x</script>')
    assert code == 0
    assert "&quot;&gt;&lt;script&gt;" in out and "<script>x" not in out
    assert " p root" in out
    assert "whole html=1" in err


def test_cut_page_and_no_variable_leak(tmp_path: Path) -> None:
    (tmp_path / "a.php").write_text("<?php\necho '<html>', isset($root) ? 'leak' : 'none';\nexit;\n", encoding="utf-8")
    out, err, _ = render(tmp_path, "/a.php")
    assert "none" in out
    assert " CUT " in err


def test_missing_file(tmp_path: Path) -> None:
    _, err, code = render(tmp_path, "/nope.php")
    assert code == 3 and "MISSING" in err
