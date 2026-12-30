# bloodline

Counts lines of code, comments and blanks per language. Written in Blood.

```sh
blood build
./bloodline            # the current directory
./bloodline -f src     # every file
./bloodline -j . | jq  # JSON
./bloodline --help
```

It follows `.gitignore`, `.ignore` and `.rgignore`, skips hidden and binary files, and does not follow symlinks.

## Benchmark

```sh
./benchmark.py
```

Times bloodline against every one of codestats, mezura, scc and tokei that is installed, on the same source files from ripgrep, React and Kubernetes. Needs about 750 MB of disk space.

## What a line is

- **Blank**: only whitespace, also inside a comment or a string.
- **Code**: at least one character outside comments. Strings are code, so docstrings and heredocs are too. A `#!` line is code.
- **Comment**: everything else.

`tokei` and `scc` count a blank line inside a block comment as a comment, so their split differs there.
Vue, HTML and similar files count as one language, but their scripts and styles are read by the right rules.

## How it works

1. `masks.blood` turns each 64 bytes into three bitmaps with SIMD: newlines, non-whitespace, and bytes that may start or end a token.
2. `lexer.blood` jumps between those candidates and clears comments from the code bitmap.
3. Lines are counted from the bitmaps with one addition per 64 bytes.
4. `scan.blood` walks directories and counts files on all cores, sharing work when one runs dry.
5. On Apple Silicon only the fast cores start. The others join while workers wait for the disk.

To add a language, describe its tokens in `grammar.blood` and add a row to `languages.blood`.
