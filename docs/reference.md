# sigdrift reference

Everything beyond the [README](../README.md): finding codes, baselines, each
way to run sigdrift, every setting, and how it decides.

## Contents

- [Finding codes and the summary line](#finding-codes-and-the-summary-line)
- [Baselines](#baselines)
- [pre-commit](#pre-commit)
- [GitHub Actions](#github-actions)
- [Sphinx extension](#sphinx-extension)
- [Configuration](#configuration)
- [Ignore comments](#ignore-comments)
- [Translations](#translations)
- [Command-line options](#command-line-options)
- [How it works](#how-it-works)
- [Limits](#limits)
- [Compatibility](#compatibility)

## Finding codes and the summary line

| Code | Meaning | Default |
|---|---|---|
| SD001 | The parameter exists, but under a different name | on |
| SD002 | The parameter is positional-only, but the docs don't show `/` | off |
| SD003 | The callable has no such parameter | on |
| SD004 | A `:param` field names a parameter the callable doesn't have | on |
| SD006 | The parameter is keyword-only, but the docs don't show `*` before it | off |

SD002 is off by default: many C functions are positional-only and their docs
predate the `/` notation, which makes it a much larger, separate cleanup.
Turn it on with `--select SD001,SD002,SD003,SD004`.

SD006 is the other half of that rule, and off by default too: a parameter
that the code makes keyword-only, shown where a reader could pass it by
position (`relative_to(other, walk_up=False)` for `def relative_to(self,
other, *, walk_up=False)`), so `p.relative_to(q, True)` fails. It stays
quiet when the callable takes `*args` (a value passed by position goes
there) and behind a wrapper that takes `*args` itself, which may still
accept the old positional call. CPython's documentation style guide asks
for both markers ([Function signatures](https://devguide.python.org/documentation/style-guide/#function-signatures));
on CPython's `main` SD006 reports 20 parameters in 7 signatures.

SD004 reads the fields in a directive's body: `:param name:`,
`:param type name:`, `:type name:`, `:keyword name:` and Sphinx's other
spellings (`arg`, `argument`, `kwarg`, `kwparam`, `parameter`, `paramtype`).
It catches the half-done rename, where the signature line was fixed and its
`:param` was not:

```rst
.. function:: loads(value, *, fmt=None)

   :param bytes data: The input.
```

```console
docs/api.rst:5: SD004 mypkg.loads: ':param data:' names no parameter; the real name is 'value'
```

A name the signature line also documents is left to SD001 and SD003, so each
mistake is reported once. Fields are fine on callables that take `*args` or
`**kwargs` (they often describe what those take), and for positional-only
parameters, whose names aren't part of the API. When the object can't be
imported, a field is still reported if the documented signature has no
`*args`, `**kwargs` or `...` and never mentions the name: the docs then
disagree with themselves.

The summary line also counts the signatures it could not check:

- **unresolved**: the documented name could not be imported on this machine,
  for example a platform-only module, a module whose import fails, or a name
  the module doesn't have. sigdrift never guesses a substitute.
- **without a signature**: the object was imported, but Python can't
  introspect its signature (some C functions), or it is a method made by the
  project's own descriptor, which gives an instance something else than the
  class (Twisted's `proxyForInterface`), or a function around a class that
  takes nothing (patsy's `scale`).
- **unparsable**: the signature text itself is broken, such as an unclosed
  quote or bracket. A signature that goes on in the next line without a
  backslash at the end of the first is one too: Sphinx cannot parse it
  either, and shows it as plain text.

Run with `-v` to list them; for unresolved names, `-v` also says why (the
import error, which module lacks the name, or that the page declares no
module). If no documented name could be found at all, sigdrift exits with
status 2 instead of passing, and says what to do by the reasons: install
the package in the Python running sigdrift, set `default-module` when the
pages declare no module, or map names that exist only in the docs with
`aliases`. When only some names on pages without a module are not found,
the summary suggests `default-module` too.

## Baselines

A large project may have many findings on day one. Instead of fixing them all
first, record them as accepted and fail only on new drift:

```console
$ sigdrift Doc --baseline sigdrift-baseline.json --update-baseline
wrote 204 baseline entries (213 finding(s)) to sigdrift-baseline.json
$ sigdrift Doc --baseline sigdrift-baseline.json
0 finding(s) in 3714 checked signature(s); 378 unresolved, 250 without a signature; 213 more accepted by the baseline
```

That's CPython's docs: all 213 existing findings accepted, so the next run
passes and only new drift fails.

- Commit `sigdrift-baseline.json`.
- Entries are matched by documented name, parameter and code, not by line, so
  ordinary docs edits don't bring them back. One entry can cover several
  findings, for example the same name documented on two lines.
- When an entry is fixed, sigdrift says it no longer occurs, and
  `--update-baseline` drops it. Entries for names this run couldn't check
  (not importable here, such as a Windows-only module on Linux) are kept and
  never reported as gone. So are entries for names not in the files of this
  run (pre-commit passes only the changed files; for translations, pages not
  in the run). An entry for a signature deleted from the docs is then never
  dropped; delete the file and run `--update-baseline` on all the docs to
  rebuild it. If nothing could be checked, `--update-baseline` refuses to
  change the file.
- Set `baseline = "sigdrift-baseline.json"` in `[tool.sigdrift]` (relative to
  that `pyproject.toml`), or `sigdrift_baseline` in `conf.py` (relative to
  `conf.py`), so every run uses it.

## pre-commit

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/thejesh23/sigdrift
    rev: v1.0.6
    hooks:
      - id: sigdrift
        args: [docs/]
```

- The hook runs whenever Python, RST or Markdown files change, so it catches a
  parameter renamed in code as well as an edited signature in the docs.
- It runs `sigdrift` from your own environment (`language: system`), so
  install your package, sigdrift and pre-commit together:
  `pip install -e . sigdrift pre-commit`.
- Drop `args` if `[tool.sigdrift]` sets `paths`.
- With `rev: v0.3.0`, add `files: \.(py|rst|md)$`; later versions don't need it.

## GitHub Actions

```yaml
# .github/workflows/docs-signatures.yml
name: Docs signatures

on: [push, pull_request]

jobs:
  sigdrift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.13"
      - run: pip install -e .
      - uses: thejesh23/sigdrift@v1.0.6
        with:
          paths: docs/
```

The job fails while there are findings, and each one shows as an annotation
on its docs line in the pull request. It checks code-only changes too: a
parameter renamed in code fails even if no docs file changed.

- **Install your package first**, in the same Python. sigdrift imports it to
  read the real signatures; if nothing can be imported, the job fails with
  exit status 2 rather than passing.
- **Inputs**: `paths` (files or folders, split like a shell command line, so
  quote a path with spaces), `baseline`,
  `args` (more options, such as `--select SD001,SD003 -v`), `python` (default
  `python`) and `working-directory`. Leave `paths` and `baseline` empty when
  `[tool.sigdrift]` sets them. `command: translations` and `source` check
  translations instead ([Translations in GitHub Actions](#translations-in-github-actions)).
- The action installs the sigdrift version of its tag (`@v1.0.6`).
- Platform-specific APIs are only checked where they exist: names missing on
  the runner are unresolved, not checked. Run the job on each platform you
  support to cover them.

The action imports your package from where it is installed, not from the
checkout, as the `sigdrift` command does. Without the action, the same in two
steps:

```yaml
      - run: pip install -e . sigdrift
      - run: sigdrift docs/ --format github
```

### Introducing it step by step

A check that fails on day one is hard to merge into a large project. Two
ways to start softer, which can be combined:

- **Report first:** `--exit-zero` (or `exit-zero = true`, or `args:
  --exit-zero` for the action) lists the findings and passes. With
  `--format github` they show as warnings on the pull request, not errors.
  CPython introduced its stricter docs build this way.
- **Fail on new drift only:** accept today's findings in a baseline (next
  section).

Remove `--exit-zero` once the baseline is in place.

### Adding it to a project with existing drift

Most docs already have some findings, so the first run would fail. Accept
them in a baseline, and the check fails only on new drift:

1. Run once locally, with your package installed:
   `sigdrift docs/ --baseline sigdrift-baseline.json --update-baseline`
2. Commit `sigdrift-baseline.json`.
3. Pass it to the action (`baseline: sigdrift-baseline.json`), or set
   `baseline = "sigdrift-baseline.json"` in `[tool.sigdrift]`.

From then on a pull request fails only if it adds a mismatch. Fix the old
entries when convenient: the run says when one no longer occurs, and
`--update-baseline` drops it. See [Baselines](#baselines).

## Sphinx extension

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
  `sigdrift_include_brackets`, `sigdrift_skip_modules`, `sigdrift_aliases`,
  `sigdrift_directives`,
  `sigdrift_default_module` and `sigdrift_baseline` (relative to `conf.py`),
  with the same meaning as in
  [Configuration](#configuration).
- With `myst_parser` enabled, Markdown pages are checked too.
- Incremental builds only check the pages that changed, so a rename in the
  code alone shows up only in a fresh build (`sphinx-build -E`).
- The documented package must be importable in the docs build. If your docs
  build doesn't install it, run the command line in your test environment
  instead. At the end of the build the extension logs how many signatures
  it checked, and warns if none of the documented names could be imported.
- A mistyped `sigdrift_reader`, an unknown code in `sigdrift_select`, an
  empty `sigdrift_select` (nothing is reported then) and an unknown kind in
  `sigdrift_directives` are warnings (codes may be lowercase).

Needs Sphinx 7.3 or later (`pip install "sigdrift[sphinx]"`). The
`[sigdrift.SD001]` suffix is added by Sphinx 8 and later.

### What the extension reads

The extension checks what Sphinx itself parsed, not the source text: it takes
each object's module and full name from Sphinx, so it never disagrees with
Sphinx about what the docs say. Only the parameter text is parsed by sigdrift,
from the exact signature Sphinx was given, so the rules and findings are the
command line's. Compared with the command line, it also checks:

- the few places where the command line does not read a directive, listed
  under [Limits](#what-the-command-line-reads-differently-from-sphinx);
- directives from other extensions, as long as they create Python objects;
- files pulled in with `.. include::`, with the including page's module and
  class (findings point at the included file);
- `:no-typesetting:` directives, like the others.

It skips what Sphinx couldn't parse either (a signature such as
`f(x):` with a stray colon) and signatures autodoc wrote from the code.
`.. sigdrift: ignore` comments work as on the command line, including inside
MyST `{eval-rst}` blocks. The extension takes a comment in any of its three
forms in any file; the command line takes only the RST form in an `.rst`
file.

A finding points at the line the directive is written on, as on the
command line. Sphinx's own line numbers are not always those of the file:
on a MyST page they can be a line or more too far down for a directive
inside another one, so there the extension looks the line up in the file.
Where it still differs from the command line:

- For a directive with several signatures, a finding about a later
  signature points at the directive's first line. On the command line it
  points at the signature's own line.
- In a cell of a `csv-table` Sphinx has only the line within the cell, and
  a finding points there.
- An ignore comment inside a cell of a grid table, a simple table or a
  `csv-table` is read by the command line, which reads the cell on its
  own. The extension looks at the whole line above the directive, which
  there holds the table's border or other cells too, and does not find it.

Set `sigdrift_reader = "source"` to use the command line's RST and MyST
parsers instead.

## Configuration

Settings go in `pyproject.toml`:

```toml
[tool.sigdrift]
paths = ["docs"]
select = ["SD001", "SD003", "SD004"]
# Patterns (fnmatch) over "module.name" or "module.name:param".
ignore = [
    "mypkg.loads:data",   # documented name chosen on purpose
    "mypkg.legacy.*",
]
include-brackets = false               # also check old-style foo(a[, b]) parameters
exit-zero = false                      # list findings but pass (to introduce the check)
skip-modules = ["mypkg.gui"]           # never import these
aliases = { "mypkg.loop" = "mypkg.events.EventLoop" }  # names the docs use that don't exist at runtime
directives = { asyncfunction = "function" }  # the project's own directives, read as these kinds
baseline = "sigdrift-baseline.json"    # accepted findings, relative to this file
default-module = "mypkg"               # for docs pages with no module directive
suffixes = [".txt"]                    # also search folders for these, read as RST
```

`default-module` is for docs that never say which module a page documents
(no `.. module::` or `.. currentmodule::` directive). Without it, sigdrift
checks those names against Python's builtins, which is right for docs about
builtins (CPython's) but wrong for a package that has its own `all` or `any`.
When signatures were checked that way, the summary says so and suggests
`default-module`. Docs of builtins can say so explicitly with
`default-module = "builtins"`, which also silences the note.

`directives` is for a project that defines its own Python directives, as
curio does with `.. asyncfunction::`: sigdrift reads only the Python
domain's own, so map each of yours to the kind it documents (`function`,
`method`, `class`, `classmethod`, `staticmethod`, `exception` and the
others of the Python domain). The Sphinx extension takes the same mapping
as `sigdrift_directives`.

`aliases` covers names that exist only in the docs. For example, CPython's
docs describe event loop methods on `asyncio.loop`, which doesn't exist at
runtime; the CPython results in the README use
`--alias asyncio.loop=asyncio.SelectorEventLoop`.

Without `--config`, sigdrift reads the nearest `pyproject.toml` that has a
`[tool.sigdrift]` table, in the current folder or a parent folder. `paths` and
`baseline` are relative to that file's folder. Codes may be written in either
case.

With `--config`, a file that has no such table is used for nothing, and a
note on stderr says so.

Folders are searched for `.rst` and `.md` files. Hidden folders, `_build`,
`build`, `node_modules` and `site-packages` are skipped, except a `build`
folder with such files right in it: build output keeps its files in folders
of its own, and SQLAlchemy's docs are in `doc/build`. A file given twice
(directly and through its folder) is checked once. A folder with no files to
read is an error (exit status 2), usually a wrong path.

## Ignore comments

To silence one signature where it is written, put a comment directly above it.
Sphinx doesn't render comments.

```rst
.. sigdrift: ignore data
.. function:: loads(data, *, fmt=None)
```

In MyST, write `% sigdrift: ignore data` or `<!-- sigdrift: ignore data -->`.
The names cover the directive's `:param` fields too. With no names, the
comment skips the whole signature. It applies only to the
directive right after it. A reason may follow `--` or `#`:
`.. sigdrift: ignore data -- kept for backwards compatibility`.

## Translations

```console
$ sigdrift translations PO --source DOCS
```

`PO` is one or more folders of `.po` files, laid out like the English docs
(`library/os.po` translates `library/os.rst`, `library/os.path.po`
translates `library/os.path.rst`), or single `.po` files, matched by the end
of their path. `DOCS` is that English docs folder, for example a CPython
checkout's `Doc`. With Sphinx's default
`gettext_compact`, `library.po` translates every page in `library/`.

For each translated message whose English text writes a parameter as
`*name*` (a name from a signature or `:param:` field on that page), the
translation must keep it, as `*name*` or inside double backquotes
(` ``name`` `, ` ``n = 4`` `). Otherwise it's a finding:

| Code | Meaning |
|---|---|
| SD005 | A parameter name in the English text is changed or missing in the translation |

```console
library/configparser.po:762: SD005 *strict* (a parameter) is *scrict* in the translation; parameter names are kept as they are
library/stringprep.po:144: SD005 *code* (a parameter) is missing from the translation
```

- Where a language has no spaces between words, `*name*` needs a backslash
  and a space on each side that touches a letter (`\ *name*\ `). Without
  them docutils shows the asterisks, and the finding says so.
- The finding names the word the translation has instead only when that is
  clear: no other emphasized word was translated too, or the word is spelled
  like the parameter.
- Fuzzy and untranslated messages are skipped, and so is emphasis of words
  that aren't parameters on that page (`*mutable*`).
- Nothing is imported: only the English pages and the `.po` files are read.
- `--format`, `--baseline`, `--update-baseline` and `--exit-zero` work as
  for the docs check. A baseline entry names the message (by its English
  text) and the parameter, so a new mistake in another message still fails.
- No `[tool.sigdrift]` setting applies: those are for the docs check, and
  its baseline is another file. Pass `--baseline` on the command line.
- `-v` lists `.po` files with no English source, such as pages removed
  since the translation was made. Use the docs of the version you translate.
- A `.po` file is read in the charset its header declares.
- The exit status is 1 with findings, and 2 when a `.po` file can't be
  read or, in the folders given, no `.po` file matches an English page.
  `.po` files named one by one (as pre-commit or a changed-files job passes
  them) with no English page are only noted, with exit status 0:
  `sphinx.po` and pages removed since have none.

Known limit: a parameter name that the English text also uses as an ordinary
word (`*value*` in "the *value* of an object") is checked like a parameter.

### Translations in GitHub Actions

The action runs this check with `command: translations` (v0.13.0 and later).
Check out the English docs of the version you translate next to the
translation:

```yaml
name: Parameter names
on: [pull_request]
jobs:
  sigdrift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/checkout@v7
        with:
          repository: python/cpython
          ref: "3.14"            # the branch this translation follows
          path: cpython
          sparse-checkout: Doc   # only the docs
      - uses: actions/setup-python@v7
        with:
          python-version: "3.13"
      - uses: thejesh23/sigdrift@v1.0.6
        with:
          command: translations
          paths: .               # the .po files (the default)
          source: cpython/Doc
```

Each finding shows as an annotation on its `.po` line. `baseline` and `args`
work as for the docs check; `source` is required. No package needs to be
installed, since nothing is imported.

## Command-line options

| Option | Does |
|---|---|
| `PATHS` | `.rst`/`.md` files or folders to check (default: `paths`) |
| `--select CODES` | comma-separated codes to report |
| `--ignore PATTERN` | like `ignore`; repeatable |
| `--include-brackets` | like `include-brackets` |
| `--exit-zero` | like `exit-zero`: list findings, exit 0 |
| `--directive NAME=KIND` | like `directives`, one at a time; repeatable |
| `--skip-module MODULE` | like `skip-modules`; repeatable |
| `--alias OLD=NEW` | like `aliases`; repeatable |
| `--format text\|json\|github` | output format (default `text`) |
| `--config FILE` | read settings from another `pyproject.toml` |
| `--default-module MODULE` | like `default-module` |
| `--suffix .EXT` | like `suffixes`; repeatable |
| `--baseline FILE` | like `baseline` |
| `--update-baseline` | write all current findings to the baseline file (entries for codes not selected are kept) |
| `-v`, `--verbose` | also list what could not be checked |

Exit status:

| Status | Means |
|---|---|
| 0 | no findings (baselined ones don't count), or findings with `--exit-zero` |
| 1 | findings |
| 2 | a usage or input error (bad option or setting, unreadable file, no `.rst` or `.md` files in the paths given), or nothing could be checked because no documented name could be found (also with `--exit-zero`) |
| 3 | sigdrift itself failed; please report it |

What a documented module prints while it is imported goes to stderr, so it
never mixes with the findings or the JSON output.

If the reader of the output stops reading (`sigdrift docs/ | head`), sigdrift
stops writing; the exit status is still the one above.

## How it works

1. It reads each `function`, `method`, `class`, `exception`, `classmethod`,
   `staticmethod` and `abstractmethod` directive, plus their `coroutine…` and
   `awaitable…` variants, following `module` / `currentmodule`, a
   directive's own `:module:` option, and nested classes. In MyST it reads the same directives as fenced blocks
   (```` ```{function} ```` or `:::{function}`), classes nest by fence length,
   and `{eval-rst}` blocks are read as RST. Plain code fences are skipped.
2. It parses the documented parameters, including `/`, `*`, defaults and the
   old `foo(a[, b])` notation.
3. It imports the documented object and tests each parameter the docs present
   as a keyword with `inspect.signature(obj).bind_partial(name=...)`. Nothing
   is called. A name that binds only because of `**kwargs` is still reported
   when the parameter at its position is required and named differently, as
   with `assertRaises(exception)` for `(expected_exception, *args, **kwargs)`.
4. It reads the `:param` fields at the top level of each directive's body
   (not those of nested directives) and checks each name against the same
   real signature (SD004).

It stays quiet where the docs describe positions rather than keywords:
parameters taken by a real `*args`, bracketed parameters (unless
`include-brackets`), a leading `self` or `cls`, and `.. class:: Name(Base)`
lines that list base classes.

Rules for some callables, each from real docs:

- **Stacked decorators.** A call binds against the outermost decorator that
  has parameters of its own and no `**kwargs`; one that passes everything
  on hands the keywords to what it wraps.
- **A class with both `__new__` and `__init__`.** When one takes anything
  (`*args, **kwargs`), the other one decides which keywords work.
- **A method only the metaclass has.** `.. method:: Plugin.describe`, for a
  class that does not define `describe` while its metaclass does, is
  unresolved: instances never see the metaclass's method, so the docs
  describe something else (CPython's `object.__or__` is `type.__or__`).
- **A function documented as a class.** `.. class:: TypedDict(dict)` for a
  function that makes classes names a base class when each name is a class
  among the builtins or in the function's module, and not a parameter.
- **Names written in full on a page without a module.** With
  `default-module = "shapely"`, `.. function:: shapely.transform(...)` is
  reported as `shapely.transform`, as Sphinx registers it. (1.0.5 and
  earlier put the default module in front once more; ignore patterns and
  baseline entries with that name still match, and `--update-baseline`
  rewrites them.)
- **Special methods that Python calls.** `x[key]`, `key in x`, `x == y`,
  `x | y` and `with x:` pass everything to `__getitem__`, `__contains__`,
  `__eq__`, `__or__` and `__exit__` by position, and nobody writes those
  calls with keywords. So the docs may name their parameters freely: SD001,
  SD002 and SD006 don't apply, and SD003 (one parameter too many) does.
  `__init__`, `__new__` and `__call__` are checked in full.
- **A method without its class.** `.. method:: set(object, name, value)` on
  a page with no class and no module is unresolved, and not compared with
  the builtin function `set`.
- **A class as the current module.** Under
  `.. currentmodule:: django.db.models.query.QuerySet`, the methods are
  looked up in that class.
- **Directives stacked on one body.** Several directives on consecutive
  lines, of which only the last has a body, share its `:param` fields: a
  field may name a parameter of any of them.
- **Values in a signature.** `None`, `True` and `False` written in place of
  a parameter (`close(None)`) are no parameter names.
- **Single dispatch.** A `functools.singledispatch` function picks what to
  run by the type of its first positional argument, and raises `TypeError`
  when that argument is passed as a keyword, under any name
  (`importlib.resources.as_file`). Its first parameter is read as
  positional-only, and so is the first one after `self` or `cls` of a
  `functools.singledispatchmethod`. A name the docs give it without `/` is
  an SD002 finding, not SD001, and no real name is suggested.
- **A signature for another platform.** A directive can give one callable
  several signatures. When one of them lists the real parameters exactly
  (each by its name, in order, nothing more), a name that only the other
  signatures have is not reported as SD003. It belongs to a form that
  exists elsewhere, like the `headers`, `trailers` and `flags` of
  `os.sendfile`, which CPython documents in a second signature and only
  macOS and FreeBSD have. A renamed parameter (SD001) is reported in every
  signature, and without an exact one everything is reported.

## Limits

- Importing a module runs its import-time code. List modules with side effects
  in `skip-modules`. A few, such as `antigravity` and `this`, are skipped by
  default.
- Results depend on the machine: names that don't import there are
  unresolved, not checked.
- Not every finding is a bug. A descriptive name is sometimes chosen on
  purpose; CPython's `urlsplit(urlstring)` signals "str or bytes". Check the
  project's history, then add an `ignore` entry.
- Before renaming docs to match the code, check type stubs and other platforms'
  implementations: the code can be the side that's wrong.
- A signature for another platform is told from a mistake only by the exact
  signature next to it (see [How it works](#how-it-works)). So a parameter
  that was removed from the code, and that the docs still show in a second
  signature of the same directive, is not reported either. To check such a
  form, run sigdrift on a platform that has it.
- `decorator` and `decoratormethod` directives, and functions with pytest's
  `:decorator:` option, are not checked and not counted. Their argument is
  often the function being decorated, not a parameter:
  `.. decorator:: lru_cache(user_function)` documents `@lru_cache`, and
  `user_function` is no mistake there.
- The command line reads pages with its own RST and MyST parsers, not with
  Sphinx. The next section lists every place known where they read a page
  differently.

### What the command line reads differently from Sphinx

On generated pages that nest directives in every kind of block, the parsers
read every signature as Sphinx does
([validation](validation.md#generated-pages)). The MyST parser finds fences
with the block rules of MyST's own parser, and is compared with that parser
directly ([validation](validation.md#markdown-blocks)). What is left, each
checked against Sphinx 9.2 and 7.3:

**Not read by the command line, read by Sphinx**

- In RST, a directive written on the same line as one of these, right after
  it: an enumerator in letters or roman numerals, or one in parentheses
  (`a.`, `iv)`, `(1)`); a bullet other than `*`, `+` and `-`; a field name
  (`:name: .. function:: f()`); an option of an option list; the label of
  a footnote or a citation (`.. [1] .. function:: f()`); the name of a
  directive that takes no argument (`.. note:: .. function:: f()`). On the
  next line, or after `*`, `+`, `-`, `1.`, `1)` or `#.`, it is read.
- Rows that a `csv-table` takes from a file (`:file:`, `:url:`).
- A name that starts with a digit (`.. function:: 9lives()`).
- A `:param` field whose name is written with markup (`:param *x*:`). Sphinx
  reads the name `x`; the command line does not check the field.
- In MyST, the options of a directive when one of their values is in quotes
  and goes on over several lines.
- In MyST, a fence in a definition of a `{glossary}` that is indented four
  columns or more. Sphinx takes the indent off each definition before it
  parses it.
- MyST directives nested more than 150 deep, and RST tables in table cells
  more than 20 deep. (Sphinx reads some 120 nested MyST directives and stops
  with a `RecursionError` before 150.)

**Read by the command line, not by Sphinx**

- What Sphinx rejects. It shows an error, and nothing of: a signature it
  cannot parse, a directive with an option it does not have, a directive
  with no name, the content of a directive that takes none (an `image`, a
  `rubric`, a `currentmodule`), a directive it does not know, a `csv-table`
  whose `:widths:` don't match its columns.
  The command line cannot know every directive of every extension. It
  reads such a directive as if Sphinx had taken it: its signature, what is
  nested in it, and the module a `currentmodule` names.
- MyST pages are read as MyST reads them with its `colon_fence`,
  `fieldlist` and `deflist` extensions on and its other extensions off,
  whatever `conf.py` says. A page that uses the syntax of one of the three
  without the extension shows it as text.
- In RST, in a block quote (also the content of an `epigraph`, a
  `highlights` or a `pull-quote`), a directive in lines that are indented
  under an attribution (`-- Author`). docutils takes those lines for more
  of the attribution's text. The command line reads them as it does under
  any other line of text: as a definition, with the directive in it.

**Versions**

The parsers follow the newest of what they stand for: docutils 0.22 and
later, and MyST 5.2.1 with markdown-it-py 4.4 and mdit-py-plugins 0.8. A
[nightly check](validation.md#markdown-blocks) compares them with the
newest releases, and a patch release follows a release that changes a
rule. These differences from older ones are known:

- An HTML comment (or `<pre>`, `<script>`, `<style>`) in a list item, a
  footnote or a definition: markdown-it-py 3 ends it at a blank line, and
  MyST 4 then reads a fence after that line. markdown-it-py 4 goes on to
  the end of the comment, and so does sigdrift.
- A grid table with a combining character in a cell (an `e` followed by
  U+0301) is malformed to docutils 0.21 and older, and a table since 0.22
  and to sigdrift.
- On a MyST page, what markdown-it-py up to 4.3 and mdit-py-plugins up to
  0.7 read another way (as sigdrift did up to 1.0.4):
  - A tag that starts an HTML block only when it has a line to itself
    (`<a b>`, not `<div>`) did so with a no-break space or a form feed
    inside it, and a fence right under it was not read. Such a tag is
    text now.
  - A link definition could have a label of more than 999 characters, and
    a title written right against a `<...>` destination when the title
    went on in the next line. Such lines are text now, and the lines
    after them can go on with that text.
  - In a definition list, a line that starts with `:` or `~` and is
    indented as far as the lines of the definition (two columns past its
    marker, or more) ended a block quote there. It goes on with the
    quote's last paragraph now, and so can the lines after it.
  - A field's name ended at its first colon. A backslash now keeps a
    colon in the name: `:a\:b: text` is the field `a:b`, and
    `:a\: text` is no field.
  - An unclosed fence in a block quote ended before a last line with only
    the quote's `>` on it, on a page with no newline at its end. The
    fence takes that line now. No finding depends on it.
- MyST up to 5.0 takes a colon fence (`:::{py:method} f(a)`) for one more
  option line when it is the first line of a directive written with
  backticks or tildes, or right under a directive's `:option:` lines, and
  shows nothing of the directive it opens. Since 5.1 it opens that
  directive, as on the command line.
- In a MyST `{epigraph}`, `{highlights}` or `{pull-quote}`, MyST up to
  5.2.0 shows nothing of what follows an attribution (`-- Author`), and
  takes such a line in a nested directive for one. Since 5.2.1 the
  attribution, with the lines right under it, is text, and what follows it
  is read: so it is on the command line.

The Sphinx extension has none of these differences: it reads what Sphinx
parsed.

## Compatibility

Within 1.x, these keep working as documented, and a change that breaks one
waits for 2.0:

- command-line options, written in full, and the `translations` subcommand
  (`--sel` works for `--select` today, but a new option can make a shortened
  one ambiguous);
- `[tool.sigdrift]` settings and the Sphinx extension's `sigdrift_*` settings;
- the finding codes (SD001 to SD006) and what each means;
- the exit statuses;
- the JSON output's fields, and the text and `github` line formats;
- the baseline file format: a 1.x baseline keeps working in every later 1.x;
- the GitHub Action's inputs, and the pre-commit hook's id.

What a later 1.x release may still change:

- **Which findings appear.** Better parsing or matching can find drift an
  earlier version missed, or stop reporting a false finding. Pin the version
  (as the [pre-commit](#pre-commit) and [GitHub Actions](#github-actions)
  setups do) to choose when that happens, and run `--update-baseline` to
  accept new findings you won't fix yet.
- **New options, settings, codes and JSON fields.** Any 1.x release can add
  them, a patch release too (1.0.6 added SD006, `--exit-zero` and
  `directives`). New finding codes start off by default, so they never fail a
  check that passed before.
- **Python versions.** Each release supports the Python versions that are not
  end-of-life; one is dropped only after its end of life, and the changelog
  says so.

The [changelog](../CHANGELOG.md) lists what each release adds and which
findings it changes.

The Python modules inside the package (`sigdrift.check`, `sigdrift.rst` and
the rest) are internal and may change in any release. Use the command line,
the action, the pre-commit hook or the Sphinx extension.
