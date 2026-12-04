# version 0.1.0
"""Tests for the PHPStan and Psalm configs and how lint-static runs both tools.

Regression: on an imported site of 2,851 PHP files, lint-static.sh ran PHPStan
with PHP's default memory limit (128M); the workers died and PHPStan printed
"Found 1 error", which read like one finding. Without configs, both tools
reported tens of thousands of findings about the includes: unknown functions
of included files, and page variables that an included file sets.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

CONTAINER = Path(__file__).resolve().parents[2]
TOOLS = CONTAINER / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "linters"))

import onboard as ob  # noqa: E402  pylint: disable=wrong-import-position,import-error
from lint_static_with_py import runners  # noqa: E402  pylint: disable=wrong-import-position,import-error
from lint_static_with_py.config import Config  # noqa: E402  pylint: disable=wrong-import-position,import-error

IMAGE = "php:8.5-cli"
TOOL_CACHE = Path(os.environ.get("PHP_ENGINE_STATIC_TOOL_CACHE", str(Path.home() / ".cache" / "php_engine-tools")))
GENERATORS = ("generate-phpstan-scan.sh", "generate-psalm-config.sh")

# A site in the old style: a helper function in a hidden folder, a page that
# includes it and a file that sets a variable, and one real bug.
SITE = {
    "src/.php/helpers.php": "<?php\n\nfunction site_img($src)\n{\n    return '<img src=\"' . $src . '\">';\n}\n",
    "src/.php/vars.php": "<?php\n\n$page_lang = 'en';\n",
    "src/page.php": ("<?php\n\nrequire_once $_SERVER['DOCUMENT_ROOT'] . '/.php/helpers.php';\ninclude $_SERVER['DOCUMENT_ROOT'] . '/.php/vars.php';\n\necho site_img('/a.jpg') . $page_lang;\n\nfunction broken_block()\n{\n    return $never_set;\n}\n"),
    "src/.css/site.css": "p { margin: 0; }\n",
}


def make_container(root: Path) -> Path:
    """A container/ with the two generators and the site above."""
    container = root / "container"
    (container / "tools").mkdir(parents=True)
    for name in GENERATORS:
        shutil.copy2(TOOLS / name, container / "tools" / name)
    for rel, text in SITE.items():
        path = container / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return container


def generate(container: Path) -> None:
    for name in GENERATORS:
        subprocess.run([str(container / "tools" / name)], check=True, capture_output=True, text=True)


def test_generators_write_both_configs(tmp_path: Path) -> None:
    container = make_container(tmp_path)
    generate(container)
    neon = (container / "phpstan.neon").read_text(encoding="utf-8")
    assert "checkMaybeUndefinedVariables: false" in neon
    assert '- "src"' in neon and '- "src/.php"' in neon
    assert "src/.css" not in neon, "a hidden folder without PHP is not scanned"
    root = ET.parse(container / "psalm.xml").getroot()
    assert root.get("allFunctionsGlobal") == "true"
    assert root.get("allConstantsGlobal") == "true"
    assert root.get("findUnusedCode") == "false"
    ns = {"p": "https://getpsalm.org/schema/config"}
    assert root.find("p:projectFiles/p:directory", ns).get("name") == "src"  # type: ignore[union-attr]
    assert root.find("p:issueHandlers/p:UndefinedGlobalVariable", ns).get("errorLevel") == "suppress"  # type: ignore[union-attr]
    assert sorted(p.name for p in container.iterdir() if p.is_file()) == ["phpstan.neon", "psalm.xml"], "no temp file is left"


def fake_docker(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """PATH with a docker that logs its arguments, and a tool cache with empty phars."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    docker = bin_dir / "docker"
    docker.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexit 0\n', encoding="utf-8")
    docker.chmod(0o755)
    cache = tmp_path / "cache"
    cache.mkdir()
    for phar in ("phpstan.phar", "psalm.phar"):
        (cache / phar).write_text("", encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "PHP_ENGINE_STATIC_TOOL_CACHE": str(cache)}
    env.pop("PHPSTAN_MEMORY_LIMIT", None)
    return env, log


def run_lint_static(env: dict[str, str], tool: str, src_file: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(TOOLS / "linters" / "lint-static.sh"), "--tool", tool, "--files", src_file],
        cwd=CONTAINER,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def analyse_line(log: Path, phar: str) -> str:
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if phar in line and "--version" not in line]
    assert len(lines) == 1, lines
    return lines[0]


