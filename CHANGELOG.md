# Changelog

## Unreleased

Found by running sigdrift on the docs of about 300 more projects and on eight
translations of CPython's docs
([validation](docs/validation.md#bugs-this-found)).

False findings that are gone:

- **Special methods that Python calls by position.** `x[key]` and `key in x`
  pass their arguments by position, so the docs may write `__getitem__(id)`
  for `def __getitem__(self, key)`. SD001, SD002 and SD006 no longer apply to
  the methods behind operators, statements and builtin functions. SD003 does,
  and `__init__`, `__new__` and `__call__` are checked as before. On the
  corpus this drops 2 SD001 and 22 SD002 findings in CPython 3.15.2, and a few
  in bitstring, h5py and yarl.
- **A method without its class is no builtin function.** `.. method::
  open(...)` on a page with no class and no module was compared with `open`.
  It is unresolved now.
- **`None`, `True` and `False` in a signature** (`close(None)`) are values,
  not parameter names.
- **Directives stacked on one body** share its `:param` fields. Only the last
  one's parameters counted, so `:param file:` under `to_csv(file)`,
  `to_json(file)` and `to_dicts()` was an SD004 finding.
- **Methods made by a project's own descriptor.** Twisted's
  `proxyForInterface` gives an instance another object's method, and the class
  an object called as `(oself, *args, **kw)`. treq's `deliverBody(protocol)`
  was reported as a wrong name for `oself`. Nothing on the class tells what
  such a method accepts, so it now counts as without a signature.
- **C methods that don't mark their receiver.** turbohtml's
  `Element.has_attribute` has the text signature `(name, /)`, where others
  have `($self, name, /)`. `name` was taken for the receiver, and the docs'
  `name` reported as no parameter.
- **A function around a class that takes nothing.** patsy's `scale(x)` makes a
  `Standardize()` and gives `x` to one of its methods. It was read as taking
  no arguments, and now counts as without a signature.
- **`.. class:: In(object)`**, as Python 2 wrote every class, names the base
  class. An argument called `object` is still checked if the class has a
  parameter of nearly that name.
- **A method documented outside its class** (`.. function:: __eq__(other)`
  under a module) was compared with the module object's own `__eq__` or
  `__init__`. It is unresolved now.
- **A receiver spelled as the code names it:** `zeros_like(model, dtype=None)`
  for `def zeros_like(model, dtype=None)` in a class.
- **A tuple parameter,** `f(name, (suffix, mode, type))`, is one parameter,
  which keeps its place. It was split at its commas.
- **SD006 after `...`:** `Regular(..., circular=True)` shows one argument of
  many, and doesn't say that it can be passed by position.
- **Sphinx extension:** a `:param type_:` field lost its underscore, because
  RST reads `type_` as a link, and was reported as naming no parameter.

What is checked now and was not:

- Methods of lazy objects such as `django.conf.settings`, which fail when
  asked for their class. They counted as without a signature.
- **Methods under a `currentmodule` that names a class** (Django's
  `.. currentmodule:: django.db.models.query.QuerySet`).
- **Names with an escaped underscore** (`class\_=None`).
- **A directive indented under a link target.** A target (`.. _name:`) ends at
  a blank line, and sigdrift took all indented text after it for part of it.
- **Docs in a folder named `build`**, when the pages are right in it
  (SQLAlchemy's `doc/build`).

Also fixed:

- A `:param` line right under a line of text, with no blank line between, is
  more of that text to Sphinx. The command line read it as a field.
- A field whose name holds a colon (`:raises a:b:`) was taken for text, and so
  was a directive right under it.
- `sigdrift translations` names the word a translation uses instead only when
  that is clear, and says so when a name is there but touches the text around
  it, which makes docutils show its asterisks.
- The extension warns about an empty `sigdrift_select` and about unknown kinds
  in `sigdrift_directives`, and its summary counts unparsable signatures.
- `--config FILE` notes when the file has no `[tool.sigdrift]` table.
- A `pyproject.toml` or a baseline saved with a byte-order mark is read.

## 1.0.6 (2026-12-24)

Two false findings, both met in CPython's own docs. They came out when every
finding of one night's run on CPython `main` was read and called as
documented ([validation](docs/validation.md#findings-confirmed-by-calling)).

- **A function that dispatches on its first argument takes it by position
  only.** `importlib.resources.as_file(traversable)` was reported as renamed
  (SD001), with `path` as the real name. But `as_file` is a
  `functools.singledispatch` function: Python picks what to run by the type
  of the first positional argument, so `as_file(path=...)` raises
  `TypeError` too. The first parameter of such a function is now
  positional-only, and so is the first one after `self` or `cls` of a
  `functools.singledispatchmethod`: a name written for it without `/` is an
  SD002 finding (off by default), with no name suggested. In the corpus this
  finds one more of the kind: setuptools documents
  `distutils.dir_util.mkpath(name[, ...])`, and `mkpath(name=...)` raises
  `TypeError`.
- **A signature for another platform is not reported when the one next to it
  is exact.** CPython documents `os.sendfile` twice in one directive: the
  form every platform has, and one with `headers`, `trailers` and `flags`
  that only macOS and FreeBSD have. On Linux those three were reported as
  parameters that do not exist (SD003). When one of the signatures a
  directive gives a callable lists its real parameters exactly, names that
  only the other signatures have are now left alone, on the command line and
  in the Sphinx extension. A renamed parameter is still reported in every
  signature, and without an exact signature nothing changes. The
  [reference](docs/reference.md#limits) says what this can miss. This rule
  changes nothing in the output of the 43 corpus projects.

Three more wrong answers, found by a new check of the checker against real
calls ([validation](docs/validation.md#checked-against-real-calls)):

- **Stacked decorators.** Under a decorator that passes everything on
  (`*args, **kwargs`), sigdrift followed the chain to the innermost
  function, though a decorator in between that has parameters of its own
  decides which keywords work. That gave false findings for keywords that
  work, and missed some that fail. Every level of a stack now follows the
  same rule as a single wrapper, also under a wrapper written in C such as
  `functools.lru_cache`.
- **A class with both `__new__` and `__init__`.** When one of them takes
  anything (`*args, **kwargs`) and the other names its parameters, Python's
  `inspect.signature` shows only one, sometimes the loose one, so no
  documented keyword was ever reported. A call must get past both; the one
  that names its parameters now decides.
- **A single-dispatch function whose first parameter has a default.** The
  default never applies, because the call needs a positional argument to
  dispatch on. The first parameter is now required as well as
  positional-only, so a `**kwargs` no longer hides it.

None of the three changes the output of the 43 corpus projects.

Found by adopting sigdrift in other projects (psutil, Shapely, python-ldap,
six, factory_boy, curio, typing_extensions, and CPython's positional-only
findings, each proved by calling):

- **Names written in full on a page without a module keep their name.**
  With `default-module = "shapely"`, `.. function:: shapely.transform(...)`
  was reported as `shapely.shapely.transform`, in messages, JSON, ignore
  patterns and the baseline. It is now `shapely.transform`, as Sphinx
  registers it. Ignore patterns and baseline entries with the old name
  still match, and `--update-baseline` rewrites them to the new one.
- **No more "install the package" when it is installed.** When no
  documented name can be found, the error now says what to do by the
  reasons: install the package, set `default-module` because the pages
  declare no module, or map names that exist only in the docs with
  aliases. When only some names on pages without a module are not found,
  the summary suggests `default-module` too. The README mentions
  `default-module` in its first steps.
- **A method only the metaclass has is not compared.** CPython's data model
  page documents `object.__or__`, the method instances may define; looking
  it up on `object` found `type.__or__`. Such a method directive is now
  unresolved, with the reason.
- **A function documented as a class may list base classes.**
  `.. class:: TypedDict(dict)` is quiet again: `typing.TypedDict` is a
  function now, and `dict` was read as its first parameter.
- **A signature with no closing parenthesis is unparsable**, not half
  checked. A signature that goes on in the next line needs a backslash at
  the end of the first; without it Sphinx cannot parse it, and sigdrift
  checked the first half and counted it as checked. `-v` says what is
  wrong.
- **File names in notes and errors are escaped.** A file name with a line
  break could print a line that GitHub Actions reads as a workflow command
  (stderr is read too); control characters are now written as escapes, and
  no note starts with `::`.

On CPython's docs this removes three false positional-only findings
(`object.__or__`, `object.__ror__`, `typing.TypedDict`) and changes nothing
else in the corpus.

New, off by default or opt-in, so no check that passed starts failing:

- **SD006: keyword-only in the code, shown as positional in the docs.**
  The other half of SD002, and of CPython's style rule for signatures
  (show `/` and `*` where the code has them). `--select` it to use it. On
  CPython's `main` it reports 20 parameters in 7 signatures, each confirmed
  by binding the positional call the docs suggest; on the 43 corpus
  projects it adds nothing to the default output.
- **`--exit-zero` (and `exit-zero = true`)**: list the findings but pass,
  to introduce the check before it may fail. GitHub annotations become
  warnings. Errors still exit 2 or 3.
- **Python 3.16** (CPython's `main` branch) joins the test matrix.
- **`directives` (and `--directive NAME=KIND`, `sigdrift_directives`)**:
  read a project's own Python directives as the kinds they document. curio
  writes most of its API as `.. asyncfunction::`, so its four real
  mismatches there went unseen.

Translations, from trying `sigdrift translations` on four Python docs
translations (Spanish, Japanese, Korean, Persian):

- **A `.po` file named alone with no English page passes, with a note.**
  Translation teams check the files a pull request changed, and every
  repository has a `sphinx.po`, which translates no page: that ended the
  run with exit status 2. A folder in which nothing matches is still an
  error.
- **The docs said `[tool.sigdrift] baseline` applies to translations.** It
  does not, on purpose: it is the docs check's baseline. The reference and
  the action's input description now say so.

Also fixed: a wrapper with `**kwargs` and no `*args` passes only its own
positional parameters on by position, so the wrapped function's later
positional parameters can only be passed by keyword. sigdrift now reads
them that way.

A review of these changes before release found nine more defects, each
reproduced and fixed with a test. Among them: the Sphinx extension did not
yet match old baseline names, an unclosed signature could hide a parameter
of the next one and of a translation, SD006 spoke up behind a class whose
`__init__` accepts positional values for keyword-only parameters, and
directive names with `_` or digits were not read.

## 1.0.5 (2026-12-18)

- **MyST pages are read as markdown-it-py 4.4, mdit-py-plugins 0.8 and
  myst-parser 5.2.1 read them.** These came out on 16 and 17 December 2026
  and changed how a few unusual pages are read. The command line's block
  reader is a port of their rules, and the nightly comparison with
  markdown-it showed the changes the day they were released
  ([issue 72](https://github.com/thejesh23/sigdrift/issues/72)). Now, as in
  the new versions:
  - a tag such as `<a b>` with a no-break space or a form feed inside it
    is text, and a fence right under it is read (a `<div>` still starts an
    HTML block by its name);
  - a link definition has a label of 999 characters at most, and its title
    needs a space or a new line before it also when the title goes on in
    the next line;
  - in a definition list, a line with a marker (`:` or `~`) that is
    indented as far as the lines of the definition, two columns or more,
    goes on with a block quote there instead of ending it;
  - a colon after a backslash is part of a field's name: `:a\:b: text` is
    one field, and `:a\: text` is none;
  - a fence left open in a block quote takes a last line that holds only
    the quote's `>`, on a page with no newline at its end;
  - in an `{epigraph}`, a `{highlights}` and a `{pull-quote}`, an
    attribution (`-- Author`) and the lines right under it are text, and a
    directive there is no longer read.

  Pages without these read as before: the golden output of the 43 corpus
  projects is unchanged. With older versions of the three packages Sphinx
  reads these few constructs the old way; the
  [reference](docs/reference.md#what-the-command-line-reads-differently-from-sphinx)
  lists them. The Sphinx extension reads what Sphinx parsed, whichever
  version is installed.
- **Sphinx extension, MyST pages: a directive inside another one is
  reported on its own line, and the ignore comment above it is found.**
  MyST's line numbers are not the file's inside some directives. Where a
  directive written with colons starts with another one (a `{py:class}`
  whose first line is a `{py:method}`), MyST counts every line in it one
  too far down, and one more for each such directive around it. MyST up to
  5.1 does the same under text that follows a directive's name. The
  extension is given those numbers: a finding pointed a line or more below
  the directive, and a `sigdrift: ignore` comment above it was not found,
  or was taken for the directive after it. The extension now looks up in
  the file where the directive and its `:param` fields are written.
  Directives written with backticks were not affected, and neither was the
  command line. Checked with MyST 4.0, 5.0, 5.1 and 5.2.
- **MyST: lines after a form feed in a directive are the file's.** MyST
  cuts a directive's content into lines as Python does, at a form feed and
  at Unicode line separators too, so everything after one is a line further
  down for it. The command line counted the same way: it reported such a
  directive a line too low and did not find the comment above it. Both the
  command line and the extension now give the line of the file.
- Documented: one more difference from Sphinx, in RST (a directive in
  lines indented under an attribution in a block quote, which docutils
  takes for the attribution's text); that MyST up to 5.0 takes a colon
  fence at the top of a directive for an option line; and where the
  extension's line numbers and ignore comments still differ from the
  command line's (later signatures of one directive, table cells).
- The fuzzer writes block quote directives and attributions, and the
  nightly checks also run the tests, with the newest Sphinx and
  myst-parser.

## 1.0.4 (2026-12-13)

- **Directives in table cells are read**, in grid tables (`+---+---+`) and
  in simple tables (`=====  =====`). docutils parses every cell as a small
  page of its own, and the command line now cuts a table into the same
  cells: cells that span columns or rows, header rows, a table in a list
  item, in a directive, in a block quote or in another table's cell. A
  table docutils calls malformed has no cells here either, and a simple
  table with no bottom border takes the rest of its block with it, as it
  does there. The docs of the 43 corpus projects hold 437 tables, none with
  an object directive in a cell, so no golden file changes.
- `tools/generate_pages.py` writes both kinds of table with directives in
  their cells. On 1,200 of the new pages 1.0.3 differs from Sphinx on 739
  of 3,960 signatures.
- **MyST pages are read block by block, as MyST's own parser reads them.**
  Whether a line opens a fence depends on the blocks around it, and the
  command line looked at lines one by one. `sigdrift/mdblocks.py` is a port
  of the block rules of markdown-it-py, the parser MyST uses, with MyST's
  own rules and its `colon_fence`, `fieldlist` and `deflist` extensions. A
  fence is now one exactly where MyST has one:
  - in a block quote, a footnote, a definition and the body of a field,
    where it was not read;
  - not in an HTML block or an HTML comment, where it was read;
  - in a list item by the item's own indent, and after a line of text by
    what may interrupt a paragraph.

  A directive's content is then read as a page of its own, as MyST reads
  it, down to 150 directives inside one another (Sphinx itself stops
  between 120 and 150). On Plover's docs (137 MyST pages) the same 492
  signatures are read, in 29 ms where 1.0.3 took 19.
- More that checking each step against Sphinx showed:
  - a directive name in capitals is read (`{Function}`, and `.. Function::`
    in RST);
  - `{function}f(x)`, with no space after the name, is code and no directive;
  - text after the name of a directive that takes no argument
    (`{note} text`) is the first line of its content;
  - MyST shows the first footnote of a name only: nothing is read in a
    second one;
  - a `:param` field is a directive's own only at the top of its content,
    and not after a heading there;
  - an option block that is indented as a whole is read, and text after its
    closing dashes is content;
  - a `sigdrift: ignore` comment is the line above the directive as the
    file has it, as in the Sphinx extension. The extension itself counted
    the lines of a MyST page as docutils does, and looked at the wrong line
    on a page with a form feed or a Unicode line separator in it.
- **In RST, markup right under a line of text is text.** A directive, a
  comment or a list needs a blank line before it, or a line above that ends
  with itself (another directive, a title's underline, a field, a table).
  Right under a line of a paragraph docutils takes it for more of the
  paragraph, and the command line read the directive. Likewise after `::`
  and a blank line: lines that are not indented and all start with the same
  punctuation are a quoted literal block, and a directive is such a line,
  quoted with its own dots. In the docs of the 43 corpus projects 16
  directives stand right under a line of text, none of them one that is
  checked, so no golden file changes.
- `tools/compare_blocks.py` compares the block reader with markdown-it
  itself on random pages, and the nightly checks run it.
  `tools/generate_pages.py` writes MyST fences in every kind of block, and
  in RST markup under text and quoted literal blocks.
- [docs/reference.md](docs/reference.md#what-the-command-line-reads-differently-from-sphinx)
  lists every place known where the command line still reads a page
  differently from Sphinx.

## 1.0.3 (2026-12-13)

The command line now reads pages as Sphinx does in the cases 1.0.2 still
listed as known differences, and in two it had not listed. Each was checked
by hand against Sphinx 9.2 and 7.3, then on generated pages. On the 43
corpus projects no finding changes. One name in cryptography does, and its
docs are now read exactly as Sphinx reads them.

- **Names follow Sphinx's own steps.** Two differences that were left on
  purpose are gone:
  - The prefix of a dotted name (`.. method:: Outer.run`,
    `.. attribute:: Widget.colour`) applies to what is nested there only
    until the first nested directive ends. The parsers kept it for the
    whole body.
  - A module set inside a directive that has a `:module:` option is undone
    when that directive ends. The parsers kept it for the rest of the page.
- **Directives in `csv-table` cells are read**, in RST and in MyST: every
  cell, those of the `:header:` option included, with the table's `:delim:`,
  `:quote:`, `:escape:` and `:keepspace:` options. Each signature is reported
  on the line it is written on. A table whose rows come from `:file:` or
  `:url:` is not read.
- **MyST options are read as MyST reads them**, as a restricted YAML. Quotes
  around a value (`:module: "pkg"`) and a `# comment` after it are not part
  of it. If one option can't be read (`:module:pkg`, text after a closing
  quote), MyST takes none of the directive's options, and so does sigdrift.
- **MyST: a `:param x:` line right under the fence is an option**, not a
  field: an unknown option, which MyST warns about and drops. It is no
  longer checked (SD004). After a `---` block, a blank line or text it is a
  field, as before.
- `tools/generate_pages.py` nests directives under dotted names without
  limit, sets modules inside directives, and writes `csv-table`s with
  directives in their cells. Its `--quirks` option is gone: nothing is left
  for it to write. `--no-type` leaves out `.. type::`, for a comparison
  with a Sphinx older than 7.4. On 1,000 of the new pages 1.0.2 differs
  from Sphinx on 849 of 2,815 signatures.
- Fix: `tools/compare_readers.py` left each Sphinx build in the temporary
  folder, more than a gigabyte for 5,000 pages. It now removes it.

Still not read by the command line: a directive in a grid-table cell, and a
MyST fence in a block quote. The Sphinx extension reads both.

## 1.0.2 (2026-12-13)

How the command line names a directive that is nested in another one, where
it differed from Sphinx. The first was found by the first seeds of the
nightly comparison below, the rest by checking this release against Sphinx
9.2 and 7.3 before it went out. Every fix has a test. On the 43 corpus
projects no finding changes; two names in one project do (cryptography's
`openssl.backend` methods, which don't resolve under either name).

- An `.. attribute::`, `.. data::`, `.. property::`, `.. type::` or
  `.. decorator::` directive applies its `:module:` option, and the prefix
  of a dotted name, to the directives nested in it, as a function or a
  method already did: a method nested in `.. attribute:: Widget.colour` is
  `Widget`'s. So does a function with the `:decorator:` option of
  sphinxcontrib-trio.
- A directive with several signatures nests its content under the last new
  name: a signature written again (`Foo(a)`, `Bar(b)`, `Foo(a, b)`) is not
  one.
- `None` means "no module" only after `.. currentmodule::`. In
  `.. module:: None` and `:module: None` it is a module's name, as in
  Sphinx, and no import finds it.
- MyST: a `:module:` option applies to the directives nested in a directive
  even when its own signature can't be read.

The checking that found them:

- Nightly checks (`.github/workflows/nightly-checks.yml`), each with a new
  seed, so that this checking no longer waits for someone to run it:
  - 5,000 generated pages are built with the newest Sphinx and myst-parser
    and compared with what the parsers read.
  - `tools/fuzz.py` (new) feeds the parsers and the checker damaged pages,
    on Python 3.11 and 3.15, and fails on a crash or a slow input. Run on
    1.0.0 it finds that release's crashes and slow patterns within a minute.

  A failure opens an issue, or adds to the one already open.
- The generated pages now nest directives under dotted names, give
  attributes, data, properties and decorators names and options of their
  own, repeat a signature, and name a module `None`. They did none of this
  before, which is why the nightly comparison showed only the `:module:`
  half of the first fix.
- `tools/compare_readers.py --strict` exits with status 1 on any difference.
- Docs: a directive in a `csv-table` cell is not read by the command line
  (docutils parses each cell), like one in a grid-table cell.

## 1.0.1 (2026-12-12)

Found by a second production-readiness pass over 1.0.0: objects that
misbehave when looked at, closed pipes, odd files, and 5,000 generated pages
compared with Sphinx. Every fix has a test that fails on 1.0.0. Output on
the 43 corpus projects is unchanged.

- **A silent pass.** If looking up a documented name raised `SystemExit` (a
  package that imports a submodule lazily, when that submodule calls
  `sys.exit()`), sigdrift exited at once with that status, 0 included, and
  printed nothing. The name is now unresolved and the run goes on. What the
  lookup prints goes to stderr, as an import's output does.
- An object that fails when inspected (a lazy proxy whose `__class__` raises
  until it is configured, as Django's `LazyObject` does) no longer ends the
  run with status 3. It is counted as "without a signature".
- `:param  : text`, a field with two spaces and no name, crashed the parser
  (status 3). It is not a field.
- `sigdrift docs/ | head` printed a traceback and "please report it", and
  exited with status 120. When the reader of stdout or stderr stops reading,
  sigdrift now stops writing and exits with its usual status. `--format json`
  with stdout closed no longer crashes, and with stderr closed the summary is
  no longer printed to stdout.
- Line numbers were off after a form feed, a vertical tab or a Unicode line
  separator (U+2028, U+0085): each was counted as a line. In a `.po` file,
  one inside a string was an error that failed the whole run.
- Three patterns took time cubic in the length of a run of spaces: `:param`
  fields, and `sigdrift: ignore` comments in MyST and in the Sphinx
  extension. 1,600 spaces took seconds. They are linear now.
- MyST pages the command line read differently from Sphinx:
  - A code fence that starts a list item (`` 1. ```python ``) was not
    recognised. Its closing fence then opened a code block, which hid every
    directive up to the next fence.
  - A closing fence ends the outermost block it can close, as in CommonMark:
    an inner fence left open no longer hides the rest of the page.
  - A colon fence with no directive (`:::` or `:::name`) is a container, so
    directives inside it are read. Inline code at the start of a line
    (```` ```x``` ````) is not a fence.
  - Not read, because MyST doesn't render them: `{eval-rst}` in a colon
    fence, a fence in an indented code block inside a directive, and the
    content of `{parsed-literal}` and the other literal directives.
  - `:param` fields in an `{eval-rst}` block belong to the directive around
    it, and that directive's `:module:` option applies inside the block.
- RST: directives in a footnote or citation body are read. A doctest block
  (`>>>` to the next blank line) and the content of `.. line-block::` are
  text, even where a line looks like a directive.
- A baseline entry whose name, parameter or code is not a string is an input
  error (status 2), not a crash. `--update-baseline` fills an empty file, and
  a file that isn't JSON says so.
- `sigdrift translations`: a folder with no `.po` files says so, and a
  charset that can't decode the file is an input error, not a crash.
- `tools/generate_pages.py` writes the pages for the comparison with Sphinx
  (docs/validation.md, "Generated pages"). `tools/compare_readers.py` no
  longer fails on a page without a module.

## 1.0.0 (2026-12-11)

The first stable release. Nothing breaks from 0.13.1: upgrading needs only
the new version in `rev:` or `uses:`.

- Parsing time grows linearly with the number of directives in a file. It
  grew quadratically: each directive's options were read from a copy of the
  rest of the file. A file with 16,000 directives took 1.9 s and now takes 0.1 s.
- The release workflow pins every action by commit.
- Marked Production/Stable. docs/reference.md has a Compatibility section
  that says what stays stable within 1.x.
- A security policy (SECURITY.md), with private vulnerability reporting on.
- Dependabot keeps the workflows' actions current, monthly.

## 0.13.1 (2026-12-11)

- Fixes from a second review of the whole package:
  - A run that imported nothing exits 2 even when its only findings (`:param`
    fields, which need no import) are in the baseline.
  - The GitHub Action imports the installed package, not the checkout
    (`python -P`): a package that needs building no longer fails to import.
    An unbalanced quote in `paths` or `args` is exit status 2, not 1.
  - A baseline entry for a file or translated page that isn't in this run
    is not reported as stale, and `--update-baseline` keeps it, so running
    on some files (pre-commit) no longer drops the others' entries.
  - RST: a `:module:` option on a function applies to directives nested in
    it, as in Sphinx; an example after `.. note:: Write::` is a literal
    block, not a directive.
  - Translations: a `.po` file given twice is checked once; a malformed
    `.po` file is exit status 2 even when its page documents no parameters.
  - A folder with no `.rst` or `.md` files is an error even next to other
    paths; an empty `select` (`--select ,` or `select = []`) is an error.
  - `sigdrift translations --help` and abbreviations such as `--sourc` work
    when a `translations/` folder exists; `sigdrift --help` names the
    translations command.
  - The README's links to the docs work on PyPI.

## 0.13.0 (2026-12-10)

- The GitHub Action checks translations: `command: translations` with
  `source:` set to the English docs.
- Fixes from a review of the whole package:
  - Translations: a page name with a dot (`os.path`, `whatsnew/3.12`) was
    checked against the wrong English page or none. On Python's French and
    Spanish translations this finds 12 and 31 more.
  - Translations: a single `.po` file is matched by the end of its path, and
    several paths can be given; the `.po` charset is honoured; a malformed
    `.po` file is exit status 2, not a crash; flags of an obsolete entry no
    longer make the next entry fuzzy; `--update-baseline` keeps the docs
    check's entries in a shared baseline; GitHub annotations no longer show
    the internal message key.
  - `--update-baseline` no longer drops entries for names this run couldn't
    check (not importable here), and refuses to run when nothing could be
    checked. Those entries are no longer reported as stale.
  - Output the console can't encode (a translated word on a Windows runner)
    is escaped instead of crashing; GitHub annotations are always UTF-8.
  - GitHub annotation paths are relative to the repository, so they attach
    with `working-directory` or config paths.
  - A docs path with no `.rst` or `.md` files is exit status 2, not a pass.
  - A UTF-16 baseline file is exit status 2, not a crash.
  - The "nothing could be imported" error no longer fires when names did
    import but have no signature.
  - A docs folder named `translations` can be checked.
  - RST: `currentmodule` inside a class no longer drops the class. MyST:
    dotted names inside a class are named as Sphinx names them.
  - Action: `args` and `paths` are split like a shell (quotes work, no glob
    expansion); a uv environment without pip works; install runs in
    `working-directory`.

## 0.12.0 (2026-12-10)

- `sigdrift translations PO --source DOCS`: checks gettext `.po` files
  for parameter names that the translation changed or dropped (SD005), against
  the English pages they translate. Nothing is imported.

## 0.11.0 (2026-12-10)

- A GitHub Action: `uses: thejesh23/sigdrift@v0.11.0` installs sigdrift
  and annotates each finding in the pull request, with `paths`, `baseline`,
  `args`, `python` and `working-directory` inputs.
- Docs: how to add the check to a project with existing drift, using a
  baseline.
- Faster RST reading: plain text lines skip the directive patterns.
  CPython's 560 docs files parse in about 0.7 s instead of 1.0 s, with the
  same signatures.
- CI: macOS tests on macos-26; macOS and Windows test Python 3.11 and 3.15.

## 0.10.0 (2026-12-08)

Upgrading: a run where no documented name could be imported now exits 2
instead of 0, since nothing was checked. Run sigdrift with the Python that
has the documented package installed (a docs-only CI job often lacks it).

Fixes from a full review of 0.9.1. Wrong answers:

- Sphinx extension: directives inside MyST `{eval-rst}` blocks were never
  checked by the default reader (since 0.9.0).
- A name the documented module lacks is unresolved. It fell back to the bare
  name and to builtins, so `json.open` was compared with `builtins.open` and
  a removed function was never reported.
- A class documented with an argument named like a base, such as
  `weakref.ref(object)`, was skipped whole.
- A positional-only parameter is never a keyword. `bind_partial()` accepts
  some since Python 3.12, so SD002 missed them (175 in CPython's docs).
- Python 3.14+: an annotation naming a `TYPE_CHECKING`-only import no longer
  hides the signature.
- RST comment blocks are skipped, directives inside them included.
- Parsing: tab indents, a `'\\'` default, `\*args`, commas inside
  annotations (`dict[str, int]`) and defaults starting with `lambda_`.
- An alias applies even when the documented module does not import.

The command line reads more like Sphinx:

- Names follow Sphinx's rules: `D.meth` inside class `C` is `C.D.meth`, and
  directives nested in `.. method:: IMAP4.idle` are put under `IMAP4`.
- Text at or left of a class directive ends the class.
- A literal block in a list item (`- Usage::`) ends at the item's text.
- A directive right after `.. note::` (no blank line) is content, and a
  directive's options stop at the next directive.
- Non-ASCII names, a UTF-8 byte-order mark.
- MyST: `~~~` fences, `{automodule}`, fields in indented fences, no
  directives read from indented code blocks, and `{eval-rst}` blocks start in
  the enclosing class and pass on the module they set.

Safer in CI:

- Exit status 2 when nothing could be checked because no documented name
  could be imported (it was 0), and for unreadable files or a baseline that
  can't be written (they were tracebacks with status 1). Status 3 means
  sigdrift itself failed.
- `-v` says why each name is unresolved (the import error, or what the
  module lacks); signatures whose text is broken are counted as unparsable
  and listed.
- What a module prints while imported goes to stderr, so it can't break
  `--format json`. Ctrl-C during a slow import stops the run.
- Baselines: a run with `--select` neither calls other codes' entries stale
  nor drops them with `--update-baseline`.
- Configuration: the nearest `pyproject.toml` with `[tool.sigdrift]` is found
  from subfolders; `paths` are relative to it, like `baseline`; value types
  are checked; codes may be lowercase.
- Sphinx extension: a mistyped `sigdrift_reader` or unknown code is a
  warning, and the build ends with how many signatures were checked, warning
  if no documented name could be imported.
- `--format github` escapes file names; a file given twice is checked once;
  the longest matching alias wins; ignore comments may give a reason after
  `--` or `#`.

Tools and CI:

- CPython nightly: the build and the run of CPython `main` have a read-only
  token; a separate job opens the issue before saving the record, and only
  runs of `main` write. An issue lists the default codes in full, ahead of
  SD002, and fits GitHub's size limit.
- Golden corpus: docs are pinned by commit as well as tag; unknown `--only`
  and `--skip` names and orphan golden files are errors; the cache key covers
  the harness and uv; a signature found among the builtins but without a
  signature is labelled `no-signature`.
- Release: the publish action is pinned by commit, `build` and `twine` by
  version, and a release tag must be on `main`.

Smaller fixes:

- A suggestion never names a parameter the docs already list: a parameter
  added in the docs is SD003, not a rename of its neighbour.
- `.. staticmethod::` and `:staticmethod:` keep the first parameter; under
  `.. function::`, a leading `cls` is a real parameter unless the callable
  has an implicit receiver, and an instance method still loses its `self`.
- A decorator's own named parameters count as keywords even when it also
  passes `**kwargs` on; a class whose `__init__` is wrapped follows the same
  rule.
- `--suffix .txt` / `suffixes`: search folders for more files, read as RST.
- `uv run pytest` works in a checkout (a `dev` dependency group).
- Docs: current CPython numbers (214 findings in 3,712 checked signatures,
  the same 214 from the Sphinx extension).

## 0.9.1 (2026-12-06)

The command line now reads every corpus project as Sphinx does, except
signatures Sphinx can't parse (see docs/validation.md, "Two readers"):

- A directive with a space before its `::` (`.. class :: vec`) is read, as
  docutils allows.
- Fix: a directive inside another directive's arguments
  (`.. rst:directive:: .. py:function:: name(parameters)`, continued on the
  next line) was read as a real one.
- A function or method with the `:decorator:` option is skipped, like
  `.. decorator::`: Sphinx shows it as `@name`, a usage, not a call.

## 0.9.0 (2026-12-06)

- Directives inside list items and list-table cells are read
  (`* .. function:: f(x)`, `* - .. class:: C`): llvmlite writes 214
  signatures that way, and CPython six `math` aliases. A directive in a list
  item right after a class is no longer nested inside it.
- Fix: a decorated callable is checked against its wrapper, the function that
  runs, unless the wrapper takes `**kwargs`. `inspect.signature()` follows
  `__wrapped__` to the inner function, which made `flags=` on llvmlite's
  `IRBuilder.add` look wrong.
- The Sphinx extension now checks what Sphinx itself parsed: each object's
  module and full name come from Sphinx, so the extension can't read the docs
  differently from Sphinx. It also checks directives in included files and
  from other extensions, and `:no-typesetting:` ones. Set
  `sigdrift_reader = "source"` for the previous behaviour.
- `tools/compare_readers.py` lists every signature the command line reads
  differently from Sphinx.
- Fix: an error from `inspect.signature()` other than `TypeError` or
  `ValueError` crashed the whole run. It now counts as "without a signature".
  Found by the first CPython nightly run: on Linux, `select.epoll.register`'s
  documented default makes `inspect` raise `AttributeError`.
- Golden corpus test (`tools/golden.py`, run on every pull request): sigdrift's
  full output on 42 pinned projects and CPython 3.15.2 must match committed
  golden files, so no change in findings or parsing goes unnoticed.
- Nightly run on CPython `main` (`tools/cpython_nightly.py`): builds CPython,
  checks its docs with that build, records the counts on the `nightly-data`
  branch, and opens an issue for each night's new findings.

## 0.8.0 (2026-12-06)

- New check, SD004, on by default: a `:param` (or `:type`, `:keyword`) field
  in a directive's body that names a parameter the callable doesn't have. It
  catches the half-done rename, where the signature line was fixed and its
  `:param` was not. Fields of callables taking `*args` or `**kwargs`, and of
  positional-only parameters, are left alone. When the object can't be
  imported, a field is compared with the documented signature instead.
- `.. sigdrift: ignore name` also covers the directive's fields.
- `tools/fields.py` and a new section in `docs/validation.md`: SD004 on 42
  projects plus CPython, 19 findings, 15 real.

## 0.7.1 (2026-12-06)

Fixes found by explaining every CPython name missing from Sphinx's inventory:

- A directive's own `:module:` option is now read, in RST and MyST:
  `.. function:: find_library(name)` with `:module: ctypes.util` is
  `ctypes.util.find_library`, and its methods nest under that module. An empty
  `:module:` means the name is already complete.
- Full names now follow Sphinx exactly: the module is always prefixed. 0.6.0's
  special case for dotted names (`asyncio.subprocess.Process`) was really the
  `:module:` option above.
- Type parameters no longer stop a signature from being read:
  `.. class:: Reader[T]` is the class `Reader`, and methods nest inside it.
- A class directive naming several classes nests its methods under the last
  name, as Sphinx does.
- `docs/validation.md`: corrected totals. An earlier version counted CPython
  twice.

## 0.7.0 (2026-12-06)

- A documented name that only binds because the function takes `**kwargs` is
  now reported when it leaves a required parameter unset. For example
  `assertRaises(exception, ...)` for `def assertRaises(self, expected_exception,
  *args, **kwargs)`: `exception=` lands in `**kwargs`, and the call fails with
  "missing 1 required positional argument". The parameter at the same position
  must be required and named differently, so optional extras stay quiet.
- `tools/recall.py`: tests sigdrift against real docs fixes from GitHub pull
  requests (see `docs/validation.md`).

## 0.6.0 (2026-12-06)

Fixes found by cross-checking sigdrift against Sphinx's own inventories and
against functions' code objects on 44 projects (see `docs/validation.md`):

- Example directives inside `::` literal blocks and `code-block`s are no
  longer read as real directives.
- `automodule`, `autoclass` and `autoexception` now set the module or class for
  hand-written directives nested inside them.
- Full names follow Sphinx: `asyncio.subprocess.Process` under `asyncio` is no
  longer reported as `asyncio.asyncio.subprocess.Process`.
- A function in a class body documented with `.. function::` keeps its first
  parameter (it isn't `self`).
- `__name` parameters (stored as `_Class__name`) are positional-only by typing
  convention, so they're reported as SD002, not as renamed.

Also adds `tools/validate.py`, the cross-check harness.

## 0.5.0 (2026-12-06)

- `default-module` (`--default-module`, `sigdrift_default_module` in Sphinx):
  the module for docs pages that never declare one. Previously such names were
  unresolved, or matched against a Python builtin of the same name, so a
  package documenting its own `all(pred, seq)` got a false finding. On funcy's
  docs, 140 unresolved names drop to 0.
- When signatures with no module were checked against builtins, the summary
  now says so and suggests `default-module`. JSON output lists them as
  `via_builtins`.

## 0.4.1 (2026-12-06)

- Shorter README; the full settings and details are in
  [docs/reference.md](https://github.com/thejesh23/sigdrift/blob/main/docs/reference.md).
- The Python-version badge refreshes hourly.

No code changes.

## 0.4.0 (2026-12-06)

- Baselines, for adopting sigdrift on a project that already has findings:
  `--update-baseline` records today's findings in a JSON file, and runs with
  `--baseline FILE` (or `baseline` in `[tool.sigdrift]`, or
  `sigdrift_baseline` in Sphinx) report only new ones. Entries are matched
  by name, parameter and code, not line, and entries that no longer occur
  are reported so the baseline can shrink.

## 0.3.3 (2026-12-06)

- Python 3.15 is now tested in CI and listed as supported. No code changes.

## 0.3.2 (2026-12-06)

Three false positives, found while running sigdrift on popular projects:

- A default containing a lambda (`resolver=lambda r, b: "utf-8"`) was split
  on its comma, reporting a parameter `b` that doesn't exist.
- A documented name that is the real `*args` name (`add_fields(fields)` for
  `def add_fields(self, *fields)`) was reported; it describes positional
  arguments.
- Methods that aren't plain Python functions, such as Cython-compiled ones,
  kept `self`, so their parameters were compared one position off.

Also: the README is rewritten, and the package lists Python 3.11–3.14 as
classifiers.

## 0.3.1 (2026-12-06)

- The pre-commit hook now runs when Python, RST or Markdown files change.
  Before, it ran only for `.rst` changes, so a parameter renamed in code
  didn't trigger it and MyST pages were ignored.

## 0.3.0 (2026-12-06)

- MyST Markdown support: ```` ```{function} ```` and `:::{function}` fences,
  nested class fences, `{module}` / `{currentmodule}`, and `{eval-rst}` blocks.
  Plain code fences are skipped.
- MyST ignore comments: `% sigdrift: ignore [params]` or
  `<!-- sigdrift: ignore [params] -->`.
- The CLI now searches folders for `.md` files as well as `.rst`, skipping
  hidden folders, `_build`, `build`, `node_modules` and `site-packages`.
- The Sphinx extension checks Markdown pages when `myst_parser` is enabled.

## 0.2.0 (2026-12-06)

- Sphinx extension `sigdrift.sphinxext`: findings become build warnings
  (type `sigdrift`, subtype the code), configured with `sigdrift_*` values.
- Inline ignore comment: `.. sigdrift: ignore [param, ...]` above a directive.
- `sphinx` extra.

## 0.1.0 (2026-12-06)

First release.

- Reads callable directives (`function`, `method`, `class`, `exception`,
  `classmethod`, `staticmethod`, coroutine variants) from Sphinx `.rst` files,
  following `module` / `currentmodule` and nested classes.
- Tests each documented keyword with `inspect.signature().bind_partial()`;
  nothing documented is called.
- Codes: SD001 renamed parameter, SD003 unknown parameter (both default),
  SD002 positional-only without `/` (opt-in).
- `[tool.sigdrift]` config: `paths`, `select`, `ignore`, `include-brackets`,
  `skip-modules`, `aliases`.
- Text, JSON and GitHub annotation output; pre-commit hook.
