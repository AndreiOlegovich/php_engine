# container/tests — ported test suite

Pytest suite for the tools in `container/tools/`. Run it from `container/`
through the uv-managed venv:

```bash
./tools/run-tests-venv.sh                 # whole suite
./tools/run-tests-venv.sh -- tests/linters -q
./tools/run-tests-venv.sh -- tests/tools -q
```

`run-tests-venv.sh` creates `container/.venv` with `uv`, installs the versions
in `uv.lock` (the test deps and the dev tools ruff, mypy and pylint) and
recreates the venv when it was built for another Python minor. Only `uv` and
Python 3.14 are needed on the host.

## Static checks (no server needed)

| File | Asserts |
|---|---|
| `test_html_code_corruption.py` | no reflow damage under `src/`: broken HTML attributes, dot-broken code lines, `&gt;` inside tags |
| `test_content_loaded_markers.py` | the `--tag` names of the content test come from `SITE_TAG_MARKERS` only; a broken entry is left out |
| `test_python_version_consistency.py` | pyproject, lockfile, Docker image, pre-commit and venvs all agree on Python 3.14 |
| `tools/test_container_names.py` | every container a tool starts is named `<project>-<purpose>-...` (`project_container` in shell, `container_name` in Python), and no `docker run` in `container/tools` lacks `--name` |
| `linters/test_check_version_sh.py` | the version-marker gate fails an unbumped staged script or page and passes a bumped one |
| `linters/test_find_snake_calls.py` | `find-snake-calls.py` skips git-ignored files, wherever it runs from, and reads every file outside git |
| `linters/test_lint_php_sh.py` | `php -l` reports every broken fixture and skips non-PHP input (needs Docker) |
| `linters/test_lint_static_sh.py` | the phpcs gate reports every broken fixture and stays wired in pre-commit (needs Docker) |
| `tools/test_discover_site.py` | `discover_site.py` finds page classes, includes, languages and legacy PHP in the files, and suggests the markers from pages a local server renders, without following a redirect |
| `tools/test_generate_sitemap_redirects.py` | `generate-sitemap.sh` leaves out the sources of redirect and status rules in `.htaccess`, lists every page without one, and keeps the old sitemap when the filter fails |
| `tools/test_generate_sitemap_backup.py` | `generate-sitemap.sh` keeps the previous sitemap in `backup/` at the repo root, and git ignores it there and in the docroot |
| `tools/test_htaccess_redirects.py` | either `.htaccess` redirect form becomes a path regex; CLI exit codes; `filter` drops redirected paths |
| `tools/test_htaccess_convert_redirects.py` | `htaccess_convert_redirects.py`: every `Redirect` form becomes its pair with the same status (none is 302, `gone` and 4xx become status rules), folder sources keep the prefix match, repeated and self sources are dropped, and the redirect parser finds the same final target in both files |
| `tools/test_htaccess_hosting.py` | the `.htaccess` check against `SITE_HOSTING`: the portable forms pass on every Apache-like target, an HTTPS redirect by one signal loops on the other kind of hosting, `php_value` breaks without mod_php, nginx reads none, warnings never fail |
| `tools/test_onboard.py` | `onboard.py`: each step found from the project (not from earlier runs), the profile lines written in place, only scripts executable, the old site's folder checked, and the walk's questions: suggested lines, the hosting menu, the php step (version and extensions from the hosting's PHP output, `unknown`, skipped for an unknown hosting), section 8 before the gate, the first commit tried again after the image list |
| `tools/test_remove_project.py` | `remove-project.sh` prints its plan without `--yes`, removes a project's Docker objects and folders by exact name with it, keeps the credentials, and refuses the engine, foreign folders and unpushed work |
| `tools/test_analyze_errors.py`, `tools/test_check_bots.py`, `test_log_paths.py`, `test_download_logs.py` | log analyzers take a file/dir argument and keep the documented rules |
| `tools/test_ru_en_translate.py` | the translation pipeline preserves markup and placeholders |

## Files

```text
tests/conftest.py            progress output and shared pytest options
tests/linters/               self-tests of the linters and gates
tests/tools/                 tests of the ported command-line tools
tests/test_*.py              whole-tree and toolchain gates
tests/requirements.txt       test deps for a run without uv
tools/run-tests-venv.sh      uv venv + pytest runner
```

Docker-backed linters are skipped when `docker` is not on `PATH`.


## Translation pipeline (offline)

| File | Asserts |
|---|---|
| `tools/test_en_ru_pairs.py` | the en/ru twin pairing of page trees, tag-aware, with notes for the weak matches |
| `tools/test_ru_en_translate.py` | extract, translate, verify and apply in both directions; author credits from `SITE_RU_AUTHORS` / `SITE_EN_AUTHORS` |


## Log pipeline (offline)

| File | Asserts |
|---|---|
| `tools/test_refresh_metrika.py` | the refresh chain runs under its lock, with the log folder from `SITE_LOG_DIR` |


## Article feed (offline)

| File | Asserts |
|---|---|
| `test_post_to_feed.py` | the feed records created, modified and moved events on a temp repo |
| `our_tools/test_if_file_is_an_article.py` | the article test on fixture pages (`SITE_PAGE_CLASSES`, `SITE_HEADER_INCLUDES`); skips when `tests/our_tools/fixtures/` is absent |


## Course checks (offline)

| File | Asserts |
|---|---|
| `test_course_check.py` | block extraction, quiz parsing and the `dump_quiz.php` token reader (class from `SITE_QUIZ_CLASS`) on fixture pages |

## HTTP tests (need the local site and a sitemap)

| File | Asserts |
|---|---|
| `test_sitemap.py` | every sitemap `<loc>` answers 200 (one case per URL) |
| `test_content_loaded.py` | every page renders the bottom marker (`SITE_BOTTOM_MARKER`), or with `--tag <name>` a marker of `SITE_TAG_MARKERS` |
| `test_page_html_id.py` | every page renders one shell marker (`SITE_PAGE_MARKERS`); the paths in `SITE_NO_MARKER_PATHS` are reported as skipped |
| `test_page_stylesheets.py` | each tree links its own sheet (`SITE_TREE_SHEETS`) |
| `test_page_wrapped_once.py` | no width wrapper inside another (`SITE_WRAPPER_CLASSES`) |
| `test_footer_wrapped.py` | the footer table sits inside a wrapper |
| `test_internal_links.py` | every root-relative link answers 200 |

Site values come from `container/site-profile.env` (see
`site-profile.env.example`); a test whose key is unset skips.
`tests/url_selection.py` narrows a run to `PATHS_FILE`;
`tests/run_sitemap_tests.sh --test link|all` picks the group.


## Search tools (offline)

| File | Asserts |
|---|---|
| `our_tools/test_find_article.py` | ranking and first-mention scan on generic fixture pages (`SITE_LANG_DIRS`) |
| `our_tools/test_site_index.py` | the per-language export and its determinism on a temp docroot |
| `our_tools/test_site_search.py` | the PHP search class matches the Python tokenizer; skips when `src/.php/SiteSearch.php` is absent |


## Redirect, error and image gates (need the local site)

| File | Asserts |
|---|---|
| `test_redirects.py` | one request per case in `redirect_cases.py`: status and exact `Location` (copy `redirect_cases.example.py`) |
| `test_error_regression.py` | pages in `error_regression_cases.py` render without the PHP fatal signature |
| `test_img_src.py` | every `<img>` has a usable `src`; own-host URLs resolve locally (`SITE_OWN_HOSTS`) |


## CSS tests (run without a server unless noted)

| File | Asserts |
|---|---|
| `test_css_coverage.py` | every `<aside>` on a page has a matching rule (`SITE_ASIDE_TAG`; needs a sitemap) |
| `test_css_parity.py` | the served sheet is byte-identical on local, dev and prod (`SITE_CSS_SHEET`, `SITE_URL`, `SITE_DEV_URL`) |
| `test_css_sources.py` | every CSS source feeds a target, and the shared target is core + the sheet (`SITE_CSS_TARGETS`; needs a css_pipeline) |
