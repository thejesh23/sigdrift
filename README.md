# sigdrift

Find parameter names in hand-written Sphinx docs (reStructuredText or MyST
Markdown) that the real function rejects as keywords.

```rst
.. function:: loads(data, *, fmt=None, dict_type=dict, aware_datetime=False)
```

```python
>>> plistlib.loads(data=b"...")
TypeError: loads() got an unexpected keyword argument 'data'
```

The docs say `data`; the code says `value`. Anyone who copies the name from
the docs, including a code assistant, gets a `TypeError`. Docstring linters
such as docsig and pylint's `docparams` don't see this, because the signature
lives in an `.rst` or MyST `.md` file and not in a docstring. sigdrift reads those
directives, imports what they describe and asks Python whether each
documented keyword would bind.

```console
$ python -m sigdrift Doc/library/plistlib.rst
Doc/library/plistlib.rst:85: SD001 plistlib.loads: 'data' is not accepted as a keyword; the real name is 'value'
1 finding(s) in 5 checked signature(s); 0 unresolved, 0 without a signature
```

## Install

```console
pip install sigdrift
```

Python 3.11 or later, no dependencies. Install it into the same environment as
the package whose docs you are checking.

## Usage

Run sigdrift **with the interpreter whose packages the docs describe**, since
it imports them to read their real signatures:

```console
python -m sigdrift docs/                # folders are searched for *.rst and *.md
python -m sigdrift docs/api.rst --format json
python -m sigdrift docs/ --format github   # annotations in GitHub Actions
```

