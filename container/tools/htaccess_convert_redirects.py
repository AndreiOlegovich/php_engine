#!/usr/bin/env python3
# version 0.1.1
"""Rewrite the Redirect lines of an .htaccess as mod_rewrite pairs.

Usage (any working directory):
  python3 container/tools/htaccess_convert_redirects.py container/src/.htaccess > /tmp/htaccess.new

Compare the result with the old file, then check each old URL with
htaccess_redirects.py match, and on a local Apache with curl, before
replacing it.

  Redirect 301 /old/page.php /new/page/
becomes
  RewriteCond %{REQUEST_URI} ^/old/page\\.php$
  RewriteRule ^ %{ENV:SITE_SCHEME}://%{HTTP_HOST}/new/page/ [R=301,L]

mod_alias matches a prefix of whole path segments and appends the rest
of the path to the target. The pairs keep that for folder sources (/a/
and /docs) and match a file source (/x.php) exactly. A repeated source
never fired, because the first Redirect wins, and a source that points
to itself is a loop: both are dropped and named on stderr. An absolute
target keeps its own scheme. The status stays: 301, permanent; 302,
temp or none; 303, seeother; and gone or a 4xx code becomes a status rule
([R=410,L]) without a target. A bare path target takes the scheme from
SITE_SCHEME, set once after RewriteEngine On: https when the request
came over https, directly or through a TLS proxy, http otherwise.
Every other line stays as it was.
"""

import re
import sys

REDIRECT = re.compile(
    r"^\s*Redirect\s+(?:(\d{3}|permanent|temp|seeother|gone)\s+)?(/\S*)(?:\s+(\S+))?\s*$",
    re.IGNORECASE,
)
ENGINE_ON = re.compile(r"^\s*RewriteEngine\s+On", re.IGNORECASE)
SCHEME_BLOCK = [
    "# The scheme of redirect targets: https when the request came",
    "# over https, directly or through a TLS proxy; http otherwise.",
    "RewriteRule ^ - [E=SITE_SCHEME:http]",
    "RewriteCond %{HTTPS} =on [OR]",
    "RewriteCond %{HTTP:X-Forwarded-Proto} =https",
    "RewriteRule ^ - [E=SITE_SCHEME:https]",
]
# Status words of Redirect; without a status Apache answers 302.
STATUS = {
    "permanent": "301",
    "temp": "302",
    "seeother": "303",
    "gone": "410",
    None: "302",
}


def regex_path(path: str) -> str:
    """The path as a regex: special characters escaped, slashes kept."""
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", path)


def pair(source: str, target: str | None, status: str) -> list[str]:
    """The RewriteCond and RewriteRule lines of one Redirect."""
    last = source.rstrip("/").rsplit("/", 1)[-1]
    if source.endswith("/"):
        pattern, rest = f"^{regex_path(source)}(.*)$", "%1"
    elif "." in last:
        pattern, rest = f"^{regex_path(source)}$", ""
    else:
        pattern, rest = f"^{regex_path(source)}(/.*)?$", "%1"
    if target is None or not 300 <= int(status) < 400:
        return [
            f"RewriteCond %{{REQUEST_URI}} {pattern}",
            f"RewriteRule ^ - [R={status},L]",
        ]
    if not re.match(r"^[a-z]+://", target, re.IGNORECASE):
        target = "%{ENV:SITE_SCHEME}://%{HTTP_HOST}" + target
    return [
        f"RewriteCond %{{REQUEST_URI}} {pattern}",
        f"RewriteRule ^ {target}{rest} [R={status},L]",
    ]


def convert(lines: list[str]) -> tuple[list[str], list[str]]:
    """The new lines, and a note for every Redirect that was dropped or kept."""
    out: list[str] = []
    notes: list[str] = []
    seen: set[str] = set()
    has_scheme = any("E=SITE_SCHEME" in line for line in lines)
    if not any(ENGINE_ON.match(line) for line in lines):
        out += ["RewriteEngine On", *SCHEME_BLOCK]
        has_scheme = True
    for number, line in enumerate(lines, 1):
        match = REDIRECT.match(line)
        if not match:
            out.append(line)
            if not has_scheme and ENGINE_ON.match(line):
                out += SCHEME_BLOCK
                has_scheme = True
            continue
        code, source, target = match.groups()
        word = code.lower() if code else None
        status = code if code and code.isdigit() else STATUS[word]
        redirect = 300 <= int(status) < 400
        if redirect != (target is not None):
            out.append(line)
            notes.append(f"kept: line {number}: status {status} does not fit the target")
        elif target == source:
            notes.append(f"dropped: line {number}: {source} points to itself")
        elif source in seen:
            notes.append(f"dropped: line {number}: {source} repeats, never fired")
        else:
            seen.add(source)
            out += pair(source, target, status)
    return out, notes


def main(argv: list[str]) -> int:
    """Print the converted file; name the dropped and kept lines on stderr."""
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[0], encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    out, notes = convert(lines)
    sys.stdout.write("\n".join(out) + "\n")
    for note in notes:
        print(note, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
