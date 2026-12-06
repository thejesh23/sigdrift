# sigdrift

[![PyPI](https://img.shields.io/pypi/v/sigdrift)](https://pypi.org/project/sigdrift/)
[![Python](https://img.shields.io/pypi/pyversions/sigdrift?cacheSeconds=3600)](https://pypi.org/project/sigdrift/)
[![CI](https://github.com/thejesh23/sigdrift/actions/workflows/ci.yml/badge.svg)](https://github.com/thejesh23/sigdrift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/pypi/l/sigdrift)](https://github.com/thejesh23/sigdrift/blob/main/LICENSE)

Catch parameter names in hand-written Sphinx docs that don't match the code.

```rst
.. function:: loads(data, *, fmt=None, dict_type=dict, aware_datetime=False)
```

```python
>>> plistlib.loads(data=b"...")
TypeError: loads() got an unexpected keyword argument 'data'
```

Python's docs say `data`; the code says `value`. Anyone who copies the name
from the docs, including a code assistant, gets a `TypeError`. Docstring
linters don't see this, because the signature lives in an `.rst` or MyST `.md`
file, not in a docstring. sigdrift reads those signatures, imports what they
describe and checks whether Python would accept each documented name as a
keyword argument.

```console
$ sigdrift Doc/library/plistlib.rst
Doc/library/plistlib.rst:85: SD001 plistlib.loads: 'data' is not accepted as a keyword; the real name is 'value'
1 finding(s) in 5 checked signature(s); 0 unresolved, 0 without a signature
```

It runs as a command-line tool, a Sphinx extension or a pre-commit hook, and
reads both reStructuredText and MyST Markdown. On CPython's own docs it finds
185 mismatches in about a second.

## Install

```console
$ pip install sigdrift
```

Python 3.11 or later, no dependencies. sigdrift imports your package to read
its real signatures, so install it in the same environment as that package.

## Quick start

Say your package `mypkg` has this function:

```python
def loads(value, *, fmt=None): ...
```

and `docs/api.rst` documents it as:

```rst
.. module:: mypkg

.. function:: loads(data, *, fmt=None)
```

From your project's root:

```console
$ pip install -e . sigdrift
$ sigdrift docs/
docs/api.rst:3: SD001 mypkg.loads: 'data' is not accepted as a keyword; the real name is 'value'
1 finding(s) in 1 checked signature(s); 0 unresolved, 0 without a signature
```

Each finding gives the file and line, a code, the documented name and what
the code calls it. The exit status is 1 while there are findings and 0 when
there are none.

Then either fix the docs (`loads(value, *, fmt=None)`), or, if the documented
name is deliberate, silence it with a comment (see Configuration).

## What it reports

| Code | Meaning | Default |
|---|---|---|
| SD001 | The parameter exists, but under a different name | on |
| SD002 | The parameter is positional-only, but the docs don't show `/` | off |
| SD003 | The callable has no such parameter | on |

SD002 is off by default: many C functions are positional-only and their docs
predate the `/` notation, which makes it a much larger, separate cleanup.
Turn it on with `--select SD001,SD002,SD003`.

The summary line also counts two kinds of signatures it could not check:

- **unresolved**: the documented name could not be imported on this machine,
  for example a platform-only module or a name that exists only in the docs.
  sigdrift never guesses a substitute.
- **without a signature**: the object was imported, but Python can't
  introspect its signature (some C functions).

Run with `-v` to list them.

## Adopt it on an existing project

A large project may have many findings on day one. Instead of fixing them all
first, record them as accepted and fail only on new drift:

```console
$ sigdrift Doc --baseline sigdrift-baseline.json --update-baseline
wrote 182 baseline entries (185 finding(s)) to sigdrift-baseline.json
$ sigdrift Doc --baseline sigdrift-baseline.json
0 finding(s) in 3187 checked signature(s); 995 unresolved, 236 without a signature; 185 more accepted by the baseline
```

That's CPython's docs: all 185 existing findings accepted, so the next run
passes and only new drift fails.

Commit `sigdrift-baseline.json`. Findings in it are matched by documented
name, parameter and code, not by line, so ordinary docs edits don't bring
them back. When one is fixed, sigdrift says the entry no longer occurs, and
`--update-baseline` drops it. Set `baseline = "sigdrift-baseline.json"` in
`[tool.sigdrift]`, or `sigdrift_baseline` in `conf.py`, so every run uses it.

## Run it automatically

### pre-commit

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/thejesh23/sigdrift
    rev: v0.4.0
    hooks:
      - id: sigdrift
        args: [docs/]
```

The hook runs whenever Python, RST or Markdown files change, so it catches a
parameter renamed in code as well as an edited signature in the docs. It runs
`sigdrift` from your own environment, so install your package, sigdrift and
pre-commit together: `pip install -e . sigdrift pre-commit`.

### GitHub Actions

```yaml
# .github/workflows/docs-signatures.yml
name: Docs signatures

on: [push, pull_request]

jobs:
  sigdrift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: pip install -e . sigdrift
      - run: sigdrift docs/ --format github
```

The job fails while there are findings, and `--format github` shows each one
as an annotation on its docs line in the pull request. If your docs cover
platform-specific APIs, run the job on each platform you support: names that
don't exist on the runner are unresolved, not checked.

### Sphinx build

```python
# conf.py
extensions = [..., "sigdrift.sphinxext"]
```

Each finding becomes a build warning at its file and line:

```console
/path/to/docs/api.rst:3: WARNING: SD001 mypkg.loads: 'data' is not accepted as a keyword; the real name is 'value' [sigdrift.SD001]
```

- `sphinx-build -W` fails the build on findings.
- `suppress_warnings = ["sigdrift.SD003"]` silences one code.
- The settings are `sigdrift_select`, `sigdrift_ignore`,
  `sigdrift_include_brackets`, `sigdrift_skip_modules`, `sigdrift_aliases` and
  `sigdrift_baseline` (relative to `conf.py`),
  with the same meaning as in Configuration.
- With `myst_parser` enabled, Markdown pages are checked too.
- Incremental builds only check the pages that changed.

Needs Sphinx 7.3 or later (`pip install "sigdrift[sphinx]"`). The
`[sigdrift.SD001]` suffix is added by Sphinx 8 and later.

## Configuration

Settings go in `pyproject.toml`:

```toml
[tool.sigdrift]
paths = ["docs"]
select = ["SD001", "SD003"]
# Patterns (fnmatch) over "module.name" or "module.name:param".
ignore = [
    "mypkg.loads:data",   # documented name chosen on purpose
    "mypkg.legacy.*",
]
include-brackets = false               # also check old-style foo(a[, b]) parameters
skip-modules = ["mypkg.gui"]           # never import these
aliases = { "mypkg.loop" = "mypkg.events.EventLoop" }  # names the docs use that don't exist at runtime
baseline = "sigdrift-baseline.json"    # accepted findings, relative to this file
```

To silence one signature where it is written, put a comment directly above it.
Sphinx doesn't render comments.

```rst
.. sigdrift: ignore data
.. function:: loads(data, *, fmt=None)
```

In MyST, write `% sigdrift: ignore data` or `<!-- sigdrift: ignore data -->`.
With no names, the comment skips the whole signature. It applies only to the
directive right after it.

Command-line options:

| Option | Does |
|---|---|
| `PATHS` | `.rst`/`.md` files or folders to check (default: `paths`) |
| `--select CODES` | comma-separated codes to report |
| `--ignore PATTERN` | like `ignore`; repeatable |
| `--include-brackets` | like `include-brackets` |
| `--skip-module MODULE` | like `skip-modules`; repeatable |
| `--alias OLD=NEW` | like `aliases`; repeatable |
| `--format text\|json\|github` | output format (default `text`) |
| `--config FILE` | read settings from another `pyproject.toml` |
| `--baseline FILE` | like `baseline` |
| `--update-baseline` | write all current findings to the baseline file |
| `-v`, `--verbose` | also list what could not be checked |

Folders are searched for `.rst` and `.md` files. Hidden folders, `_build`,
`build`, `node_modules` and `site-packages` are skipped.

## How it works

1. It reads each `function`, `method`, `class`, `exception`, `classmethod`,
   `staticmethod` and `abstractmethod` directive, plus their `coroutine…` and
   `awaitable…` variants, following `module` / `currentmodule` and nested
   classes. In MyST it reads
   the same directives as fenced blocks, and `{eval-rst}` blocks as RST.
2. It parses the documented parameters, including `/`, `*`, defaults and the
   old `foo(a[, b])` notation.
3. It imports the documented object and tests each parameter the docs present
   as a keyword with `inspect.signature(obj).bind_partial(name=...)`. Nothing
   is called.

It stays quiet where the docs describe positions rather than keywords:
parameters taken by a real `*args`, bracketed parameters (unless
`include-brackets`), a leading `self` or `cls`, and `.. class:: Name(Base)`
lines that list base classes.

**Limits**

- Importing a module runs its import-time code. List modules with side effects
  in `skip-modules`. A few, such as `antigravity` and `this`, are skipped by
  default.
- Results depend on the machine: names that don't import there are
  unresolved, not checked.
- Not every finding is a bug. A descriptive name is sometimes chosen on
  purpose; CPython's `urlsplit(urlstring)` signals "str or bytes". Check the
  project's history, then add an `ignore` entry.

## Results on real projects

| Project | Signatures checked | Findings | Notes |
|---|---|---|---|
| CPython docs (Nov 2026) | 3,187 | 185 | about 1 second; the Sphinx extension reports the same 185 |
| psutil 7.2.2 | 26 | 2 | both already fixed on psutil's `master` |

Each of these CPython findings raises `TypeError` when called as documented:
`inspect.signature(callable=)`, `asyncio.run(coro=)`, `plistlib.loads(data=)`,
`logging.makeLogRecord(attrdict=)`, `urllib.parse.urlunsplit(parts=)` and
`unittest.TestCase.assertIs(first=, second=)`. The CPython run used
`--alias asyncio.loop=asyncio.SelectorEventLoop`, because the docs describe
event loop methods on a name that doesn't exist at runtime.

## Changelog and license

See [CHANGELOG.md](https://github.com/thejesh23/sigdrift/blob/main/CHANGELOG.md).
MIT licensed.
