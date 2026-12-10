# version 0.1.0
"""Tests for tools/htaccess_convert_redirects.py: Redirect lines become mod_rewrite pairs."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))

import htaccess_convert_redirects as conv  # pylint: disable=wrong-import-position,import-error  # noqa: E402
import htaccess_redirects as hr  # pylint: disable=wrong-import-position,import-error  # noqa: E402

OLD = """RewriteEngine On
RewriteCond %{HTTP:X-Forwarded-Proto} !https
RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [R=301,L]

# moves
Redirect 301 /old/page.php /new/page/
Redirect 301 /blog/ /articles/
Redirect 301 /docs /manual
Redirect 301 /shop.php https://shop.example.com/
Redirect permanent /about.php /team/
Redirect temp /sale.php /offers/
Redirect 301 /old/page.php /elsewhere/
Redirect 301 /same.php /same.php
"""


def converted(text: str = OLD) -> tuple[str, list[str]]:
    out, notes = conv.convert(text.splitlines())
    return "\n".join(out) + "\n", notes


def test_no_redirect_line_is_left() -> None:
    text, _ = converted()
    assert "Redirect " not in text.replace("RewriteRule", "")
    assert "# moves" in text and "RewriteCond %{HTTP:X-Forwarded-Proto} !https" in text


def test_the_scheme_is_set_once_right_after_rewrite_engine_on() -> None:
    lines = converted()[0].splitlines()
    assert lines[0] == "RewriteEngine On"
    assert lines[1:7] == conv.SCHEME_BLOCK
    assert converted(converted()[0])[0].count("E=SITE_SCHEME:https") == 1


def test_a_file_without_rewrite_engine_gets_one() -> None:
    lines = converted("Redirect 301 /a.php /b.php\n")[0].splitlines()
    assert lines[0] == "RewriteEngine On" and "E=SITE_SCHEME:https" in lines[6]


@pytest.mark.parametrize(
    ("line", "cond", "rule"),
    [
        ("Redirect 301 /old/page.php /new/page/", r"^/old/page\.php$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/new/page/ [R=301,L]"),
        ("Redirect 301 /blog/ /articles/", "^/blog/(.*)$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/articles/%1 [R=301,L]"),
        ("Redirect 301 /docs /manual", "^/docs(/.*)?$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/manual%1 [R=301,L]"),
        ("Redirect 301 /shop.php https://shop.example.com/", r"^/shop\.php$", "https://shop.example.com/ [R=301,L]"),
        ("Redirect permanent /about.php /team/", r"^/about\.php$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/team/ [R=301,L]"),
        ("Redirect temp /sale.php /offers/", r"^/sale\.php$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/offers/ [R=302,L]"),
        ("Redirect /sale.php /offers/", r"^/sale\.php$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/offers/ [R=302,L]"),
        ("Redirect seeother /form.php /done/", r"^/form\.php$", "%{ENV:SITE_SCHEME}://%{HTTP_HOST}/done/ [R=303,L]"),
        ("Redirect gone /old/", "^/old/(.*)$", "- [R=410,L]"),
        ("Redirect 404 /private.php", r"^/private\.php$", "- [R=404,L]"),
        ("Redirect 301 /x.php HTTPS://example.com/", r"^/x\.php$", "HTTPS://example.com/ [R=301,L]"),
    ],
)
def test_each_form_becomes_its_pair(line: str, cond: str, rule: str) -> None:
    lines = converted(f"RewriteEngine On\n{line}\n")[0].splitlines()
    assert lines[-2:] == [f"RewriteCond %{{REQUEST_URI}} {cond}", f"RewriteRule ^ {rule}"]


def test_repeated_and_self_sources_are_dropped_and_named() -> None:
    text, notes = converted()
    assert "/elsewhere/" not in text and "/same.php" not in text
    assert notes == ["dropped: line 12: /old/page.php repeats, never fired", "dropped: line 13: /same.php points to itself"]


@pytest.mark.parametrize("line", ["Redirect 301 /a.php", "Redirect gone /a.php /b.php"])
def test_a_status_that_does_not_fit_the_target_is_kept_and_named(line: str) -> None:
    text, notes = converted(f"RewriteEngine On\n{line}\n")
    assert line in text and notes == [f"kept: line 2: status {'301' if '301' in line else '410'} does not fit the target"]


def final(rules: list[hr.Rule], path: str, alias: bool) -> tuple[str, int]:
    """The address the first matching redirect sends path to, and its status."""
    rule = next(rule for rule in rules if rule.is_redirect and rule.matches(path))
    match = re.search(rule.pattern, path)
    rest = (match.group(1) or "") if match and match.groups() else ""
    target = rule.target or ""
    return (target + rest if alias else target.replace("%1", rest)), rule.status


@pytest.mark.parametrize(
    "path",
    ["/old/page.php", "/blog/", "/blog/2024/post.php", "/docs", "/docs/install", "/about.php", "/sale.php", "/shop.php"],
)
def test_every_old_url_keeps_its_final_target_and_status(path: str) -> None:
    """mod_alias appends the rest of the path itself; a pair carries it as %1."""
    assert final(hr.parse(converted()[0]), path, alias=False) == final(hr.parse(OLD), path, alias=True)


def test_a_file_source_no_longer_takes_extra_path() -> None:
    assert any(rule.matches("/old/page.php/extra") for rule in hr.parse(OLD))
    assert not any(rule.matches("/old/page.php/extra") for rule in hr.parse(converted()[0]) if rule.is_redirect)


def test_the_cli_prints_the_file_and_names_drops_on_stderr(tmp_path: Path) -> None:
    htaccess = tmp_path / ".htaccess"
    htaccess.write_text(OLD, encoding="utf-8")
    result = subprocess.run([sys.executable, str(TOOLS / "htaccess_convert_redirects.py"), str(htaccess)], capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert result.stdout == converted()[0]
    assert "dropped: line 12: /old/page.php repeats, never fired" in result.stderr
    usage = subprocess.run([sys.executable, str(TOOLS / "htaccess_convert_redirects.py")], capture_output=True, text=True, check=False)
    assert usage.returncode == 2
