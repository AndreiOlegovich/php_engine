# version 0.1.0
"""Tests for tools/php_deps.py: the functions and classes a site uses that its PHP lacks.

Regression: an imported site called easter_days() (the calendar extension),
which its hosting had and the official php image does not. php -l, phpcs and
the gate passed; the pages died at runtime with "Call to undefined function".
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))

pd = importlib.import_module("php_deps")

# The official image: no calendar, no imagick, no gd.
IMAGE = "php:8.5-cli"

PAGES = {
    "easter.php": "<?php\n\n$days = easter_days(2027);\necho \\easter_days(2028);\n",
    "own.php": "<?php\n\nfunction site_helper($x)\n{\n    return strlen($x);\n}\n\necho site_helper('a') . mb_strlen('b');\n",
    "spaced.php": "<?php\n\nnamespace Site\\Pages;\n\necho strtoupper('a');\necho \\Site\\Pages\\local_tool();\n\nfunction local_tool()\n{\n    return 1;\n}\n",
    "methods.php": "<?php\n\n$page->easter_days();\nPage::cal_days_in_month();\n$x = new Page();\n$y = new \\DateTime();\n",
    "pictures.php": "<?php\n\n$im = new Imagick('a.jpg');\nimagecreatetruecolor(1, 1);\n",
    "classes.php": "<?php\n\nclass Page\n{\n}\n",
    "lost.php": "<?php\n\nrender_old_menu();\n",
    "removed.php": "<?php\n\nwhile (list($k, $v) = each($a)) {\n}\n",
}

needs_image = pytest.mark.skipif(
    shutil.which("docker") is None or subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False).returncode != 0,
    reason=f"docker and the image {IMAGE} are needed (docker pull {IMAGE})",
)


def make_site(root: Path, pages: dict[str, str]) -> Path:
    src = root / "src"
    src.mkdir()
    for name, text in pages.items():
        (src / name).write_text(text, encoding="utf-8")
    return src


def run_tool(capsys: pytest.CaptureFixture[str], src: Path, *extra: str) -> tuple[int, str]:
    code = pd.main(["--src", str(src), "--image", IMAGE, "--profile", str(src / "no-profile.env"), *extra])
    return code, capsys.readouterr().out


def test_extension_list_reads_php_m_output() -> None:
    php_m = "[PHP Modules]\nCore\ncalendar\nZend OPcache\nmbstring\n\n[Zend Modules]\nZend OPcache\n"
    assert pd.extension_list(php_m) == {"core", "calendar", "opcache", "mbstring"}
    assert pd.extension_list("calendar, gd intl") == {"calendar", "gd", "intl"}
    assert pd.extension_list("Core calendar Zend OPcache") == {"core", "calendar", "opcache"}


def test_function_hints() -> None:
    assert pd.function_hint("easter_days") == "calendar"
    assert pd.function_hint("cal_days_in_month") == "calendar"
    assert pd.function_hint("jdtogregorian") == "calendar"
    assert pd.function_hint("imagecreatetruecolor") == "gd"
    assert pd.function_hint("bcadd") == "bcmath"
    assert pd.function_hint("each").startswith("nothing: removed in PHP 8")
    assert pd.function_hint("render_old_menu") == ""


def test_git_ignored_files_are_not_read(tmp_path: Path) -> None:
    src = make_site(tmp_path, {"page.php": "<?php\n", "page copy.php": "<?php\n", "notes.txt": "x\n"})
    (src / "sub").mkdir()
    (src / "sub" / "deep.PHP").write_text("<?php\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("* copy*\n", encoding="utf-8")
    assert pd.php_files(src) == ["page.php", "sub/deep.PHP"]


def test_outside_git_every_php_file_is_read(tmp_path: Path) -> None:
    src = make_site(tmp_path, {"page.php": "<?php\n", "page copy.php": "<?php\n", "notes.txt": "x\n"})
    if subprocess.run(["git", "-C", str(src), "rev-parse"], capture_output=True, check=False).returncode == 0:
        pytest.skip("the temporary folder is inside a git work tree")
    assert pd.php_files(src) == ["page copy.php", "page.php"]


@needs_image
def test_reports_what_the_image_and_the_site_lack(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = make_site(tmp_path, PAGES)
    code, out = run_tool(capsys, src)
    assert code == 1, out
    assert "function easter_days  (2 use(s), first: easter.php:3)" in out
    assert "probably the calendar extension" in out
    assert "class    imagick" in out
    assert "function imagecreatetruecolor" in out
    assert "function render_old_menu" in out and "no known extension" in out
    assert "function each" in out and "removed in PHP 8" in out
    # Defined by PHP or by the site, or not a global function call.
    for name in ("site_helper", "strlen", "mb_strlen", "strtoupper", "local_tool", "cal_days_in_month", "class    page", "datetime", " list "):
        assert name not in out, f"{name} was reported:\n{out}"


@needs_image
def test_the_hosting_decides_where_the_fix_goes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = make_site(tmp_path, {"easter.php": PAGES["easter.php"], "pictures.php": "<?php\n\n$im = new Imagick('a.jpg');\n"})
    code, out = run_tool(capsys, src, "--host-extensions", "Core standard calendar")
    assert code == 1, out
    assert "calendar extension: the hosting has it, add it to container/containerfiles/Dockerfile.php" in out
    assert "imagick extension: the hosting does not have it either" in out
    assert "The image has and the hosting does not:" in out and "mbstring" in out


@needs_image
def test_a_clean_site_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = make_site(tmp_path, {"own.php": PAGES["own.php"], "classes.php": PAGES["classes.php"]})
    code, out = run_tool(capsys, src)
    assert code == 0, out
    assert "OK: every function and class the site uses is defined." in out


def test_a_missing_image_is_a_setup_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    src = make_site(tmp_path, {"own.php": PAGES["own.php"]})
    code = pd.main(["--src", str(src), "--image", "php-deps-no-such-image:0", "--profile", str(src / "none.env")])
    assert code == 2
    assert "no image php-deps-no-such-image:0" in capsys.readouterr().err
