---
name: site-lint-cleanup
description: "Make a whole site clean on every linter (php -l, phpcs, PHPStan, Psalm, JS, shellcheck), usually through OpenCode workers: tools first, one baseline, disjoint tasks, approve, one merge"
---
## Use when
The user asks to fix all linter errors, make a site lint-clean, or clean up
after onboarding ("there are still linter errors"), and the findings run to
hundreds or thousands. A single finding: fix it, `site-verify`.
## Do not use for
The first gate of a fresh copy (`new-site-onboarding` first: it ends where
this starts), or one page.
## Why this order
Each step below replaces a mistake that cost hours on a real site: counting
findings before the tools were configured (22,600 Psalm findings, nearly all
false), finding engine gaps one at a time (three engine releases instead of
one), two workers editing the same file, a render check that lied, and
hand-written commit scripts that failed on the owner's side again and again.
## Workflow
0. **The tools, before any count.** In the site checkout:
   `python3 container/tools/linters/lint_baseline.py`. It writes
   `container/phpstan.neon` and `container/psalm.xml` when they are missing
   and marks a tool that crashed as FAILED (out of memory, no image) instead
   of counting its "Found 1 error". A FAILED tool or a count that looks
   wrong (thousands of "function not found" or "might not be defined" for
   names the includes define) is an engine gap: fix it in php_engine first,
   all such gaps in one engine change (`site-tooling`), release it, update
   the site, run the baseline again. Do not plan site work on a bad count.
1. **One baseline.** The same command; keep the report folder it prints
   (`findings.tsv`, the per-tool output, `summary.txt`). Note the counts:
   they are the measure of "done".
2. **Content questions at once.** Read the baseline for findings that need
   the owner, not a linter fix: a dead page (debug output, a dead API), a
   copied page with another country's content, a file nobody links to. Put
   them all in one list for the owner now. The owner may be away for hours:
   the rest of the work goes on, and these pages stay out of the tasks.
3. **Split into tasks with disjoint files.** From the "by folder" table and
   `findings.tsv`, cut tasks so that no two tasks edit the same file: by
   folder, or by kind when one kind spans the site (then that task owns all
   those files). Shared includes (`.php/`, `php_includes/`) go to one task.
   Write down which task owns which paths; a later task that needs a file
   another owns waits until that one is merged.
4. **Start the workers in parallel** with `assign-to-opencode` (Claude Code)
   or `delegate-to-container` (OpenCode). A long task starts on the paid
   OpenCode Go model when the free limit was hit that day. Each brief names
   its paths and says: "do not edit files outside these paths".
5. **Review each branch** as the delegate skill says, plus:
   - the tool's own count on the worktree (`lint-static.sh --worktree <wt>
     --tool <tool> --all`), against the baseline;
   - pages: `container/tools/render-page.sh --tree <wt> --compare . --urls <file>`
     for the pages the task touched (whole, same as main, or different only
     where the fix should change them); an XSS fix is checked with a probe
     URL such as `'/page/?q="><script>x</script>'` and a grep of the saved
     output (`--save DIR`) for the raw tag;
   - stage exactly the reviewed paths, then `merge_queue.py approve`: it runs
     the commit hooks on the staged set (the phpcs hook reads only staged
     files, so a check before staging proves nothing).
6. **One merge for the owner.** After the last approve, run
   `python3 container/tools/ai/merge_queue.py merge --dry-run` yourself; it
   must say "ready" for every task. Then hand the owner one command:
   `python3 container/tools/ai/merge_queue.py merge`. It commits, rebases,
   merges in approval order, copies new images, removes the worktrees, and
   skips what is on main already, so the owner can run it again after any
   stop. Do not write commit scripts by hand.
7. **Final count.** `lint_baseline.py` on main: every tool "clean", or the
   findings left are ones the owner chose to keep. Report the table, before
   and after.
## Rules
- Never count, report or delegate findings from a tool run without its
  config, or from a run the baseline marked FAILED.
- An engine gap is fixed in the engine, not worked around in the site; one
  engine change for all gaps found in step 0.
- A file belongs to one open task at a time.
- Your own checks run exactly as the owner's commands will run: the same
  staged set, the same hooks, the same tree.
- Keep the state (tasks, owners of paths, what is approved, what is on main)
  in `merge_queue.py status` and `delegate.py status`, not in your memory.
## Done means
`lint_baseline.py` on main prints every tool clean (or only findings the
owner kept), `merge_queue.py status` lists every task "on main", and no
`agent/*` branch or worktree is left.