It exits 1 when there are findings, so it can gate CI. A
[pre-commit](https://pre-commit.com) hook is included (`id: sigdrift`).

| Code | Meaning | Default |
|---|---|---|
| SD001 | The docs name a parameter that exists under another, keyword-passable name | on |
| SD002 | The docs imply a keyword, but the real parameter is positional-only and the docs don't show `/` | off |
| SD003 | The docs name a parameter the callable does not have | on |

SD002 is opt-in (`--select SD001,SD002,SD003`): many C functions are
positional-only and their docs predate the `/` notation, so it is a much
larger, separate cleanup.

### In a Sphinx build

Add the extension to `conf.py`, and every Sphinx build reports findings as
warnings at their file and line:

```python
extensions = [..., "sigdrift.sphinxext"]
```

```console
api.rst:12: WARNING: SD001 mypkg.loads: 'data' is not accepted as a keyword; the real name is 'value' [sigdrift.SD001]
```

- `sphinx-build -W` turns findings into a failed build.
- `suppress_warnings = ["sigdrift.SD003"]` silences one code.
- The settings mirror `[tool.sigdrift]`: `sigdrift_select`, `sigdrift_ignore`,
  `sigdrift_include_brackets`, `sigdrift_skip_modules`, `sigdrift_aliases`.
- Only pages Sphinx reads are checked, so an incremental build checks only
  the pages that changed.
- With `myst_parser` enabled, Markdown pages are checked too (any suffix that
  `source_suffix` maps to `markdown`).

Sphinx 7.3 or later. `pip install "sigdrift[sphinx]"` installs it if you
don't have it.

### Options and configuration

```toml
[tool.sigdrift]
paths = ["Doc"]
select = ["SD001", "SD003"]
# fnmatch patterns over "module.name" or "module.name:param"
ignore = [
    "urllib.parse.urlsplit:urlstring",   # name chosen on purpose
    "decimal.*",
]
include-brackets = false     # also check old-style [optional] parameters
skip-modules = ["myapp.gui"] # never import these
aliases = { "asyncio.loop" = "asyncio.SelectorEventLoop" }  # doc-only names
```

To silence one directive where it is written, put a comment directly above
it. Sphinx doesn't render comments:

```rst
.. sigdrift: ignore urlstring
.. function:: urlsplit(urlstring, scheme='', allow_fragments=True)
```

In MyST, use `% sigdrift: ignore urlstring` or `<!-- sigdrift: ignore urlstring -->`.

`.. sigdrift: ignore` with no names skips the whole signature. The comment
applies only to the directive right after it (blank lines in between are fine).

Each setting has a command-line flag: `--select`, `--ignore`, `--include-brackets`,
`--skip-module`, `--alias OLD=NEW`, `--config`. Use `-v` to list what could not
be checked.

## How it works

1. Each `function`, `method`, `class`, `exception`, `classmethod`,
   `staticmethod` and coroutine directive is read along with its signature
   lines, tracking `module` / `currentmodule` and nested classes. In MyST
   files these are fenced blocks (```` ```{function} ```` or `:::{function}`),
   classes nest by fence length, and `{eval-rst}` blocks are read as RST.
   Plain code fences are skipped.
2. The documented parameter list is parsed, including `/`, `*`, defaults that
   contain commas, and the old `foo(a[, b])` bracket notation.
3. The documented name is imported, and every parameter the docs present as
   passable by keyword is tested with
   `inspect.signature(obj).bind_partial(name=...)`. Nothing is called.

It stays quiet when the docs are describing positions rather than keywords:
parameters absorbed by a real `*args`, bracketed parameters (unless
`--include-brackets`), a leading `self`/`cls`, and `.. class:: Name(Base)`
directives that list base classes.

Limits:

- Importing a module runs its import-time code. Use `skip-modules` for anything
  with side effects. `antigravity` and `this` are skipped by default.
- Names that don't import on this machine (platform-only modules, missing C
  extensions) are reported as *unresolved* and never guessed. A missing `lzma`
  is not silently replaced by `builtins.open`.
- Some C callables have no introspectable signature; those are counted, not
  checked.
- Not every finding is a bug. Sometimes a descriptive name is chosen on purpose
  (CPython's `urlsplit(urlstring)` signals "str or bytes"). Check the history,
  then add an `ignore` entry.

## Case study: CPython's documentation

Run against `Doc/` from a CPython main checkout of November 2026 (plus one
docs commit fixing the `email.utils` names), with the interpreter built from
the same commit:

| | |
|---|---|
| `.rst` files / callable signatures found | 576 / 7,862 |
| Signatures checked | 3,187 |
| Findings (SD001 + SD003) | 185 (182 + 3), in 162 callables across 63 files |
| Additional SD002 (positional-only without `/`) | 540 |
| Run time | about 1 second |

The numbers use `--alias asyncio.loop=asyncio.SelectorEventLoop`, since the
docs describe event loop methods on a name that doesn't exist at runtime.
Building the same docs with the Sphinx extension turned on gives exactly the
same 185 findings as build warnings.

Examples, each confirmed to raise `TypeError` when called as documented:
`inspect.signature(callable=)`, `asyncio.run(coro=)`,
`plistlib.loads(data=)`, `logging.makeLogRecord(attrdict=)`,
`urllib.parse.urlunsplit(parts=)`, `unittest.TestCase.assertIs(first=, second=)`.

A few are deliberate, like `copy.copy(obj)` and `urlsplit(urlstring)`, and
belong in an `ignore` list rather than a docs change.

## Case study: psutil

psutil's API reference is hand-written RST. Checked with psutil 7.2.2 from
PyPI against the docs at the `release-7.2.2` tag, on macOS:

| | |
|---|---|
| Callable directives found | 90 |
| Signatures checked | 26 |
| Findings | 2 |
| Unresolved | 6 (Linux- and Windows-only APIs, not guessed) |

Both findings are real, and each raises `TypeError` when called as documented:

| Docs | Code |
|---|---|
| `TimeoutExpired(seconds, pid=None, name=None, msg=None)` | no `msg` parameter (SD003) |
| `Process.send_signal(signal)` | `send_signal(self, sig)` (SD001) |

The psutil maintainers had already fixed both in the reorganised docs on
`master`, after 7.2.2 was released.

## License

MIT
