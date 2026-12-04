# version 0.1.0
"""Tests for tools/linters/lint_baseline.py: the parsers and the crash check.

The samples are real output of lint-static.sh, lint-php.sh and lint-sh.sh,
shortened.
"""

import sys
from pathlib import Path

LINTERS = Path(__file__).resolve().parent.parent.parent / "tools" / "linters"

sys.path.insert(0, str(LINTERS))

import lint_baseline as lb  # pylint: disable=wrong-import-position,import-error  # noqa: E402

PHPSTAN_TABLE = """
 ------ -----------------------------------------------------------------------
  Line   Armenia/holidays/_holiday_calendar.php
 ------ -----------------------------------------------------------------------
  206    Function create_holiday_block invoked with 11 parameters, 9 required.
         🪪  arguments.count
  210    Function create_holiday_block invoked with 11 parameters, 9 required.
 ------ -----------------------------------------------------------------------

 [ERROR] Found 2 errors
"""

PHPSTAN_CRASH = """
PHPStan process crashed because it reached configured PHP memory limit: 128M
Increase your memory limit in php.ini or run PHPStan with --memory-limit CLI option.
Child process error (exit code 255): PHP Fatal error:  Allowed memory size of 134217728 bytes exhausted

 [ERROR] Found 1 error
"""

ESC = "\x1b"
PSALM_TEXT = f"ERROR: UndefinedThisPropertyAssignment - {ESC}]8;;file:///app/src/.php/SxGeo/SxGeo.php#L74{ESC}\\src/.php/SxGeo/SxGeo.php:74:9{ESC}]8;;{ESC}\\ - Instance property is not defined (see https://psalm.dev/040)\n        $this->b_idx_len   = $info['b_idx_len'];\n\nERROR: TaintedHtml - src/404.php:16:6 - Detected tainted HTML (see https://psalm.dev/245)\n"

PHPCS_FULL = """
FILE: /app/src/a/b.php
----------------------------------------------------------------------
FOUND 2 ERRORS AFFECTING 2 LINES
----------------------------------------------------------------------
  3 | ERROR | [x] Expected 1 blank line
 12 | ERROR | [ ] Method name "x_y" is not in camel caps format
----------------------------------------------------------------------
"""


def judged(tool: str, output: str, code: int = 1) -> lb.Result:
    result = lb.Result(tool, [], output, code)
    lb.judge(result)
    return result


def test_phpstan_table_is_parsed_per_file() -> None:
    result = judged("phpstan", PHPSTAN_TABLE)
    assert not result.failed
    assert result.findings == [
        ("arguments.count", "container/src/Armenia/holidays/_holiday_calendar.php", 206),
        ("phpstan", "container/src/Armenia/holidays/_holiday_calendar.php", 210),
    ]


def test_phpstan_crash_is_failed_not_one_error() -> None:
    result = judged("phpstan", PHPSTAN_CRASH)
    assert result.failed and "memory" in result.failed.lower()
    assert not result.findings


def test_phpstan_count_without_rows_is_failed() -> None:
    assert judged("phpstan", "\n [ERROR] Found 1 error\n").failed


def test_phpstan_clean() -> None:
    result = judged("phpstan", " [OK] No errors\n", 0)
    assert not result.failed and not result.findings


def test_psalm_text_with_links() -> None:
    result = judged("psalm", PSALM_TEXT)
    assert result.findings == [
        ("UndefinedThisPropertyAssignment", "container/src/.php/SxGeo/SxGeo.php", 74),
        ("TaintedHtml", "container/src/404.php", 16),
    ]


def test_psalm_without_end_line_is_failed() -> None:
    assert judged("psalm", "Scanning files...\n").failed
    assert not judged("psalm", "No errors found!\n", 0).failed


def test_phpcs_full_report() -> None:
    result = judged("phpcs", PHPCS_FULL)
    assert result.findings == [("error", "container/src/a/b.php", 3), ("error", "container/src/a/b.php", 12)]


def test_php_l_summary() -> None:
    text = "PHP Parse error:  syntax error in /var/www/html/x/y.php on line 4\nlinted: 10, failures: 1\n"
    assert judged("php-l", text).findings == [("syntax", "container/src/x/y.php", 4)]
    assert judged("php-l", "something else\n").failed
    assert not judged("php-l", "linted: 10, failures: 0\nOK\n", 0).findings


def test_shellcheck() -> None:
    text = "In container/tools/a.sh line 7:\nfoo $x\n    ^-- SC2086\n"
    assert judged("sh", text).findings == [("shellcheck", "container/tools/a.sh", 7)]


def test_report_groups_by_folder() -> None:
    result = judged("phpstan", PHPSTAN_TABLE)
    text = "\n".join(lb.report([result, judged("psalm", "No errors found!\n", 0)], 2))
    assert "container/src/Armenia/holidays" in text
    assert "clean" in text
