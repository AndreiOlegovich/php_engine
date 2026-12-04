# lint-static.sh — Manual

Static analysis and code style for PHP, run from `container/`:

```bash
./tools/linters/lint-static.sh --files example/.php/Helper.php
```

Companion to `lint-php.sh` (which only checks syntax via `php -l`):
`lint-static.sh` finds real bugs — undefined variables/functions/properties,
wrong types, dead code — plus style violations.

## Tools (installed as one-off Docker images, nothing on the host)

| Tool | What it finds | Version (2026-11) |
|---|---|---|
| `phpstan` (default) | bugs: unknown symbols, bad types, dead code | 2.3.7 |
| `psalm` | bugs, second opinion (missing types, unused code) | 7.18.0 |
| `phpcs` | style (`--standard`, default `PSR12`) | 4.0.4 |

The first run downloads the latest release of each tool, so a new machine
may get a newer one than the table; every run prints the version it uses
(`runtime:` and the lines after it).

How it runs: tools ship as versioned PHARs, cached in
`~/.cache/php_engine-tools/` (outside the repo, never deployed), executed under
the `php:8.5-cli` image. First run downloads missing pieces automatically;
later runs work offline.

## The PHPStan and Psalm configs

A site without Composer loads its functions and classes with `include` and
`require_once`. Neither tool follows those, so without a config almost every
finding is about the includes, not the code. Two generators write the
configs into `container/`, and `onboard.py` runs both before the first
commit:

| File | Written by | What it sets |
|---|---|---|
| `phpstan.neon` | `./tools/generate-phpstan-scan.sh` | `scanDirectories`: `src` plus each hidden folder with PHP (a folder walk skips dot-folders); `checkMaybeUndefinedVariables: false` |
| `psalm.xml` | `./tools/generate-psalm-config.sh` | `allFunctionsGlobal="true"` and `allConstantsGlobal="true"` (functions and `define()` constants of included files); `UndefinedGlobalVariable` suppressed; `findUnusedCode="false"` (it would report each variable an included file sets as `UnusedVariable`) |

Both turn off the same thing: a page uses a variable an included file set,
and the tool reports it as undefined. A variable that is not set inside a
function, such as a page variable read in a function without `global`, is
still reported (PHPStan "Undefined variable", Psalm `UndefinedVariable`):
that one is null at runtime. Rerun
`generate-phpstan-scan.sh` after adding or removing a hidden folder with PHP;
a listed folder that is gone stops PHPStan.

Without the file, `lint-static.sh` prints a `NOTE:` and goes on: PHPStan
with no config, Psalm with a minimal one generated per run.

What the configs changed on an imported site of 2,851 PHP files, at level 1:

| | no config | with the config |
|---|---|---|
| PHPStan | 14,248 (9,408 "might not be defined", about 4,500 unknown functions and classes) | about 700: missing include files, wrong calls |
| Psalm | 22,596 (9,001 unused variables, 6,204 undefined globals, 4,421 unknown functions) | about 2,700: dynamic properties, missing include files, wrong calls, tainted output |

### Memory

