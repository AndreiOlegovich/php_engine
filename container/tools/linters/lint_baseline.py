#!/usr/bin/env python3
# version 0.1.0
"""Run every linter over the whole site once: the baseline of a lint cleanup.

Step 1 of the site-lint-cleanup skill. One command instead of six, with the
checks a first count needs, so the count can be trusted:

1. The static-analysis configs exist: container/phpstan.neon and
   container/psalm.xml are generated (generate-phpstan-scan.sh,
   generate-psalm-config.sh) when missing. Without them PHPStan and Psalm
   report thousands of functions and variables that the site's includes do
   define: a count without them is not a count.
2. Each tool ran to its end. A tool that crashed (out of memory, a fatal
   error, a child process killed) prints something like "Found 1 error";
   here it is reported as FAILED with the reason, never as a number.
3. The findings are grouped by file and by folder, so the work can be split
   into tasks that touch disjoint files (two workers on one file conflict).

Usage (from anywhere in the checkout):
  python3 container/tools/linters/lint_baseline.py [--tool NAME ...] [--out DIR]

  --tool NAME   php-l, phpcs, phpstan, psalm, js, sh (repeatable; default all)
  --out DIR     where to write the reports (default:
                container/reports/lint-baseline/<date-time>/)
  --depth N     folder depth of the grouping (default 2: src/Finland/holidays)

Writes, in the report folder:
  <tool>.txt      the tool's full output
  findings.tsv    tool, kind, file, line: one row per finding
  summary.txt     what this script printed

Exit: 0 every tool ran and found nothing, 1 findings or a FAILED tool,
2 bad arguments.
"""

from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

CONTAINER = Path(__file__).resolve().parents[2]
LINTERS = CONTAINER / "tools" / "linters"
TOOLS = ("php-l", "phpcs", "phpstan", "psalm", "js", "sh")

ANSI = re.compile(r"\x1b\]8;;[^\x1b]*\x1b\\|\x1b\[[0-9;]*[A-Za-z]")
# Output that means the tool did not finish its run, whatever count it printed.
CRASH = re.compile(
    r"reached configured PHP memory limit|Allowed memory size|Out of memory|Child process error|Internal error|"
    r"PHP Fatal error|Uncaught [A-Z]\w+|Segmentation fault|Killed\b|"
    r"Cannot connect to the Docker daemon|No such image|unable to find image",
    re.IGNORECASE,
)


@dataclass
class Result:
    tool: str
    command: list[str]
    output: str = ""
    code: int = 0
    findings: list[tuple[str, str, int]] = field(default_factory=list)  # kind, file, line
    failed: str = ""


def clean(text: str) -> str:
    return ANSI.sub("", text)


def rel(path: str) -> str:
    """A path as the repository sees it: container/src/..."""
    path = path.strip()
    for prefix in ("/app/", "/var/www/html/"):
        if path.startswith(prefix):
            path = ("src/" + path[len(prefix) :]) if prefix == "/var/www/html/" else path[len(prefix) :]
    if path.startswith("src/"):
        return "container/" + path
    return path


def parse_phpstan(text: str) -> list[tuple[str, str, int]]:
    """The table format: a "Line  <file>" header, then "  <line>  <message>" rows."""
    found: list[tuple[str, str, int]] = []
    current = ""
    for line in text.splitlines():
        head = re.match(r"^\s*Line\s+(\S+\.php)\s*$", line)
        if head:
            current = head.group(1)
            current = rel(current if current.startswith(("/", "src/")) else "src/" + current)
            continue
        row = re.match(r"^\s+(\d+)\s{2,}\S", line)
        if row and current:
            found.append(("phpstan", current, int(row.group(1))))
            continue
        ident = re.match(r"^\s+\S*\s*([a-z][A-Za-z]*\.[A-Za-z.]+)\s*$", line)
        if ident and found and found[-1][0] == "phpstan" and found[-1][1] == current:
            found[-1] = (ident.group(1), found[-1][1], found[-1][2])
        raw = re.match(r"^(/app/\S+\.php):(\d+):", line)
        if raw:
            found.append(("phpstan", rel(raw.group(1)), int(raw.group(2))))
    return found