def any_php_file() -> str:
    page = next((CONTAINER / "src").glob("*.php"))
    return f"src/{page.name}"


def test_lint_static_sh_gives_phpstan_2g_by_default(tmp_path: Path) -> None:
    env, log = fake_docker(tmp_path)
    proc = run_lint_static(env, "phpstan", any_php_file())
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "--memory-limit=2G" in analyse_line(log, "phpstan.phar")
    if not (CONTAINER / "phpstan.neon").is_file():
        assert "generate-phpstan-scan.sh" in proc.stderr


def test_lint_static_sh_takes_the_memory_limit_from_the_environment(tmp_path: Path) -> None:
    env, log = fake_docker(tmp_path)
    proc = run_lint_static({**env, "PHPSTAN_MEMORY_LIMIT": "512M"}, "phpstan", any_php_file())
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "--memory-limit=512M" in analyse_line(log, "phpstan.phar")


def test_lint_static_sh_uses_the_project_psalm_xml_when_there_is_one(tmp_path: Path) -> None:
    env, log = fake_docker(tmp_path)
    proc = run_lint_static(env, "psalm", any_php_file())
    assert proc.returncode == 0, proc.stdout + proc.stderr
    line = analyse_line(log, "psalm.phar")
    if (CONTAINER / "psalm.xml").is_file():
        assert "--config=/app/psalm.xml" in line
    else:
        assert "--config=/psalmcfg/psalm.xml" in line
        assert "generate-psalm-config.sh" in proc.stderr


def test_python_twin_passes_the_same_memory_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def record(_cfg: object, _phar: str, args: list[str], *_a: object, **_k: object) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(runners, "docker_php_run", record)
    cfg = Config(app_root=str(tmp_path))
    monkeypatch.delenv("PHPSTAN_MEMORY_LIMIT", raising=False)
    assert runners.run_phpstan(cfg, ["src/a.php"]) == 0
    monkeypatch.setenv("PHPSTAN_MEMORY_LIMIT", "1G")
    assert runners.run_phpstan(cfg, ["src/a.php"]) == 0
    assert "--memory-limit=2G" in seen[0] and "--memory-limit=1G" in seen[1]


def test_onboard_writes_only_the_missing_configs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = ob.Project(tmp_path)
    (tmp_path / "container").mkdir()
    calls: list[list[str]] = []

    def record(_self: object, command: list[str], **_: object) -> int:
        calls.append(command)
        return 0

    monkeypatch.setattr(ob.Runner, "run", record)
    assert ob.step_static_configs(project, ob.Runner(project)) == 0
    assert calls == [["tools/generate-phpstan-scan.sh"], ["tools/generate-psalm-config.sh"]]
    (tmp_path / "container" / "phpstan.neon").write_text("", encoding="utf-8")
    calls.clear()
    assert ob.step_static_configs(project, ob.Runner(project)) == 0
    assert calls == [["tools/generate-psalm-config.sh"]]


needs_tools = pytest.mark.skipif(
    shutil.which("docker") is None or subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False).returncode != 0 or not all((TOOL_CACHE / phar).is_file() for phar in ("phpstan.phar", "psalm.phar")),
    reason=f"docker, the image {IMAGE} and phpstan.phar and psalm.phar in {TOOL_CACHE} are needed (run lint-static.sh once)",
)


def run_tool(container: Path, *command: str) -> str:
    proc = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-v", f"{container}:/app", "-w", "/app", "-v", f"{TOOL_CACHE}:/tools:ro", IMAGE, "php", *command],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout + proc.stderr


@needs_tools
def test_phpstan_with_the_config_reports_only_the_real_bug(tmp_path: Path) -> None:
    container = make_container(tmp_path)
    generate(container)
    out = run_tool(container, "/tools/phpstan.phar", "analyse", "--no-progress", "--memory-limit=2G", "--level=1", "--error-format=raw", "src")
    assert "site_img not found" not in out
    assert "might not be defined" not in out
    assert "$never_set" in out, out


@needs_tools
def test_psalm_with_the_config_reports_only_the_real_bug(tmp_path: Path) -> None:
    container = make_container(tmp_path)
    generate(container)
    out = run_tool(container, "/tools/psalm.phar", "--no-cache", "--no-progress", "--output-format=text", "--config=/app/psalm.xml")
    assert "UndefinedFunction" not in out, out
    assert "UndefinedGlobalVariable" not in out, out
    assert "UndefinedVariable" in out and "$never_set" in out, out
