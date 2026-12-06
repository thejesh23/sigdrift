# sigdrift on CPython main, every night

Written by [`.github/workflows/cpython-nightly.yml`](https://github.com/thejesh23/sigdrift/blob/main/.github/workflows/cpython-nightly.yml)
on `main`. Each night it builds CPython's `main` branch, runs sigdrift on its
docs with that build, and commits here:

- `history.jsonl`: one line per night with the CPython and sigdrift commits
  and the counts per code, plus how many findings are new or gone since the
  night before.
- `latest.json`: the last night's findings, which the next night compares
  against.

New findings in the default codes (SD001, SD003, SD004) open an issue labelled
`cpython-nightly`. Each one is either new drift in CPython's docs or a false
alarm in sigdrift; record which on the issue before closing it.
