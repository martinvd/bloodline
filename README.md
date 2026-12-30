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

This times bloodline and whichever of codestats, mezura, scc and tokei are installed. They all count the same source files from ripgrep, React and Kubernetes. The benchmark needs about 750 MB of disk space.

## What a line is

- A **blank** line has only whitespace, even inside a comment or a string.
- A **code** line has at least one non-whitespace character outside comments. Strings are code, so docstrings and heredocs are too. A `#!` line is code.
- Every other line is a **comment**.

`tokei` and `scc` count a blank line inside a block comment as a comment, so their split differs there.
Vue, HTML and similar files count as one language. bloodline still reads their scripts by JavaScript or TypeScript rules and their styles by CSS or SCSS rules.

## How it works

1. `masks.blood` turns each 64 bytes into three bitmaps with SIMD: newlines, non-whitespace, and bytes that may start or end a token.
2. `lexer.blood` checks only the bytes marked in the third bitmap and clears comments from the second.
3. `masks.blood` then counts lines from the bitmaps with one addition per 64 bytes.
4. `scan.blood` walks directories and counts files in parallel. When a thread has no work left, the others give it some of theirs.
5. It starts at most four threads. It adds more, up to one per core, while there are more than eight unfinished jobs per thread. On Apple Silicon it goes above one thread per fast core only while threads wait for the disk.
6. While files come from the disk, each thread opens up to twelve files at a time and asks the operating system to load them in the background.

To add a language, describe its tokens in `grammar.blood` and add a row to `languages.blood`.
