# The PHP of known hostings

Verbatim `php -v` and `php -m` output, taken on a hosting over SSH. Each
file is a starting value for the onboarding's php step when a site goes to
that hosting:

```bash
container/tools/onboard.sh container/docs/hosting-php/<file>
```

A hosting changes its builds, and an account may differ from the one these
came from: take your own output when you can reach the hosting (README
section 6), and add it here when it differs.

| File | Hosting | PHP | Taken |
|---|---|---|---|
| `dreamhost-php85.txt` | DreamHost, shared | 8.5, the version the panel gave the site: `/usr/local/php85/bin/php -m` | 2026-12-07 |
| `dreamhost-shell-php82.txt` | DreamHost, shared | 8.2.36, the `php` command of the SSH shell: `php -v`, `php -m` | 2026-12-07 |
| `beget-php85.txt` | Beget, shared | 8.5.13, the version the panel gave the site: `/usr/local/php/cgi/8.5/bin/php -v`, `-m` | 2026-12-10 |
| `beget-shell-php56.txt` | Beget, shared | 5.6.40, the `php` command of the plain SSH shell: `php -v`, `php -m` | 2026-12-10 |

`dreamhost-php85.txt` holds no `php -v` line, so the php step leaves
`SITE_HOST_PHP_VERSION` unknown with it: set `SITE_HOST_PHP_VERSION="8.5"`
in `container/site-profile.env` by hand.

## DreamHost

- PHP versions 8.0 to 8.6 sit side by side, each at
  `/usr/local/php<major><minor>/bin/php` (`ls -d /usr/local/php8*/bin/php`).
- The panel (Manage Websites, the domain, PHP) picks the site's version. The
  `php` command over SSH is the server default, 8.2 when these were taken,
  whatever the panel says. `export PATH=/usr/local/php85/bin:$PATH` in
  `~/.bash_profile` makes the shell match a site on 8.5.
- Compared with the shell's 8.2, the 8.5 build has `lexbor` and `uri` (new
  in PHP 8.5) and lacks `imap` and `pspell` (moved out of PHP in 8.4). A list
  taken from the shell is the wrong one for a site on 8.5.
- `readline` is in the official php image and not on DreamHost; a website
  never uses it.

## Beget

- PHP versions 4.4 to 8.5 sit side by side, each at
  `/usr/local/php/cgi/<major>.<minor>/bin/php`
  (`ls -d /usr/local/php/cgi/*/bin/php`).
- The panel (Сайты, the site, PHP version) picks the site's version. The
  `php` command of the plain SSH shell is 5.6, far below what any current
  site runs; the Docker shell (`ssh localhost -p222` from the SSH session)
  has no `php` command at all. Run the site's version by its path.
- The 8.5 build carries Beget's own `begethook` extension, and `igbinary`,
  `mongodb`, `redis` and `tideways_xhprof` beyond the official image; it
  keeps `imap` and `pspell`, which PHP 8.4 moved out of the core.
- `readline` is in the official php image and not on Beget; a website never
  uses it.
