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