def parse_psalm(text: str) -> list[tuple[str, str, int]]:
    found = []
    for match in re.finditer(r"^ERROR: (\w+) - (\S+?\.php):(\d+):\d+", text, re.MULTILINE):
        found.append((match.group(1), rel(match.group(2)), int(match.group(3))))
    for match in re.finditer(r"^(/app/\S+\.php):(\d+):\d+:error - (\w+)", text, re.MULTILINE):
        found.append((match.group(3), rel(match.group(1)), int(match.group(2))))
    return found


def parse_phpcs(text: str) -> list[tuple[str, str, int]]:
    found = []
    current = ""
    for line in text.splitlines():
        head = re.match(r"^FILE: (\S+)", line)
        if head:
            current = rel(head.group(1))
            continue
        row = re.match(r"^\s*(\d+)\s*\|\s*(ERROR|WARNING)\s*\|", line)
        if row and current:
            found.append((row.group(2).lower(), current, int(row.group(1))))
    return found


def parse_php_l(text: str) -> list[tuple[str, str, int]]:
    found = []
    for match in re.finditer(r"(?:Parse|Fatal) error:.*? in (\S+\.php) on line (\d+)", text):
        found.append(("syntax", rel(match.group(1)), int(match.group(2))))
    return found


def parse_js(text: str) -> list[tuple[str, str, int]]:
    found = []
    for match in re.finditer(r"^(\S+\.js):(\d+)\s*$", text, re.MULTILINE):
        found.append(("syntax", rel(match.group(1)), int(match.group(2))))
    return found


def parse_sh(text: str) -> list[tuple[str, str, int]]:
    found = []
    for match in re.finditer(r"^In (\S+) line (\d+):", text, re.MULTILINE):
        found.append(("shellcheck", match.group(1), int(match.group(2))))
    return found


def judge(result: Result) -> None:
    """Fill result.findings, or result.failed when the run did not finish."""
    text = clean(result.output)
    crash = CRASH.search(text)
    if crash:
        start = text.rfind("\n", 0, crash.start()) + 1
        end = text.find("\n", crash.end())
        line = text[start : end if end != -1 else len(text)].strip()[:200]
        near = text[max(0, crash.start() - 300) : crash.end() + 300].lower()
        hint = " (out of memory: raise PHPSTAN_MEMORY_LIMIT, or give Docker more memory)" if "memory" in near else ""
        result.failed = f"the tool did not finish: {line}{hint}"
        return
    tool = result.tool
    if tool == "phpstan":
        result.findings = parse_phpstan(text)
        total = re.search(r"Found (\d+) error", text)
        if not result.findings and not re.search(r"\[OK\] No errors", text):
            result.failed = "no '[OK] No errors' and no findings: read phpstan.txt" if not total else f"it says Found {total.group(1)} error(s) but lists none: a crash, read phpstan.txt"
    elif tool == "psalm":
        result.findings = parse_psalm(text)
        if not result.findings and "No errors found" not in text:
            result.failed = "no 'No errors found!' and no findings: read psalm.txt"
    elif tool == "phpcs":
        result.findings = parse_phpcs(text)
        if not result.findings and result.code not in (0,):
            result.failed = f"exit {result.code} without findings: read phpcs.txt"
    elif tool in ("php-l", "js"):
        result.findings = parse_php_l(text) if tool == "php-l" else parse_js(text)
        summary = re.search(r"linted: (\d+), failures: (\d+)", text)
        if not summary:
            result.failed = "no 'linted: N, failures: M' line: read the output"
        elif int(summary.group(2)) and not result.findings:
            result.findings = [("syntax", "(see output)", 0)] * int(summary.group(2))
    elif tool == "sh":
        result.findings = parse_sh(text)
        if result.code and not result.findings:
            result.failed = f"exit {result.code} without findings: read sh.txt"


def ensure_configs(log: list[str]) -> None:
    for config, generator in (("phpstan.neon", "generate-phpstan-scan.sh"), ("psalm.xml", "generate-psalm-config.sh")):
        if not (CONTAINER / config).is_file():
            run = subprocess.run([str(CONTAINER / "tools" / generator)], cwd=CONTAINER, capture_output=True, text=True, check=False)
            state = "written" if run.returncode == 0 and (CONTAINER / config).is_file() else f"FAILED ({run.stderr.strip()[-200:]})"
            log.append(f"config: container/{config} was missing; {generator}: {state}")
        else:
            log.append(f"config: container/{config} exists (rerun {generator} after adding include folders)")


