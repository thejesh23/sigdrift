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

It runs as a command-line tool, a Sphinx extension, a pre-commit hook or a
GitHub Action, and reads both reStructuredText and MyST Markdown. It can also
check [translations](#translations) of the docs. On CPython's own docs it finds
213 mismatches in under a second.

## Install

```console
$ pip install sigdrift
```

Python 3.11 or later, no dependencies. Install it in the same environment as
the package whose docs you're checking: sigdrift imports it to read the real
signatures.

## Quick start

Say `mypkg` has `def loads(value, *, fmt=None)`, and `docs/api.rst` says:

```rst
.. module:: mypkg

.. function:: loads(data, *, fmt=None)
```

```console
$ pip install -e . sigdrift
$ sigdrift docs/
docs/api.rst:3: SD001 mypkg.loads: 'data' is not accepted as a keyword; the real name is 'value'
1 finding(s) in 1 checked signature(s); 0 unresolved, 0 without a signature
```

It exits 1 while there are findings. Fix the docs, or, if a name is
deliberate, put `.. sigdrift: ignore data` on the line above the directive.

If your pages never say which module they document (no `.. module::` or
`.. currentmodule::`, often because `conf.py` sets it), tell sigdrift:
`sigdrift docs/ --default-module mypkg`, or `default-module = "mypkg"` in
`[tool.sigdrift]` ([Configuration](docs/reference.md#configuration)).

| Code | Meaning | Default |
|---|---|---|
| SD001 | The parameter exists, but under a different name | on |
| SD002 | The parameter is positional-only, but the docs don't show `/` | off |
| SD003 | The callable has no such parameter | on |
| SD004 | A `:param` field names a parameter the callable doesn't have | on |
| SD005 | A translation changed or dropped a parameter name ([`sigdrift translations`](#translations)) | on |
| SD006 | The parameter is keyword-only, but the docs don't show `*` before it | off |

Running it on CPython's own docs? See [docs/cpython.md](docs/cpython.md).

## Already have many findings?

Accept today's findings with a baseline, so only new drift fails:

```console
$ sigdrift docs/ --baseline sigdrift-baseline.json --update-baseline
$ sigdrift docs/ --baseline sigdrift-baseline.json
```

On CPython's docs this accepts all 213 findings, and the next run passes.

## Run it automatically

**Sphinx**: add one line to `conf.py`, and each finding becomes a build
warning, so `-W` fails the build:

```python
extensions = [..., "sigdrift.sphinxext"]
```

**pre-commit**: runs when Python, RST or Markdown files change:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/thejesh23/sigdrift
    rev: v1.0.5
    hooks:
      - id: sigdrift
        args: [docs/]
```

**GitHub Actions**: after installing your package, annotates each finding in
the pull request:

```yaml
      - uses: thejesh23/sigdrift@v1.0.5
        with:
          paths: docs/
          baseline: sigdrift-baseline.json  # optional: fail only on new drift
```

## Translations

`sigdrift translations` checks gettext `.po` files against the English pages
they translate. A parameter written as `*weights*` must stay `*weights*`:
translated (`*poids*`), misspelled (`*scrict*`) or dropped, the reader no
longer knows which argument is meant. Nothing is imported.

```console
$ sigdrift translations python-docs-fr --source cpython/Doc
python-docs-fr/library/random.po:349: SD005 *weights* (a parameter) is *poids* in the translation; parameter names are kept as they are
```

On the French and Spanish translations of Python's docs it flags 117 and 150
messages. Of 46 checked by hand, 45 were real: typos (`*scrict*`,
`*unixform*`), translated names (`*poids*`, `*norma*`) and dropped names.

In CI, the GitHub Action runs it with `command: translations` and `source:`
([setup](https://github.com/thejesh23/sigdrift/blob/main/docs/reference.md#translations-in-github-actions)).

## Results on real projects

| Project | Signatures checked | Findings | Status |
|---|---|---|---|
| CPython 3.15.2 docs | 3,714 | 213 | 0.6 seconds; the Sphinx extension reports the same 213 |
| cryptography 51.0.1 | 465 | 13 reported, plus 14 where the Rust code differs from its own type stubs | [reported](https://github.com/pyca/cryptography/issues/16135), [fixed](https://github.com/pyca/cryptography/pull/16136) |
| aiohttp 3.14.5 | 183 | 9 reported | [reported](https://github.com/aio-libs/aiohttp/issues/14604), [fix open](https://github.com/aio-libs/aiohttp/pull/14605) |
| h5py 3.16.0 | 54 | 9 reported | [reported](https://github.com/h5py/h5py/issues/3045), [fixed](https://github.com/h5py/h5py/pull/3046) |
| pyserial 3.5 | 40 | 5 reported | [reported](https://github.com/pyserial/pyserial/issues/897), [fix open](https://github.com/pyserial/pyserial/pull/898) |
| distlib (main) | 67 | 13 reported | [reported](https://github.com/pypa/distlib/issues/325), [fixed](https://github.com/pypa/distlib/pull/326) |
| psutil 7.2.2 | 26 | 2 | already fixed on psutil's `master` |

CPython: its 3.15.2 docs checked with Python 3.15.2, with
`--alias asyncio.loop=asyncio.SelectorEventLoop`, with sigdrift 1.0.5. For the
other projects, "reported" counts the findings filed upstream when they were
found; later sigdrift versions find a few more (SD004, and names that only
bind through `**kwargs`), listed in
[docs/validation.md](https://github.com/thejesh23/sigdrift/blob/main/docs/validation.md).

In a scan of 16 popular projects, 10 had no findings, mostly because their API
docs are generated from the code.

Each of these CPython findings raises `TypeError` when called as documented:
`inspect.signature(callable=)`, `asyncio.run(coro=)`, `plistlib.loads(data=)`,
`logging.makeLogRecord(attrdict=)`, `urllib.parse.urlunsplit(parts=)` and
`unittest.TestCase.assertIs(first=, second=)`.

## More

The [reference](https://github.com/thejesh23/sigdrift/blob/main/docs/reference.md)
covers every setting, the full pre-commit and GitHub Actions setups, the Sphinx
settings, baselines, ignore comments, how matching works and its limits.

How sigdrift is [validated](https://github.com/thejesh23/sigdrift/blob/main/docs/validation.md):
unit tests on Linux, macOS and Windows with Python 3.11 to 3.15; on 42
projects plus CPython, every keyword decision it could cross-check (8,445)
matched an independent check of the code; on 5,000 generated pages its
parsers read every signature exactly as Sphinx does; and it caught 62 of 76
real parameter-name fixes made to CPython's docs in the past year. The page
also says what these checks don't show.

Within 1.x, options, settings, codes, exit statuses, output formats and
baselines stay compatible; see [Compatibility](https://github.com/thejesh23/sigdrift/blob/main/docs/reference.md#compatibility).
Report security issues privately: [security policy](https://github.com/thejesh23/sigdrift/blob/main/SECURITY.md).

[Changelog](https://github.com/thejesh23/sigdrift/blob/main/CHANGELOG.md) · MIT licensed.
