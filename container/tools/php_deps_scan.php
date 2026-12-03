<?php

// version 0.1.0
// The scanner of php_deps.py; it runs inside the site image, so "defined"
// means defined by the PHP the site runs on.
//
//   php php_deps_scan.php ROOT < paths
//
// stdin: the .php paths relative to ROOT, NUL-separated. stdout: one JSON
// object with the global functions called and the classes created with new
// that neither this PHP nor the scanned files define, each with the number
// of uses and the first file:line, and the extensions this PHP has loaded.

const LANGUAGE = [
    'array', 'declare', 'die', 'echo', 'empty', 'eval', 'exit', 'fn', 'function', 'include',
    'include_once', 'isset', 'list', 'match', 'parent', 'print', 'require', 'require_once',
    'self', 'static', 'unset',
];

function shortName(string $name): string
{
    $pos = strrpos($name, '\\');
    return strtolower($pos === false ? $name : substr($name, $pos + 1));
}

function significant(array $tokens): array
{
    $skip = [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT];
    return array_values(array_filter($tokens, fn($t) => !is_array($t) || !in_array($t[0], $skip, true)));
}

function note(array &$table, string $key, string $where): void
{
    $table[$key] ??= ['count' => 0, 'first' => $where];
    $table[$key]['count']++;
}

$root = rtrim($argv[1] ?? '', '/');
if ($root === '' || !is_dir($root)) {
    fwrite(STDERR, "usage: php php_deps_scan.php ROOT < NUL-separated paths\n");
    exit(2);
}
$paths = array_filter(explode("\0", stream_get_contents(STDIN)), fn($p) => $p !== '');

$calls = [];
$created = [];
$functions = [];
$classes = [];
$unreadable = 0;
$notMethod = [T_OBJECT_OPERATOR, T_NULLSAFE_OBJECT_OPERATOR, T_DOUBLE_COLON, T_FUNCTION, T_NEW, T_CONST];
$declares = [T_CLASS, T_INTERFACE, T_TRAIT, T_ENUM];
$names = [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED];

foreach ($paths as $rel) {
    $code = @file_get_contents("$root/$rel");
    if ($code === false) {
        $unreadable++;
        continue;
    }
    try {
        $tokens = significant(token_get_all($code));
    } catch (\Throwable $e) {
        $unreadable++;
        continue;
    }
    $count = count($tokens);
    for ($i = 0; $i < $count; $i++) {
        $tok = $tokens[$i];
        if (!is_array($tok)) {
            continue;
        }
        $prev = $tokens[$i - 1] ?? null;
        $next = $tokens[$i + 1] ?? null;
        $prevId = is_array($prev) ? $prev[0] : $prev;
        $nextIsName = is_array($next) && $next[0] === T_STRING;
        if ($tok[0] === T_FUNCTION && $nextIsName) {
            $functions[strtolower($next[1])] = true;
        } elseif (in_array($tok[0], $declares, true) && $nextIsName && $prevId !== T_DOUBLE_COLON) {
            $classes[strtolower($next[1])] = true;
        }
        if (!in_array($tok[0], $names, true)) {
            continue;
        }
        $where = "$rel:$tok[2]";
        if ($prevId === T_NEW) {
            note($created, ltrim($tok[1], '\\'), $where);
        } elseif ($next === '(' && !in_array($prevId, $notMethod, true)) {
            note($calls, ltrim($tok[1], '\\'), $where);
        }
    }
}

$internal = array_flip(get_defined_functions()['internal']);
$language = array_flip(LANGUAGE);
$missingFunctions = [];
foreach ($calls as $name => $use) {
    $short = shortName($name);
    if (!isset($internal[$short]) && !isset($functions[$short]) && !isset($language[$short])) {
        $missingFunctions[$short] = $use;
    }
}
$missingClasses = [];
foreach ($created as $name => $use) {
    $short = shortName($name);
    if (!class_exists($short, false) && !isset($classes[$short]) && !isset($language[$short])) {
        $missingClasses[$short] = $use;
    }
}
ksort($missingFunctions);
ksort($missingClasses);

echo json_encode([
    'php' => PHP_VERSION,
    'files' => count($paths),
    'unreadable' => $unreadable,
    'functions' => (object) $missingFunctions,
    'classes' => (object) $missingClasses,
    'extensions' => array_map('strtolower', get_loaded_extensions()),
], JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES) . "\n";
