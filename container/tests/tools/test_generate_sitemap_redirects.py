# version 0.1.0
"""generate-sitemap.sh leaves out pages whose URL .htaccess redirects or gones.

A page moved with a 301 often stays on disk; listing its old URL sends
crawlers to a redirect. The script runs on a tmp_path copy of the repo layout.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "tools"

HTACCESS = """RewriteEngine On
RewriteCond %{REQUEST_URI} ^/old\\.php$
RewriteRule ^ %{ENV:SITE_SCHEME}://%{HTTP_HOST}/new/ [R=301,L]
RewriteCond %{REQUEST_URI} ^/moved/(.*)$
RewriteRule ^ %{ENV:SITE_SCHEME}://%{HTTP_HOST}/new/%1 [R=301,L]
RewriteCond %{REQUEST_URI} ^/gone\\.php$
RewriteRule ^ - [R=410,L]
"""

PAGES = ("index.php", "new/index.php", "old.php", "moved/index.php", "moved/page.php", "gone.php", "kept.php")


def run(root: Path, htaccess: str | None) -> tuple[subprocess.CompletedProcess[str], str]:
    tools = root / "container" / "tools"
    tools.mkdir(parents=True)
    for name in ("generate-sitemap.sh", "sitemap-excludes.conf", "htaccess_redirects.py"):
        shutil.copy(TOOLS / name, tools / name)
    src = root / "container" / "src"
    for page in PAGES:
        (src / page).parent.mkdir(parents=True, exist_ok=True)
        (src / page).write_text("<?php\n\necho 'x';\n", encoding="utf-8")
    if htaccess is not None:
        (src / ".htaccess").write_text(htaccess, encoding="utf-8", errors="surrogateescape")
    result = subprocess.run(
        ["bash", str(tools / "generate-sitemap.sh")],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "BASE_URL": "https://example.com"},
        check=False,
    )
    sitemap = (src / "sitemap.xml").read_text(encoding="utf-8") if (src / "sitemap.xml").exists() else ""
    return result, sitemap


def test_redirect_and_status_sources_are_left_out(tmp_path: Path) -> None:
    result, sitemap = run(tmp_path, HTACCESS)
    assert result.returncode == 0, result.stderr
    for kept in ("https://example.com/<", "/new/<", "/kept.php<"):
        assert kept in sitemap.replace("</loc>", "<"), kept
    for dropped in ("/old.php", "/moved/", "/moved/page.php", "/gone.php"):
        assert f"https://example.com{dropped}</loc>" not in sitemap, dropped
    assert "4 of them redirect or status sources" in result.stderr
    assert "skipped /gone.php: .htaccess line 7 (410)" in result.stderr


def test_without_htaccess_every_page_is_listed(tmp_path: Path) -> None:
    result, sitemap = run(tmp_path, None)
    assert result.returncode == 0, result.stderr
    assert sitemap.count("<loc>") == len(PAGES)
    assert "0 of them redirect" in result.stderr


def test_a_broken_filter_keeps_the_old_sitemap(tmp_path: Path) -> None:
    src = tmp_path / "container" / "src"
    src.mkdir(parents=True)
    (src / "sitemap.xml").write_text("<urlset>old</urlset>\n", encoding="utf-8")
    result, sitemap = run(tmp_path, "\udcff")  # not UTF-8: the filter fails
    assert "Traceback" in result.stderr
    assert result.returncode != 0
    assert sitemap == "<urlset>old</urlset>\n"
