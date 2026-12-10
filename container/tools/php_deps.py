#!/usr/bin/env python3
# version 0.2.1
"""Find the PHP functions and classes a site uses that its PHP lacks.

An imported site may call a function of an extension that its old hosting had
and the local image does not: easter_days() needs the calendar extension,
new Imagick needs imagick. php -l, phpcs and PHPStan do not report it (PHPStan
knows these functions from its own stubs); the page only dies at runtime with
"Call to undefined function". This check reads every .php file of the site
with PHP's tokenizer, inside the site image, and lists the global functions
called and the classes created with new that neither that PHP nor the site
defines. Each is a missing extension (the hint names the usual one) or code
the site lost.

  python3 container/tools/php_deps.py                    # container/src, the project image
  python3 container/tools/php_deps.py --image php:8.5-cli
  python3 container/tools/php_deps.py --host-extensions "$(ssh host php -m)"

SITE_HOST_PHP_EXTENSIONS in container/site-profile.env holds the extensions
of the hosting the site goes to, and SITE_HOST_PHP_VERSION its PHP version.
Take both from the PHP the site runs, not from the shell's php: a hosting
keeps several versions side by side, the panel picks the site's one, and the
php command over SSH is often the server's default, an older version. Run
that version by its path there (ls -d /usr/local/php*/bin/php, or which -a
php, lists them) with -v and -m; a phpinfo() page shows the same. The
onboarding step "php" (container/tools/onboard.sh FILE) reads that output and
writes both lines. With them the report says whether the hosting has each
missing extension (then add it to container/containerfiles/Dockerfile.php),
which extensions the image has and the hosting does not, and whether the
image runs another PHP version than the hosting. "unknown" in either line
means not known yet.

Git-ignored files are not read: they are not deployed. Outside a git work
tree every .php file is read.

Exit codes: 0 nothing missing, 1 something is missing, 2 setup error (no
Docker, no image, bad arguments).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
CONTAINER = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import project_name  # noqa: E402  pylint: disable=wrong-import-position

DEFAULT_SRC = CONTAINER / "src"
DEFAULT_PROFILE = CONTAINER / "site-profile.env"
SCANNER = TOOLS / "php_deps_scan.php"
DEFAULT_PHP = "8.5"
TIMEOUT = 900

# The usual extension of a function name (prefix) or a class name. A hint, not
# a proof: the report says "probably" and the hosting's php -m decides.
FUNCTION_HINTS = (
    ("easter_", "calendar"),
    ("cal_", "calendar"),
    ("jd", "calendar"),
    ("gregoriantojd", "calendar"),
    ("juliantojd", "calendar"),
    ("jewishtojd", "calendar"),
    ("frenchtojd", "calendar"),
    ("unixtojd", "calendar"),
    ("image", "gd"),
    ("getimagesizefromstring", "standard"),
    ("bc", "bcmath"),
    ("gmp_", "gmp"),
    ("mysqli_", "mysqli"),
    ("mysql_", "mysql (removed in PHP 7: port the code to mysqli or PDO)"),
    ("pg_", "pgsql"),
    ("exif_", "exif"),
    ("intl", "intl"),
    ("grapheme_", "intl"),
    ("idn_", "intl"),
    ("normalizer_", "intl"),
    ("numfmt_", "intl"),
    ("collator_", "intl"),
    ("gettext", "gettext"),
    ("ngettext", "gettext"),
    ("dgettext", "gettext"),
    ("bindtextdomain", "gettext"),
    ("textdomain", "gettext"),
    ("zip_", "zip"),
    ("ldap_", "ldap"),
    ("socket_", "sockets"),
    ("pcntl_", "pcntl"),
    ("shmop_", "shmop"),
    ("sem_", "sysvsem"),
    ("msg_", "sysvmsg"),
    ("shm_", "sysvshm"),
    ("xsl_", "xsl"),
    ("tidy_", "tidy"),
    ("bzopen", "bz2"),
    ("bz", "bz2"),
    ("gz", "zlib"),
    ("iconv", "iconv"),
    ("mb_", "mbstring"),
    ("curl_", "curl"),
    ("openssl_", "openssl"),
    ("sodium_", "sodium"),
    ("ftp_", "ftp"),
    ("imap_", "imap (removed from core in PHP 8.4: PECL)"),
    ("snmp", "snmp"),
    ("odbc_", "odbc"),
    ("apcu_", "apcu"),
    ("xdebug_", "xdebug"),
    ("igbinary_", "igbinary"),
    ("yaml_", "yaml"),
    ("simplexml_", "simplexml"),
    ("xml_", "xml"),
    ("xmlwriter_", "xmlwriter"),
    ("ctype_", "ctype"),
    ("posix_", "posix"),
    ("finfo_", "fileinfo"),
    ("mime_content_type", "fileinfo"),
    ("readline", "readline"),
)
# Functions PHP removed: no extension brings them back.
REMOVED = {
    "each": "removed in PHP 8: use foreach",
    "create_function": "removed in PHP 8: use a closure",
    "split": "removed in PHP 7: use explode() or preg_split()",
    "spliti": "removed in PHP 7: use preg_split() with /i",
    "ereg": "removed in PHP 7: use preg_match()",
    "eregi": "removed in PHP 7: use preg_match() with /i",
    "ereg_replace": "removed in PHP 7: use preg_replace()",
    "eregi_replace": "removed in PHP 7: use preg_replace() with /i",
    "money_format": "removed in PHP 8: use NumberFormatter (intl)",
    "get_magic_quotes_gpc": "removed in PHP 8: magic quotes are gone, drop the call",
}
CLASS_HINTS = {
    "imagick": "imagick",
    "imagickdraw": "imagick",
    "imagickpixel": "imagick",
    "gmagick": "gmagick",
    "ziparchive": "zip",
    "collator": "intl",
    "numberformatter": "intl",
    "intldateformatter": "intl",
    "normalizer": "intl",
    "transliterator": "intl",
    "messageformatter": "intl",
    "mysqli": "mysqli",
    "pdo": "pdo",
    "sqlite3": "sqlite3",
    "soapclient": "soap",
    "soapserver": "soap",
    "xsltprocessor": "xsl",
    "tidy": "tidy",
    "redis": "redis",
    "memcached": "memcached",
    "memcache": "memcache",
    "mongodb\\driver\\manager": "mongodb",
    "amqpconnection": "amqp",
    "simplexmlelement": "simplexml",
    "domdocument": "dom",
    "xmlreader": "xmlreader",
    "xmlwriter": "xmlwriter",
    "finfo": "fileinfo",
    "phar": "phar",
}
# Extensions whose name in php -m differs from the one docker-php-ext-install takes.
ALIASES = {"zend opcache": "opcache"}


@dataclass(frozen=True)
class Missing:
    kind: str  # "function" or "class"
    name: str
    count: int
    first: str
    extension: str  # the usual extension, "" when not known


def read_profile(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def extension_list(text: str) -> set[str]:
    """Extension names from php -m output (one per line) or a space/comma separated list."""
    parts = [line.strip() for line in text.splitlines()] if "\n" in text.strip() else re.split(r"[\s,]+", text)
    names = set()
    for part in parts:
        name = part.lower()
        if name and not name.startswith("["):
            # A module of several words with no alias ("ionCube Loader") is
            # one word in the profile's space separated list.
            names.add(re.sub(r"\s+", "_", ALIASES.get(name, name)))
    # "Zend OPcache" in a one-line list comes in two words.
    if {"zend", "opcache"} <= names:
        names.discard("zend")
    return names


HOST_PHP_VERSION = re.compile(r"^PHP (\d+\.\d+)\.\d+", re.MULTILINE)


def host_php(text: str) -> tuple[str, set[str]]:
    """The PHP version (major.minor, "" if absent) and extensions of php -v and php -m output.

    The two outputs may come in one text, in either order. Only the lines of
    the [PHP Modules] section count as extensions, so the version banner is
    no extension; a text without that header is read as a plain list.
    """
    version = HOST_PHP_VERSION.search(text)
    lines = text.splitlines()
    if "[PHP Modules]" in lines:
        start = lines.index("[PHP Modules]") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
        extensions = extension_list("\n".join(lines[start:end]) + "\n")
    else:
        extensions = set() if version else extension_list(text)
    return (version.group(1) if version else ""), extensions


def known(value: str) -> bool:
    """A profile value that says something: neither empty nor "unknown"."""
    return bool(value.strip()) and value.strip().lower() != "unknown"


def function_hint(name: str) -> str:
    if name in REMOVED:
        return f"nothing: {REMOVED[name]}"
    for prefix, extension in FUNCTION_HINTS:
        if name == prefix or name.startswith(prefix):
            return extension
    return ""


def php_files(src: Path) -> list[str]:
    """The .php files under src, relative to it; git-ignored ones left out."""
    proc = subprocess.run(
        ["git", "-C", str(src), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0:
        names = [name.decode("utf-8", "surrogateescape") for name in proc.stdout.split(b"\0") if name]
        return sorted(name for name in names if name.lower().endswith(".php") and (src / name).is_file())
    return sorted(str(path.relative_to(src)) for path in src.rglob("*") if path.suffix.lower() == ".php" and path.is_file())


def default_image(profile: dict[str, str]) -> str:
    return f"{project_name.project_name()}:{profile.get('SITE_PHP_VERSION') or DEFAULT_PHP}"


def image_exists(image: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False).returncode == 0


def scan(src: Path, image: str, files: list[str]) -> dict[str, Any]:
    """Run the scanner in the image, with src and the scanner mounted read-only."""
    command = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "--name",
        project_name.container_name("php-deps"),
        "-v",
        f"{src.resolve()}:/app:ro",
        "-v",
        f"{SCANNER}:/scan/php_deps_scan.php:ro",
        "--entrypoint",
        "php",
        image,
        "-d",
        "memory_limit=1G",
        "/scan/php_deps_scan.php",
        "/app",
    ]
    data = b"\0".join(name.encode("utf-8", "surrogateescape") for name in files)
    proc = subprocess.run(command, input=data, capture_output=True, timeout=TIMEOUT, check=False)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or f"the scanner exited {proc.returncode}")
    result: dict[str, Any] = json.loads(proc.stdout)
    return result


def missing_of(result: dict[str, Any]) -> list[Missing]:
    found = [Missing("function", name, use["count"], use["first"], function_hint(name)) for name, use in result["functions"].items()]
    found += [Missing("class", name, use["count"], use["first"], CLASS_HINTS.get(name, "")) for name, use in result["classes"].items()]
    return found


def report(result: dict[str, Any], image: str, host: set[str] | None, host_version: str = "") -> int:
    """Print the report; the exit code: 0 nothing missing, 1 something is."""
    image_extensions = extension_list("\n".join(result["extensions"]) + "\n")
    found = missing_of(result)
    print(f"{result['files']} PHP files read in {image} (PHP {result['php']})")
    image_version = ".".join(str(result["php"]).split(".")[:2])
    if host_version and host_version != image_version:
        print(f'WARNING: the hosting runs PHP {host_version}, the image PHP {image_version}: set SITE_PHP_VERSION="{host_version}"')
        print("  in container/site-profile.env and rebuild, or switch the site's PHP in the hosting panel,")
        print("  so the local checks run the PHP the site runs")
    if result["unreadable"]:
        print(f"  {result['unreadable']} could not be read or tokenized (php -l reports them)")
    if not found:
        print("OK: every function and class the site uses is defined.")
    else:
        print(f"\n{len(found)} name(s) this PHP and the site do not define:")
        for item in found:
            print(f"  {item.kind:8} {item.name}  ({item.count} use(s), first: {item.first})")
            if not item.extension:
                print("           no known extension: code the site lost, or an extension to look up")
                continue
            ext = item.extension.split()[0]
            if item.extension != ext:
                print(f"           {item.extension}")
            elif host is None:
                print(f"           probably the {ext} extension; set SITE_HOST_PHP_EXTENSIONS to see whether the hosting has it")
            elif ext in host:
                print(f"           probably the {ext} extension: the hosting has it, add it to container/containerfiles/Dockerfile.php")
            else:
                print(f"           probably the {ext} extension: the hosting does not have it either, so the code must change")
    if host is not None:
        only_image = sorted(image_extensions - host)
        if only_image:
            print(f"\nThe image has and the hosting does not: {' '.join(only_image)}")
            print("  code that uses them works locally and fails on the hosting")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="php_deps.py", description="Find the PHP functions and classes a site uses that its PHP lacks.")
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC, help="the site's docroot (default: container/src)")
    parser.add_argument("--image", help="the image whose PHP counts (default: the project image <project>:<SITE_PHP_VERSION>)")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE, help="the site profile (default: container/site-profile.env)")
    parser.add_argument("--host-extensions", help="the hosting's extensions, php -m output or a list (default: SITE_HOST_PHP_EXTENSIONS of the profile)")
    args = parser.parse_args(argv)

    if not args.src.is_dir():
        print(f"ERROR: {args.src} is not a folder", file=sys.stderr)
        return 2
    if shutil.which("docker") is None:
        print("ERROR: docker is not installed", file=sys.stderr)
        return 2
    profile = read_profile(args.profile)
    image = args.image or default_image(profile)
    if not image_exists(image):
        print(f"ERROR: no image {image}; build it with: (cd container && docker compose build php-apache)", file=sys.stderr)
        return 2
    host_text = args.host_extensions if args.host_extensions is not None else profile.get("SITE_HOST_PHP_EXTENSIONS", "")
    host = extension_list(host_text) if known(host_text) else None
    host_version = profile.get("SITE_HOST_PHP_VERSION", "")
    host_version = host_version.strip() if known(host_version) else ""
    files = php_files(args.src)
    if not files:
        print(f"no .php files under {args.src}")
        return 0
    try:
        result = scan(args.src, image, files)
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        print(f"ERROR: the scan failed: {exc}", file=sys.stderr)
        return 2
    return report(result, image, host, host_version)


if __name__ == "__main__":
    sys.exit(main())