PHPStan runs with `--memory-limit=2G`; set `PHPSTAN_MEMORY_LIMIT` for
another value. With PHP's default of 128M its workers die on a large site,
and PHPStan reports the crash as `Found 1 error` ("Child process error ...
reached configured PHP memory limit"), which reads like one finding.

Shared `phpcs` config lives in `container/phpcs.xml` (used by default as
`--standard`): PSR-12 plus `<exclude-pattern>` entries. Excluded files are
echoed before every `phpcs`/`phpcbf` run. `BasePage.php`/`ArticlePage.php`
are excluded there (their `Page.php` byte-parity is load-bearing); opt back
in per run with `--fix-page` (uses a stripped temp copy of the ruleset).

## The baseline of a whole site

`python3 container/tools/linters/lint_baseline.py` runs every linter (php -l,
phpcs, PHPStan, Psalm, the JS check, shellcheck) over the whole site once.
It writes the PHPStan and Psalm configs above when they are missing, and it
reports a tool that did not finish (out of memory, a fatal error, no Docker
image) as FAILED with the line that says why, never as "Found 1 error". The
findings go to `container/reports/lint-baseline/<date-time>/findings.tsv`,
grouped in the summary by kind and by folder, so a cleanup can be split into
tasks that do not share files. The workflow around it: the
`site-lint-cleanup` skill.

## Usage

```bash
# Single tool (default), one file
./tools/linters/lint-static.sh --files example/.php/Helper.php
```

Progress dots print by default on long runs; `-v` adds per-file detail,
and each tool reports elapsed time (`(phpcs took 12s)`).

# Several tools at once (comma or repeatable)
./tools/linters/lint-static.sh --tool phpstan,psalm,phpcs --files example/.php/

# Only your staged changes / tracked files
./tools/linters/lint-static.sh --tool psalm --staged
./tools/linters/lint-static.sh --committed

# Whole tree (default when no selection is given)
./tools/linters/lint-static.sh --all

# PHPStan strictness 0-9 (default 1). Start low on legacy code.
./tools/linters/lint-static.sh --tool phpstan --level 2 --files example/.php/

# Other style standard
./tools/linters/lint-static.sh --tool phpcs --standard PSR2 --files ...
```

Selection flags (`--files`, positional paths, `--staged`, `--committed`,
`--all`, `--src`) behave like `lint-php.sh`. Read-only runs never modify
code; only `--fix` writes files (and it needs an explicit scope, see below).

## Reports

```bash
./tools/linters/lint-static.sh --tool phpstan --files example/.php/ --report reports/phpstan-example
```

- Saves the full terminal output to a `.txt` report (`.txt` is appended
  when missing; an existing file is overwritten).
- Terminal output is unchanged; the report additionally starts with the
  report path and a UTC timestamp.
- Exit code still reflects the tools' result (see below), not the report.

## Exit codes

- `0` — every selected tool clean (also prints `OK: ... clean.`).
- `1` — at least one tool reported findings (`DONE: findings above.`).
- `2` — usage/setup error (bad flag, missing dir, failed download).

## Auto-fixing style (`phpcs` → `phpcbf`)

`phpcs` only reports. To actually fix, run the same selection with `--fix`:

```bash
./tools/linters/lint-static.sh --tool phpcs --fix --files example/.php/
```

- Runs `phpcbf` (fetched automatically, same cache) instead of `phpcs`.
- Fixes the `[x]` violations **in place**: trailing whitespace, spacing
  around `.`/`=`/`==`, `TRUE`→`true`, EOF newline, `?>` removal.
- `[ ]` violations are never auto-fixed (e.g. `snake_case` method names —
  renaming would break every caller).
- `--fix` refuses to run without `--tool phpcs`.
- `--fix` needs an explicit scope: paths/`--files`, `--staged`,
  `--committed`, non-default `--src`, or `--all`. A bare
  `./tools/linters/lint-static.sh --tool phpcs --fix` (whole-tree default) is
  refused — pass `--all` to fix everything:
  `./tools/linters/lint-static.sh --tool phpcs --fix --all`.
- `BasePage.php`/`ArticlePage.php` are **excluded from every `--fix` run**
  (their `Page.php` byte-parity is load-bearing) — the skip is echoed each
  time. Opt in explicitly per run:
  `./tools/linters/lint-static.sh --tool phpcs --fix --fix-page --files ...`
- Always review afterwards with `git diff` before deploying.

Do **not** run `--fix` on `BasePage.php`/`ArticlePage.php`: their method
bodies are byte-identical to `Page.php` on purpose, and reformatting would
destroy that equivalence. Same caution for any file whose exact bytes
matter — fix new code going forward, leave legacy formatting alone unless
you are ready to review (and deploy) large diffs.

## Reading output on this codebase

Expect findings on legacy files — that is normal, not a reason to fix
everything at once:

- `phpstan` level 1 flags dynamic properties (`Access to an undefined
  property X::$y` — classes assign `$this->...` without declaring them;
  PHP 8.2 deprecates this). Unknown functions and classes mean
  `phpstan.neon` is missing or stale: rerun `generate-phpstan-scan.sh`.
- `psalm` additionally wants return types everywhere (`MissingReturnType`).
- `phpcs` `PSR12` disagrees with the historical style (closing `?>` tags,
  snake_case methods, long lines) — treat as advisory unless you adopt
  the standard.

Practical loop: narrow scope (`--files` / `--staged`), fix new code first,
raise `--level` only when level N is quiet.

## Updating / configuring

- Update a tool: delete its `.phar` from `~/.cache/php_engine-tools/`; the next
  run re-downloads latest. Check versions any time:
  `docker run --rm -v ~/.cache/php_engine-tools:/tools:ro php:8.5-cli php /tools/phpstan.phar --version`
- Different PHP runtime: `PHP_ENGINE_STATIC_PHP_IMAGE=php:8.4-cli ./tools/linters/lint-static.sh ...`
- Different PHAR cache dir: `PHP_ENGINE_STATIC_TOOL_CACHE=/path ./tools/linters/lint-static.sh ...`