def commands() -> dict[str, list[str]]:
    static = str(LINTERS / "lint-static.sh")
    return {
        "php-l": [str(LINTERS / "lint-php.sh"), "--all"],
        "phpcs": [static, "--tool", "phpcs", "--all"],
        "phpstan": [static, "--tool", "phpstan", "--all"],
        "psalm": [static, "--tool", "psalm", "--all"],
        "js": [str(LINTERS / "lint-js.sh"), "--all"],
        "sh": [str(LINTERS / "lint-sh.sh"), "--all"],
    }


def folder(path: str, depth: int) -> str:
    parts = path.split("/")
    start = 2 if path.startswith("container/src/") else 0
    return "/".join(parts[: start + depth]) if len(parts) > start + depth else "/".join(parts[:-1]) or path


def report(results: list[Result], depth: int) -> list[str]:
    lines = ["", f"{'tool':<9} {'findings':>9} {'files':>6}  state"]
    for result in results:
        files = {f for _, f, _ in result.findings}
        state = f"FAILED: {result.failed}" if result.failed else ("clean" if not result.findings else "findings")
        count = "-" if result.failed else str(len(result.findings))
        lines.append(f"{result.tool:<9} {count:>9} {len(files) if not result.failed else '-':>6}  {state}")
    for result in results:
        if result.failed or not result.findings:
            continue
        kinds = Counter(kind for kind, _, _ in result.findings)
        lines.append(f"\n{result.tool}: by kind: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common(8)))
        by_folder: dict[str, set[str]] = defaultdict(set)
        per_folder: Counter[str] = Counter()
        for _, path, _ in result.findings:
            by_folder[folder(path, depth)].add(path)
            per_folder[folder(path, depth)] += 1
        lines.append(f"{result.tool}: by folder (findings, files), the units to split into tasks:")
        for name, n in per_folder.most_common(15):
            lines.append(f"  {n:>6} {len(by_folder[name]):>5}  {name}")
        if len(per_folder) > 15:
            lines.append(f"  ... {len(per_folder) - 15} more folders in findings.tsv")
    if any(r.failed for r in results):
        lines.append("\nA FAILED tool gave no count: fix the cause (memory, image, config) before you plan the work.")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lint_baseline.py", description=__doc__.split("\n", 1)[0], allow_abbrev=False)
    parser.add_argument("--tool", action="append", choices=TOOLS, help="run only this tool (repeatable)")
    parser.add_argument("--out", type=Path, help="report folder")
    parser.add_argument("--depth", type=int, default=2, help="folder depth of the grouping (default 2)")
    args = parser.parse_args(argv)
    tools = args.tool or list(TOOLS)
    out = args.out or CONTAINER / "reports" / "lint-baseline" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    if {"phpstan", "psalm"} & set(tools):
        ensure_configs(log)
    for line in log:
        print(line, flush=True)
    results = []
    for tool in tools:
        command = commands()[tool]
        print(f"running {tool}: {' '.join(Path(c).name if i == 0 else c for i, c in enumerate(command))} ...", flush=True)
        run = subprocess.run(command, cwd=CONTAINER, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
        result = Result(tool, command, run.stdout + run.stderr, run.returncode)
        judge(result)
        (out / f"{tool}.txt").write_text(result.output, encoding="utf-8")
        results.append(result)
    with (out / "findings.tsv").open("w", encoding="utf-8") as tsv:
        tsv.write("tool\tkind\tfile\tline\n")
        for result in results:
            for kind, path, row in result.findings:
                tsv.write(f"{result.tool}\t{kind}\t{path}\t{row}\n")
    lines = report(results, args.depth)
    lines.append(f"\nreports: {out}")
    print("\n".join(lines))
    (out / "summary.txt").write_text("\n".join(log + lines) + "\n", encoding="utf-8")
    return 0 if all(not r.failed and not r.findings for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
