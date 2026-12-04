#!/usr/bin/env bash
# version 0.1.0
# Render pages of a site tree (the main checkout or a worktree) without a web
# server, and compare two trees page by page.
#
# Usage:
#   container/tools/render-page.sh [--tree DIR] [--compare DIR] [--save DIR] URL...
#   container/tools/render-page.sh --tree ../site-agent-fix --compare . --urls FILE
#
#   --tree DIR     the checkout or worktree whose container/src is rendered
#                  (default: this checkout)
#   --compare DIR  render each URL in DIR too and say whether the two pages
#                  are the same; clock times (12:34, 12:34:56) are blanked
#                  first, so a page that prints the time still compares
#   --save DIR     keep the HTML: DIR/<n>.html (and DIR/<n>.base.html)
#   --urls FILE    read the URLs from FILE, one per line, # comments allowed
#   URL            a path with an optional query: /about/, /a.php?x=1
#
# One line per URL:
#   /about/  whole  12345 bytes  0 warnings  [same|DIFFERENT]
# whole: the page printed its closing </html>. CUT: it stopped early, see the
# warnings (--save keeps the output). MISSING: no file for the URL.
#
# The page runs in the project's PHP image (${SITE_PROJECT}:${SITE_PHP_VERSION},
# what docker compose builds), with the tree mounted read-only, no network,
# and $_SERVER filled as Apache would (render_page.php). Query strings reach
# $_GET, so an XSS probe works: render '/page/?q="><script>x</script>' and
# grep the output for the raw tag.
#
# Known differences from the live site: git-ignored files (images, data) are
# missing in a fresh worktree, so a page that reads one warns there and not
# on main; .htaccess rules do not apply; a random choice in a page (shuffled
# cards) makes two renders differ, so check such a page by eye.
#
# Exit: 0 every page whole (and the same, with --compare), 1 otherwise,
# 2 bad arguments or no image.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091  # shared resolver is checked separately
. "$HERE/project-env.sh"

usage() { sed -n '3,38p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

TREE=""; BASE=""; SAVE=""; URLS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --tree) TREE="${2:?--tree needs a folder}"; shift 2 ;;
    --compare) BASE="${2:?--compare needs a folder}"; shift 2 ;;
    --save) SAVE="${2:?--save needs a folder}"; shift 2 ;;
    --urls) while IFS= read -r line; do
              line="${line%%#*}"; line="${line//[[:space:]]/}"
              [ -n "$line" ] && URLS+=("$line")
            done < "${2:?--urls needs a file}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    --*) echo "ERROR: unknown option $1" >&2; exit 2 ;;
    *) URLS+=("$1"); shift ;;
  esac
done
[ "${#URLS[@]}" -gt 0 ] || { usage >&2; exit 2; }

src_of() { # a checkout or worktree folder -> its container/src, absolute
  local dir="${1:-$HERE/../..}"
  [ -d "$dir/container/src" ] || { echo "ERROR: $dir/container/src not found" >&2; exit 2; }
  (cd "$dir/container/src" && pwd)
}
TREE_SRC="$(src_of "$TREE")"
BASE_SRC=""; [ -n "$BASE" ] && BASE_SRC="$(src_of "$BASE")"

PHP_VER="$(sed -n 's/^SITE_PHP_VERSION="\{0,1\}\([0-9.]*\).*/\1/p' "$HERE/../site-profile.env" 2>/dev/null | head -1 || true)"
IMAGE="${RENDER_IMAGE:-$SITE_PROJECT:${PHP_VER:-8.5}}"
docker image inspect "$IMAGE" >/dev/null 2>&1 \
  || { echo "ERROR: no image $IMAGE: build it with: cd container && docker compose build php-apache (or set RENDER_IMAGE)" >&2; exit 2; }

WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
[ -n "$SAVE" ] && mkdir -p "$SAVE"

render() { # src url out err
  docker run --rm --network none --name "$(project_container render)" \
    -v "$1:/var/www/html:ro" -v "$HERE/render_page.php:/render_page.php:ro" \
    "$IMAGE" php /render_page.php /var/www/html "$2" >"$3" 2>"$4" || true
}
status_of() { # err -> whole|CUT|MISSING
  local line; line="$(grep -o 'RENDER [0-9]* [A-Z a-z]*' "$1" | tail -1)"
  case "$line" in *whole*) echo whole ;; *MISSING*) echo MISSING ;; *) echo CUT ;; esac
}
normal() { sed -E 's/[0-9]{1,2}:[0-9]{2}(:[0-9]{2})?//g' "$1"; }

rc=0; n=0
for url in "${URLS[@]}"; do
  n=$((n + 1))
  render "$TREE_SRC" "$url" "$WORK/$n.html" "$WORK/$n.err"
  state="$(status_of "$WORK/$n.err")"
  warn="$(grep -ciE 'warning|notice|deprecated|fatal' "$WORK/$n.err" || true)"
  line="$(printf '%-50s %-7s %8s bytes  %s warnings' "$url" "$state" "$(wc -c <"$WORK/$n.html")" "$warn")"
  [ "$state" = whole ] || rc=1
  if [ -n "$BASE_SRC" ]; then
    render "$BASE_SRC" "$url" "$WORK/$n.base.html" "$WORK/$n.base.err"
    if cmp -s <(normal "$WORK/$n.html") <(normal "$WORK/$n.base.html"); then
      line="$line  same"
    else
      line="$line  DIFFERENT (base: $(status_of "$WORK/$n.base.err"))"; rc=1
    fi
  fi
  echo "$line"
  if [ -n "$SAVE" ]; then
    cp "$WORK/$n.html" "$SAVE/$n.html"; cp "$WORK/$n.err" "$SAVE/$n.err"
    [ -n "$BASE_SRC" ] && cp "$WORK/$n.base.html" "$SAVE/$n.base.html"
  fi
done
exit "$rc"
