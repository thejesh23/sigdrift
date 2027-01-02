# Using sigdrift on CPython's docs

How to run sigdrift on CPython's own documentation, locally and in CI. Every
file and command here was tested on CPython `main` (3.16.0a3, commit
`4941cef`) on 24 December 2026, with sigdrift 1.0.6. This page describes a setup; it is not a
proposal that CPython adopts it.

## Use the interpreter built from the same checkout

sigdrift imports each documented module and compares the docs with the
code it finds. On CPython the code is the standard library of the
interpreter that runs sigdrift. Run it with a released Python and it
compares `main`'s docs with that release's standard library.

Measured on `main`'s docs on 20 December 2026: with the interpreter built
from the same commit, 199 findings in the default codes; with Python 3.15.2,
272. The extra ones are parameters that exist on `main` but not in 3.15,
reported as missing, and documented names new on `main` were not checked at
all.

So run sigdrift where CPython's CI already builds CPython: the doctest job
in `.github/workflows/reusable-docs.yml`, which builds `./python` and makes
the docs virtualenv with it (`make -C Doc/ PYTHON=../python venv`). A docs
build with a released Python, such as the HTML job, is the wrong place.

## Settings

CPython has no `pyproject.toml` at its root. Put the settings in
`Doc/sigdrift.toml` and pass it with `--config`; paths in it are relative
to its folder:

```toml
# Settings for sigdrift (https://github.com/thejesh23/sigdrift), which checks
# that the parameter names in the docs are the real keyword names.
[tool.sigdrift]
paths = ["."]
# Pages without a module directive document builtins.
default-module = "builtins"
# The docs describe event loop methods on a class that exists only there.
aliases = { "asyncio.loop" = "asyncio.SelectorEventLoop" }
# Names documented on purpose, or not fixed yet.
baseline = "sigdrift-baseline.json"
```

Leave out the `baseline` line until the baseline file exists (step 2 below).

## Running it

From `Doc/`, with sigdrift installed in the docs virtualenv made from
`../python` (add `sigdrift` to the requirements it installs):

```console
$ venv/bin/python -m sigdrift --config sigdrift.toml
0 finding(s) in 3287 checked signature(s); 938 unresolved, 235 without a signature; 199 more accepted by the baseline
```

It takes about a second. As a `make` target in `Doc/Makefile`:

```make
.PHONY: check-signatures
check-signatures:
	$(VENVDIR)/bin/python -m sigdrift --config sigdrift.toml $(SIGDRIFT_ARGS)
```

The unresolved count depends on the platform: names of modules this build
does not have (Windows-only modules on Linux, a missing optional extension)
are not checked, and their baseline entries are kept. The number above is
from macOS; the CI job runs on Linux.

## Introducing it in CI

In the doctest job, after the docs virtualenv is made:

```yaml
      - name: Check parameter names in the docs
        run: make -C Doc/ check-signatures SIGDRIFT_ARGS="--format github"
```

Then in three steps:

1. **Report only.** Add `--exit-zero`. Findings show as warnings on the
   pull request, and nothing fails. This is how CPython introduced its
   stricter docs build.
2. **Accept today's findings** in a baseline:
   `venv/bin/python -m sigdrift --config sigdrift.toml --update-baseline`,
   then commit `Doc/sigdrift-baseline.json` and add the `baseline` line to
   the settings. On `main` it held 190 entries for 199 findings. The file is
   sorted and the same on every run.
3. **Fail on new drift.** Remove `--exit-zero`. A pull request that adds a
   mismatch then fails, with an annotation on the line:

```console
library/shutil.rst:55: SD001 shutil.copyfile: 'follow_links' is not accepted as a keyword; the real name is 'follow_symlinks'
```

When an entry is fixed, the run says so ("1 baseline entry no longer
occurs") and `--update-baseline` drops it. It does not fail.

## What it does and does not check

- **Default codes** SD001 (renamed), SD003 (no such parameter) and SD004
  (`:param` fields). These enforce that a documented keyword works, which
  CPython has no written rule about; some names are kept on purpose (the
  `urllib.parse` functions document `urlstring` for `url`, to say that str
  or bytes are accepted). Those belong in the baseline, or in an ignore
  comment above the directive (`.. sigdrift: ignore urlstring`).
- **SD002 and SD006**, off by default, check the rule CPython's style guide
  does have: show `/` and `*` where the code has them. On `main`, SD002
  reports 736 positional-only parameters shown without `/`, and SD006
  reports 20 keyword-only parameters shown without `*`.
- A callable that takes `**kwargs` accepts any keyword, so a wrong name
  there is not reported (`json.dumps` passes its keywords on).
- Signatures inside `autofunction` and other autodoc directives are not
  checked; CPython writes almost none.

See the [reference](reference.md) for every option, and
[validation](validation.md) for how sigdrift's results on CPython were
checked.
