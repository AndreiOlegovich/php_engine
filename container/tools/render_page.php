<?php

// version 0.1.0
// Render one page of a site tree with the PHP CLI, the way Apache would run
// it, for render-page.sh. Usage: php render_page.php DOCROOT URL
//
// The page's HTML goes to stdout; one status line goes to stderr:
//   RENDER <bytes> whole|CUT html=<count of <html tags>
// "whole" means the output holds the closing </html>: the page ran to its
// end. CUT means it stopped early (a fatal error, an exit in an include).
//
// Constants only, no variables: a page that reads a variable it never set
// (an include that forgot its $root line) must fail here as it does under
// Apache, not borrow a variable of this script.

define('RENDER_PAGE_ROOT', rtrim((string) realpath($argv[1] ?? '.'), '/'));
define('RENDER_PAGE_URL', (string) ($argv[2] ?? '/'));
define('RENDER_PAGE_PATH', (string) (parse_url(RENDER_PAGE_URL, PHP_URL_PATH) ?? '/'));
define('RENDER_PAGE_QUERY', (string) (parse_url(RENDER_PAGE_URL, PHP_URL_QUERY) ?? ''));
define(
    'RENDER_PAGE_FILE',
    RENDER_PAGE_ROOT . (str_ends_with(RENDER_PAGE_PATH, '/') ? RENDER_PAGE_PATH . 'index.php' : RENDER_PAGE_PATH)
);

if (!is_file(RENDER_PAGE_FILE)) {
    fwrite(STDERR, 'RENDER 0 MISSING ' . RENDER_PAGE_FILE . "\n");
    exit(3);
}

parse_str(RENDER_PAGE_QUERY, $_GET);
$_REQUEST = $_GET;
$_SERVER['DOCUMENT_ROOT'] = RENDER_PAGE_ROOT;
$_SERVER['REQUEST_URI'] = RENDER_PAGE_URL;
$_SERVER['QUERY_STRING'] = RENDER_PAGE_QUERY;
$_SERVER['SCRIPT_NAME'] = RENDER_PAGE_PATH;
$_SERVER['PHP_SELF'] = RENDER_PAGE_PATH;
$_SERVER['SCRIPT_FILENAME'] = RENDER_PAGE_FILE;
$_SERVER['REQUEST_METHOD'] = 'GET';
$_SERVER['HTTP_HOST'] = 'localhost';
$_SERVER['SERVER_NAME'] = 'localhost';
$_SERVER['SERVER_PORT'] = '443';
$_SERVER['HTTPS'] = 'on';
$_SERVER['REMOTE_ADDR'] = '127.0.0.1';
$_SERVER['HTTP_USER_AGENT'] = 'render-page';
$_SERVER['HTTP_ACCEPT_LANGUAGE'] = 'en';

register_shutdown_function(static function (): void {
    $out = (string) ob_get_clean();
    echo $out;
    fwrite(STDERR, 'RENDER ' . strlen($out) . (stripos($out, '</html>') !== false ? ' whole' : ' CUT')
        . ' html=' . substr_count(strtolower($out), '<html') . "\n");
});

chdir(dirname(RENDER_PAGE_FILE));
ob_start();
require RENDER_PAGE_FILE;
