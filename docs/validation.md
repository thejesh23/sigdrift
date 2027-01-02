# Validation

Everything sigdrift has been tested against, how, and what each test found.
The harnesses are in [`tools/`](../tools), so every number here can be rerun.

## Summary

| Check | What it would catch | Result |
|---|---|---|
| [Golden corpus](#golden-corpus) | Any unnoticed change in output: a lost finding, a new false alarm, a name read differently | Every pull request compares sigdrift's full output on 42 pinned projects and CPython 3.15.2 with committed golden files |
| [CPython nightly](#cpython-nightly) | False alarms and misses on docs as they change | Every night, CPython `main` is built and checked; new findings open an issue, and each is recorded as real drift or a false alarm |
| [Two readers](#two-readers-sphinx-and-sigdrifts-parsers) | The command line reading docs differently from Sphinx | CPython: 7,958 signatures from Sphinx, 7,956 from the parsers, the 4 differences explained. 37 of the 41 corpus projects with Sphinx docs identical, the other 4 explained. It found five parser bugs, now fixed |
| [Generated pages](#generated-pages) | The command line reading a construct differently from Sphinx, in places real docs rarely go | Every night, 5,000 pages from a new seed, built with the newest Sphinx: the parsers and Sphinx agree on every signature, about 17,000 a night. It found fourteen parser differences on its own, and now shows the others that were found by hand first; all are fixed |
| [Markdown blocks](#markdown-blocks) | The MyST parser finding a fence where MyST has none, or missing one | Every night, 200,000 random pages given to sigdrift's block reader and to markdown-it, the parser MyST uses: the same fences on every page |
| [Checked against real calls](#checked-against-real-calls) | Wrong answers of the checker itself: a false alarm, a miss, a wrong suggestion or code | Every night, thousands of generated callables (functions, methods, classes, 20 kinds of wrapper) documented right and wrong, and every documented keyword called: sigdrift must agree with Python. On 140,000 callables and over 2 million calls it does; it found three bugs on its first runs |
| [Fuzzing](#fuzzing) | A page, however broken, that makes sigdrift crash or take seconds | Every night on Python 3.11 and 3.15. Run on 1.0.0, it finds that release's three bugs of this kind within a minute |
| [Unit tests](#unit-tests) | Regressions in parsing, matching and output | 352 tests, passing on Linux, macOS and Windows with Python 3.11 to 3.15, and with the oldest supported Sphinx (7.3). Every night they run again with the newest Sphinx and myst-parser |
| [Parsing against Sphinx's inventory](#parsing-and-keyword-decisions) | Names read wrong: wrong module, wrong class nesting, example text read as real docs | 11,418 of 11,796 names (96.8%) on 42 projects plus CPython; every gap explained |
| [Keyword decisions against code objects](#parsing-and-keyword-decisions) | Wrong accept/reject decisions | 8,445 of 8,445 agree |
| [Recall on real docs fixes](#recall-on-real-docs-fixes) | Drift that sigdrift misses | 62 of 76 CPython fixes caught; every renamed-parameter fix in 28 other projects caught |
| [`:param` fields (SD004)](#param-fields-sd004) | Stale `:param` names, as in a half-done rename | 3,283 fields on 42 projects plus CPython: 19 findings, 15 real; the 4 others are Sphinx's test fixtures. SD001 to SD003 output unchanged on every project |
| [Findings confirmed by calling](#findings-confirmed-by-calling) | False alarms | Every finding filed upstream raised `TypeError` when called as documented. So did each of the 200 findings of one night on CPython `main` that could be called; reading all 203 of that night showed 4 false alarms, now fixed |
| [Playground](https://github.com/thejesh23/sigdrift-playground) | Broken setups | 13 scenarios run end to end: command line, MyST, baselines, pre-commit, Sphinx `-W` and GitHub Actions |

Bugs these checks found in sigdrift itself are [listed below](#bugs-this-found); all are fixed.

## What this doesn't show

- **The false-alarm rate is from hand checks, not a statistical sample.** Every
  finding was read, and those filed upstream were proved by calling, but that
  is a few dozen findings across these projects.
- **Callables written in C or Rust** can't be cross-checked against a code
  object (1,408 decisions in CPython alone). For them sigdrift relies on the
  signature Python reports.
- **Out of scope, so not tested:** docstrings in `.py` files, default values,
  required-versus-optional, and keyword-only markers. Real docs fixes of those
  kinds exist (see the recall section); sigdrift doesn't look for them.
- **Docs generated from the code** (autodoc) have nothing to drift, so many
  popular projects had nothing to check.

## Golden corpus

The checks below were each run by hand at some point. The golden corpus runs
on every pull request ([workflow](../.github/workflows/golden.yml)), so a
change can't slip through between them.

- **What's pinned:** [`tools/corpus/corpus.toml`](../tools/corpus/corpus.toml)
  fixes each of the 42 projects to a package version, installed from wheels in
  its own Python 3.13.18 with dependencies as of a fixed date, and to the git
  tag of that version for its docs. CPython's docs are taken at `v3.15.2` and
  checked with Python 3.15.2.
- **What's compared:** for each project, every parsed signature (file, line,
  full name, `:param` fields, and whether it could be checked), every finding
  of every code with its message, and the counts. That's about 8,700 lines for
  CPython alone, in [`tools/corpus/golden/`](../tools/corpus/golden).
- **What fails:** any difference. A change in output is either a regression
  to fix, or an improvement to accept with `--update`, with the diff explained
  in the pull request.
- **Stable:** two runs on the same machine give identical output. Breaking one
  suggestion rule on purpose failed the check with a one-line diff (Pillow's
  SD004 suggestion).

Golden files are made on macOS on Apple silicon, as in the workflow, because
which modules import depends on the platform.

## CPython nightly

The golden corpus is frozen on purpose. The nightly run is the opposite: it
follows CPython's docs as they change, so it sees new drift as it lands and
any false alarm sigdrift raises on new text
([workflow](../.github/workflows/cpython-nightly.yml),
[`tools/cpython_nightly.py`](../tools/cpython_nightly.py)).

- It builds CPython `main` on Linux and runs sigdrift with that build, so the
  docs are compared with the code they describe, not with a released Python.
- Each night's counts go on the
  [`nightly-data`](https://github.com/thejesh23/sigdrift/tree/nightly-data)
  branch (`history.jsonl`), with the CPython and sigdrift commits.
- A finding new since the night before, in the default codes, opens an issue
  labelled `cpython-nightly`. Each issue is closed with a note saying whether
  it was real drift (and the fix) or a false alarm (and the sigdrift fix).
- The build and the run, which execute code from CPython `main`, have a
  read-only token. A second job reads only their JSON output, opens the issue
  and then saves the record, so findings are never recorded without being
  reported. Only runs of `main` write anything.

## Two readers: Sphinx and sigdrift's parsers

The Sphinx extension reads what Sphinx parsed; the command line reads the
source with sigdrift's own RST and MyST parsers. `tools/compare_readers.py`
builds a project's docs and lists every signature only one of them found,
with Sphinx as the reference.

**CPython (`main`, its own `conf.py`):** 7,958 signatures from Sphinx, 7,956
from the parsers, with the same `:param` fields and ignore comments.

- 3 found only by Sphinx: two `.. method:: .split()` lines in the regex HOWTO,
  whose name the parsers don't accept and which have no parameters, and
  `IMAP4.Idler.burst`, which the parsers named `Idler.burst` (the 1 found only
  by the parsers). The parsers now follow Sphinx's naming rule for directives
  nested in a method, so both say `imaplib.IMAP4.Idler.burst`.
- The first comparison had 94 found only by Sphinx: 78 ctypes.wintypes
  classes and six `math` aliases (`comb`, `factorial`, `gcd`, `isqrt`, `lcm`,
  `perm`) written inside `list-table` cells, which the parsers didn't read.
  They do now (see [Bugs this found](#bugs-this-found)).

**The 42 corpus projects** (2026-12-06, sigdrift 0.9.1): 41 have Sphinx docs
(bitarray's are plain RST files). First with `--bare`, plain Sphinx and MyST
without each project's own extensions; then the 12 that differed again with
autodoc and the project's package installed, and psycopg2, whose docs don't
build without their own `conf.py`, with it. 37 are identical. The other 4
differ only where Sphinx can't parse the signature or names it something no
code has:

- llvmlite (12), lmfit (2), pyserial (1): signatures with typos or a stray
  colon (`from_data(data):`, `func(params, *args, **kws):`). Sphinx shows
  them as text; the command line still checks them, the extension can't.
- cryptography (1): `.. method:: openssl_version_text()` nested in
  `.. data:: cryptography.hazmat.backends.openssl.backend`. Sphinx files it
  under `cryptography.hazmat.backends.openssl`, the parsers under no module;
  neither resolves, so neither checks it. Since 1.0.2 the parsers file it
  there too, and since 1.0.3 they no longer do the same to the method after
  it, which Sphinx leaves bare. Cryptography's docs now read the same both
  ways: 768 signatures, no difference.

What the bare run left to a real build was confirmed by one: with autodoc,
methods written inside `autoclass` (Pillow, psycopg, scrapy, tornado) are read
by both, the same way. The comparison also found three parser bugs, listed
[below](#bugs-this-found). Their only effect on the golden corpus: 13
signatures gained or lost in pyopencl, pytest, Sphinx and trio, no finding
changed.

## Generated pages

Real docs put most directives in a few places: at the top level, in a class,
sometimes in a list. `tools/generate_pages.py` writes pages that put them
everywhere else too: in admonitions, block quotes, definition lists, list
items and `list-table` cells, footnotes, under targets and empty comments;
with every option and several signatures; next to comments, literal blocks,
doctest blocks and line blocks whose text only looks like a directive. In
MyST: fences of every length and character, in list items, containers and
`{eval-rst}` blocks, next to code fences and indented code. The pages are
valid, so Sphinx and the parsers should read the same signatures, and
`tools/compare_readers.py` lists the ones they don't.

**Result (2026-12-12, Sphinx 9.0.4, myst-parser, 3,000 RST and 2,000 MyST
pages per seed):** on seeds 5, 6 and 7 the parsers read exactly what Sphinx
read (15,914, 16,530 and 16,191 signatures), with the same module, name,
parameters and `:param` fields.

The first run, on 1.0.0 and with the quirks below still written, differed on
583 of 4,200 pages. Twelve causes, three in the RST parser and nine in the
MyST parser, were fixed in 1.0.1 (the list is under
[Bugs this found](#bugs-this-found)). The golden output did not change: the
43 corpus projects don't use these constructs. Of their 11,430 directives,
for example, none is in a footnote or a doctest block.

**Every night** ([workflow](../.github/workflows/nightly-checks.yml)) the
comparison runs again from a new seed, with the newest Sphinx and
myst-parser, and a difference opens an issue. Before it was switched on, 16
more seeds were run. Three wrote a page that showed a thirteenth cause,
fixed after 1.0.1: a `:module:` option on an `.. attribute::` directive was
not applied to the directives nested in it. One showed a mistake in the
generator: the same target name twice on one page, which stops docutils.
The 16 seeds run after those two fixes all matched (255,065 signatures).

**Before 1.0.2 was released** its one parser fix, that `:module:` option,
was checked by hand against Sphinx 9.2 and 7.3, and turned out to be half of
one: the prefix of a dotted name (`.. attribute:: Widget.colour`) was not
applied to nested directives either. The pages could not have shown it. To
stay clear of the first difference below, the generator nested nothing at
all under a dotted name. Reading Sphinx's naming code for what else it does
that the pages never wrote found two more: which name the content goes under
when a signature is repeated, and `None` as a module's name. The generator
now writes all three, and attributes, data, properties and decorators as
directives of their own. On 1,000 of the new pages 1.0.1 differs from Sphinx
on 152 of 2,387 signatures. The fixed parsers matched Sphinx 9.2.0 on eight
seeds of 5,000 pages (95,762 signatures), and on two seeds each with Sphinx
9.0.4 and with 7.3.7, the oldest supported. (With 7.3.7, outside
`.. type::`: that directive is new in Sphinx 7.4.) On the corpus, 42 of the
43 golden files did not change. In cryptography's, the two methods nested
in `.. data:: cryptography.hazmat.backends.openssl.backend` are now named
under it; neither resolves, before or after.

**In 1.0.3** the three differences that 1.0.2 still left on purpose were
removed:

- **A name after a nested directive.** Inside `.. method:: Outer.run`, Sphinx
  puts nested names under `Outer`, but only until the first nested object
  directive ends; the next one goes under the class around it, or under
  none. The parsers kept the prefix for the whole body.
- **A module set inside a directive that has a `:module:` option.** Sphinx
  puts the earlier module back when that directive ends; the parsers kept
  the new one for the rest of the page.
- **A directive in a `csv-table` cell** was not read. docutils parses every
  cell as a small page of its own.

For the first two the parsers now take Sphinx's own steps: they set the
class and the module before a directive's content and reset them after it,
as its Python domain does, instead of working names out from the nesting.
The generator used to stay clear of both (a `--quirks` option wrote them,
and 63 of 11,873 signatures then differed). It now nests under dotted names
without limit, sets modules inside directives, and writes `csv-table`s
with directives in their cells, in RST and MyST.

Checking MyST's `csv-table` options by hand showed two more differences,
neither of them listed before. MyST reads a directive's options as a
restricted YAML: quotes around a value and a comment after it are not part
of it, and one option it cannot read costs the directive all of them. And
a `:param x:` line right under the fence is one more option to MyST, an
unknown one, not a field.

On 1,000 of the new pages 1.0.2 differs from Sphinx on 849 of 2,815
signatures. The new parsers matched Sphinx 9.2.0 on eight seeds of 5,000
pages (111,712 signatures), and on two seeds each with Sphinx 9.0.4 and
with 7.3.7, the oldest supported. On the corpus, 42 of the 43 golden files
did not change; the one line that did is cryptography's second method,
above. MyST's options were also compared on their own: on 200,000 random
option blocks sigdrift and myst-parser's tokenizer (5.2 and 4.0) read the
same options in all but about 90, each of them a quoted value that goes on
over several lines.

With Sphinx 7.3 the generator is run with `--no-type`: `.. type::` is new
in 7.4, and an older Sphinx reads nothing in it. Since the MyST pages below
it is also run with `--no-breaks`, which leaves out the `---` option blocks
of MyST directives: where a page keeps such a directive from being one, its
dashes are a thematic break inside another block, and docutils before 0.22
stops there with an `AssertionError`.

**In 1.0.4** directives in table cells are read, in grid tables and in
simple ones. `sigdrift/tables.py` follows docutils' own steps (how it finds
where a table ends, traces the cells of a grid table, and cuts a simple
table into rows and columns), so that a table docutils rejects has no cells
and one it accepts is cut into the same cells. The generator writes both
kinds, with directives on one line and on several, header rows, a spanning
row, and tables that start a list item. On 1,200 of the new pages 1.0.3
differs from Sphinx on 739 of 3,960 signatures. The new parser matched
Sphinx 9.2.0 on eight seeds of 5,000 pages (137,867 signatures), and on two
seeds each with Sphinx 9.0.4 and with 7.3.7. The corpus docs hold 437
tables, none with an object directive in a cell, so no golden file changed.

One difference between docutils versions shows here. A grid table with a
combining character in a cell (an `e` followed by U+0301, say) is malformed
to docutils 0.21 and older, and a table to 0.22 and later. sigdrift cuts it
as the newer docutils does.

Looking at what else docutils and MyST parse as blocks showed more of the
same kind in MyST: a fence in a block quote (`` > ```{function} ``), in a
footnote, in a definition list or in a field's body was not read, and a
fence inside an HTML block or an HTML comment was read, though MyST does
not render it. The MyST parser looked at lines one by one, and whether a
line opens a fence depends on every block around it. It now reads a page
with the block rules of MyST's own parser
([Markdown blocks](#markdown-blocks)), and a directive's content as a page
of its own, as MyST does.

The generator writes fences in every one of those blocks, with each block's
own rule for the lines that belong to it: after `> `, after a list marker
of any width, under a footnote label, under a term, in a field's body below
its name and beside it, in HTML that ends at a blank line and in HTML that
does not, after a line of text, after a table and after a link definition.
It also writes what the comparison then showed, each first checked by hand:
text after the name of a directive that takes no argument, which is the
first line of its content; a second footnote of the same name, of which
MyST shows nothing; a heading inside an object directive, after which MyST
puts the rest of the content in a section of the document, so that a
`:param` field there is no longer the directive's; directive names in
capitals, in MyST and in RST.

Two of the differences this showed are in RST, where no one had looked:
on a MyST page an `{eval-rst}` block inside an indented fence loses its
indent, and what was an indented example became a directive at the left
margin after `::`. docutils takes that for a quoted literal block. And a
probe of what may stand above a directive showed that right under a line of
text it is none. The generator now writes both: markup under a line of a
paragraph, of a list item and of a field, under a number that is then no
list item, under the markup and the tables after which a block can start,
and literal blocks quoted with `>` and with a directive's own dots.

On 1,500 of the new pages 1.0.3 differs from Sphinx on 1,875 of 5,443
signatures. The new parsers matched Sphinx 9.2.0 on eight seeds of 5,000
pages (135,890 signatures), and on two seeds each with Sphinx 9.0.4 and
with 7.3.7. Three more seeds had one signature each that only the command
line read: a signature with text after its closing parenthesis, which
Sphinx rejects and the command line reads on purpose. The generator had
written them by accident (a `|` of a signature under a corner of a table's
border, a table with nothing blank under it, a row of a `csv-table` left as
text) and no longer does.

What the command line still reads differently is listed in the
[reference](reference.md#what-the-command-line-reads-differently-from-sphinx):
some places in RST where a directive shares a line with another marker,
what Sphinx rejects, and what only a project's settings say. The Sphinx
extension reads what Sphinx parsed, so it has none of these.

Where Sphinx itself rejects what is written (a signature it can't parse, an
option a directive doesn't have, a `csv-table` whose `:widths:` don't match
its columns), it shows an error and no signature. The command line still
reads the signature, as described under
[Two readers](#two-readers-sphinx-and-sigdrifts-parsers).

## Markdown blocks

MyST parses a page with markdown-it-py. `sigdrift/mdblocks.py` is that
parser's block level again: the same rules, in the same order, each a port
of the function of the same name (markdown-it-py 4.4, mdit-py-plugins 0.8,
and MyST's own rules), with what they do to a line's indent and markers
kept step for step. It builds no tokens and keeps what sigdrift reads: the
fences, the fields and the headings at the top of a page, and the footnote
definitions.

`tools/compare_blocks.py` gives random pages to both and compares what they
find: where each fence starts and ends, its text, its content line by line
and how deep it is nested. The pages are made of everything the rules look
at (markers of every kind, indents and tabs, HTML, tables, link
definitions): half of them lines of random pieces, half lines that keep to
the blocks they open, as real pages do. On two million pages they found
the same on every one.

The first run of 20,000 pages found one difference, where the original
counts columns as characters in the body of a field that has a tab before
it. Pieces added later found one more kind: a link definition whose
destination is refused only once its entities are read (`&#106;avascript:`).
The comparison also found what markdown-it itself gets wrong, a few tens
of pages in a million, which it leaves out and counts: pages it failed on up
to 4.3 (an `IndexError` on a comment line or front matter that ends a page
with no newline), and pages whose first line is a field with a tab after
its name, where it takes characters from the end of the page for the start
of the line. sigdrift reads the first as if the page ended in a newline,
which is how markdown-it-py 4.4 reads them, and the second as they are
written.

Two things are not copies of the original. A link definition
(`[label]: destination "title"`) is read with the original's steps, and its
destination is checked against the link kinds markdown-it refuses with its
escapes and entities put back, but without the original's URL normaliser.
And what a table row holds is counted, not kept.

**Every night** ([workflow](../.github/workflows/nightly-checks.yml)) the
comparison runs on 200,000 new pages, with the newest markdown-it-py,
mdit-py-plugins and myst-parser, and a difference opens an issue. The
first one it opened was not a bug in the port. On 16 December 2026
markdown-it-py 4.4.0 and mdit-py-plugins 0.8.0 came out, and myst-parser
5.2.1 the day after. That night and the next two, 19, 14 and 15 of the
200,000 pages read differently
([issue 72](https://github.com/thejesh23/sigdrift/issues/72)). With the
versions before, the same pages all read the same.

Of those 48 pages, 47 were one change (a fence left open at the end of a
block quote) and one was another (a marker in a definition list). Reading
what the three releases had changed, file by file, showed three more that
no random page had met: the white space an HTML tag may hold, the label
and the title of a link definition, and a backslash in a field's name. It
also showed one outside the block rules: MyST 5.2.1 no longer drops what
follows an attribution in an `{epigraph}`, and takes only the lines of the
attribution itself for text. The command line had read a directive there.

Each of the six was checked by hand against the old versions, the new ones
and Sphinx, and 1.0.5 follows the new ones
([what older versions read differently](reference.md#what-the-command-line-reads-differently-from-sphinx)).
Two million pages from ten seeds, those of the three nights among them,
then read the same. Against markdown-it-py 4.3 the new port differs on the
same 19, 14 and 15 pages. The part that follows MyST's attributions was
compared with MyST's own code on four million random contents, and the
generated pages of the three nights matched Sphinx 9.2.0 with the new
versions on all 50,498 signatures.

## Checked against real calls

The checks above compare sigdrift with Sphinx (what is read) and with
golden files (what changed). This one compares its answers with Python's
([`tools/oracle.py`](../tools/oracle.py), every night next to the fuzzer).

- It writes small callables at random: plain and async functions,
  generators, methods, class and static methods, inherited ones, classes
  built by `__init__`, `__new__`, both, or a metaclass, exceptions,
  dataclasses, named tuples, callable instances, and functions behind
  `functools.wraps`, stacked decorators, `partial`, `partialmethod`,
  `lru_cache`, `singledispatch`, `singledispatchmethod` and
  `contextmanager`.
- Each gets several documented signatures: the exact one, and versions
  with a parameter renamed, added, dropped or swapped, a missing `/` or
  `*`, the old bracket notation, names for what `*args` takes, a spelled-out
  `self`, and a second signature in the same directive.
- Every parameter a signature presents as a keyword is then really passed
  as a keyword, with a call that is right in every other way, and the result
  is compared: a finding must mean the call fails, a failing call must mean
  a finding (where the docs describe keywords), a suggested name must work,
  and the code must fit. A call that fails over something else, such as a
  required parameter the docs leave out, is not counted either way.

On its first runs it found three bugs, now fixed: stacked decorators, a
class with both `__new__` and `__init__`, and a single-dispatch function
whose first parameter has a default. Against 1.0.5 it reports the
single-dispatch bug fixed after that release within seconds; a test keeps
it that way. Since then: 140,000 callables, over 2 million calls, on Python
3.11 to 3.16, without a disagreement.

## Fuzzing

`tools/fuzz.py` starts from the generated pages above and from small `.po`
files, damages each with a few random edits, and runs it through everything
the command line does with a page: the RST or MyST parser, the parameter
parser and the checker (against standard-library callables), or the `.po`
reader and the translation check. An input fails if it raises anything but
an error the command line reports as bad input, or takes longer than half a
second. The edits drop, repeat, indent and splice lines, stretch one
character into a long run, and insert text that broke a parser before.

It can't tell a wrong answer from a right one; the checks above do that. It
shows that no page, however broken, makes sigdrift crash or crawl.

**Does it find real bugs?** Run on 1.0.0, it finds within a minute the three
that release had of this kind: the crash on `:param  : text`, the patterns
that backtrack on a run of spaces, and the crash on a `.po` charset Python
can't decode. The fuzzing done before 1.0.0 put 12 million inputs through
the same code and found none of them: its edits never wrote two spaces after
`:param`, or 2,000 in a row.

**Every night** ([workflow](../.github/workflows/nightly-checks.yml)) it
runs for five minutes on each core, on Python 3.11 and 3.15, from new seeds.
A failing input is saved with its traceback, and `--replay` runs it again.

**What a page can cost.** Random edits don't build the worst pages, so those
were built by hand: tables made to look like corners everywhere, the marker
of every kind of block repeated thousands of times, fences never closed.
Nearly all take under two seconds per megabyte. The costliest
are MyST directives nested as deep as they are read, 150 levels, each of
which is a page of its own inside the last: 14 seconds per megabyte, 3
seconds for a page of 200 KB. Nothing grows faster than the page does.

## Unit tests

`tests/` runs on every pull request ([CI](../.github/workflows/ci.yml)): 9
operating-system and Python combinations, plus a job with the oldest
supported Sphinx. They cover the RST and MyST parsers, parameter parsing,
the matching rules, ignores, baselines, configuration, the command-line output
formats and the Sphinx extension. Each bug listed below has a test.

They run again every night, with the newest Sphinx and myst-parser
([workflow](../.github/workflows/nightly-checks.yml)). A release of one can
change what the comparisons above do not look at: the line numbers the
extension is given, for one, which decide where a finding points and which
ignore comment it sees.

## Parsing and keyword decisions

sigdrift is checked against two independent sources of truth on real projects,
with [`tools/validate.py`](../tools/validate.py):

1. **Parsing.** Every name sigdrift reads from the docs should appear in the
   project's published Sphinx inventory (`objects.inv`), which Sphinx itself
   produced. A missing name usually means sigdrift got the module or class
   nesting wrong, or read text Sphinx doesn't build.
2. **Keyword decisions.** sigdrift decides each documented keyword with
   `inspect.signature().bind_partial()`. The harness decides again from the
   function's code object (argument names, positional-only count, `**kwargs`),
   following `__wrapped__` to the real function. Callables written in C or Rust
   have no code object and are counted separately.

### Results (2026-12-07)

42 projects plus CPython's docs. Packages were installed from PyPI wheels, and
docs were taken from the git tag of the installed version. Three projects
(bitarray, oracledb, pyzmq) have no hand-written signatures, so the table lists
the other 39. CPython was checked on a 3.16 build without Tk, so `tkinter` and
`turtle` count as unresolved.

| | |
|---|---|
| Keyword decisions confirmed by the code-object check | **8,445 of 8,445** |
| Parsed names found in Sphinx's inventory | **11,418 of 11,796 (96.8%)** |
| Projects matching their inventory exactly | 26 of the 38 with one |

An earlier version of this page counted CPython twice, and said 44 projects,
18,759 names and 13,484 decisions; that was corrected to 11,129 names and
7,989 decisions. The numbers above are from the run after the review fixes of
2026-12-07; the run before them, after reading list items and table cells
(which added 214 llvmlite and 91 CPython signatures), had 8,451 decisions and
11,417 names. The differences: names that only resolved through the old
bare-name fallback are unresolved now (CPython's `logging.logging.Formatter`,
moderngl's `moderngl.moderngl.create_context`), `Idler.burst` now has
Sphinx's name, and tenacity's README, a symlink to its index page, is read
once.

The remaining inventory gaps have known causes outside sigdrift:

- funcy: the run set `default-module funcy`, while funcy's own inventory uses bare names.
- moderngl: the published docs are newer than the release that was checked.
- Sphinx: its test fixtures and deliberately rendered `:no-index:` examples.
- CPython (3 names): all are marked `:noindex:`, so Sphinx leaves them out on
  purpose. A fourth, `Idler.burst`, nested under a method, is filed by Sphinx
  as `imaplib.IMAP4.Idler.burst`; the command line now names it that way too,
  as the extension does, so neither can check it.
- llvmlite (12 names): signatures with typos Sphinx can't parse, such as
  `from_data(data):` and `sdiv(other)a`. Sphinx shows them as text and
  registers nothing; the command line still checks them.

| Project | Directives parsed | In Sphinx's inventory | Keyword decisions confirmed | Not in Python (C/Rust) | Signatures checked | Unresolved |
|---|---|---|---|---|---|---|
| aiohttp | 349 | 349/349 | 571/571 | 0 | 183 | 2 |
| bitstring | 156 | 156/156 | 166/166 | 0 | 109 | 0 |
| CPython (Doc/) | 7956 | 7760/7763 | 5353/5353 | 1404 | 3205 | 997 |
| cryptography | 768 | 767/768 | 471/471 | 407 | 465 | 4 |
| distlib | 118 | 118/118 | 114/114 | 0 | 68 | 0 |
| doit | 10 | 1/2 | – | 0 | 0 | 0 |
| eventlet | 16 | 16/16 | 23/23 | 0 | 11 | 0 |
| funcy | 163 | 0/163 | 231/231 | 5 | 143 | 0 |
| h5py | 74 | 74/74 | 102/102 | 13 | 54 | 0 |
| llvmlite | 319 | 302/314 | 393/393 | 0 | 170 | 41 |
| lmfit | 4 | 2/4 | – | 0 | 0 | 2 |
| moderngl | 126 | 30/126 | – | 0 | 0 | 52 |
| multidict | 44 | 39/39 | – | 1 | 1 | 4 |
| mutagen | 6 | 6/6 | – | 0 | 0 | 1 |
| numba | 125 | 119/119 | 143/143 | 1 | 82 | 16 |
| pebble | 23 | 23/23 | 27/27 | 0 | 10 | 0 |
| Pillow | 72 | 66/72 | 145/145 | 7 | 38 | 9 |
| psycopg | 13 | 9/10 | 20/20 | 0 | 8 | 4 |
| psycopg2 | 112 | 112/112 | 20/20 | 0 | 7 | 22 |
| pycryptodome | 21 | n/a | 12/12 | 1 | 8 | 4 |
| pygame | 802 | 735/743 | – | 0 | 6 | 16 |
| pyinstaller | 3 | 3/3 | – | 0 | 0 | 1 |
| pynacl | 59 | 59/59 | 118/118 | 0 | 40 | 0 |
| pyopencl | 188 | 187/187 | 148/148 | 61 | 79 | 17 |
| pyOpenSSL | 8 | 8/8 | 2/2 | 0 | 1 | 0 |
| pyro5 | 21 | 21/21 | – | 0 | 0 | 13 |
| pysam | 3 | 3/3 | – | 0 | 0 | 1 |
| pyserial | 87 | 86/87 | 63/63 | 3 | 40 | 4 |
| pytest | 9 | 9/9 | – | 9 | 5 | 0 |
| python-rapidjson | 18 | 18/18 | – | 6 | 3 | 4 |
| scapy | 8 | 8/8 | – | 0 | 0 | 8 |
| scrapy | 114 | 114/114 | 53/53 | 2 | 26 | 21 |
| setuptools | 101 | 101/101 | 106/106 | 0 | 71 | 4 |
| simplejson | 13 | 13/13 | 113/113 | 0 | 13 | 0 |
| sphinx | 143 | 49/133 | 8/8 | 11 | 13 | 26 |
| tenacity | 6 | 6/6 | – | 0 | 0 | 6 |
| tornado | 12 | 12/12 | – | 0 | 0 | 1 |
| trio | 11 | 11/11 | 3/3 | 0 | 3 | 2 |
| ua-parser | 3 | n/a | – | 0 | 0 | 2 |
| yarl | 29 | 26/26 | 40/40 | 0 | 19 | 0 |

## Recall on real docs fixes

The checks above test what sigdrift reports. This one, run on 2026-12-06,
tests what it misses:
real pull requests from the past year that fixed a documented parameter name,
used as an answer key. [`tools/recall.py`](../tools/recall.py) takes each
signature line a PR changed, runs sigdrift on the file before the PR, and
again after it.

**CPython** (`Doc/`, 112 PRs searched, 76 renamed-parameter cases, run on a
3.16 build):

| | |
|---|---|
| Caught before the fix | **62 of 76** (SD001: 47, SD002: 15) |
| Clean after the fix | 72 of 76 |

The 14 misses:

- 12 use the old `foo(a[, b])` notation (`list.pop([i])`, `str.index(sub[,
  start[, end]])`, `zlib`'s `flush([mode])`), which sigdrift skips by default.
  With `--include-brackets`, `list.pop` and `list.index` are caught; `deque.index`
  and `OrderedDict` have no introspectable signature; `zlib.Compress` isn't
  importable under that name; `UserDict([initialdata])` binds through
  `**kwargs` to an optional parameter, which is left quiet on purpose.
- `inspect.getattr_static`: the PR changed how the default is shown, not a name.
- `SSLContext.set_outer_alpn_protocols`: not in the build that was checked.

The 4 cases not clean after their fix are `index` methods still documented
without `/` though they're positional-only (SD002, off by default).

This run found one real gap, now fixed: `assertRaises`, `assertRaisesRegex`,
`assertWarns` and `assertWarnsRegex` documented `exception`/`warning` for a
required `expected_exception`/`expected_warning` that `**kwargs` hid.

**Other projects** (28 repos with hand-written docs, 33 PRs found by title):
every renamed-parameter case was caught: aiohttp's `UnixConnector`
(`conn_timeout`), Pillow's `ImageDraw.getdraw` (`hints`), and all 26 cases in
the fixes sigdrift itself had found (aiohttp, cryptography, h5py, pyserial).
Two aiohttp PRs removed parameters (`DummyCookieJar(loop)`,
`FormData.add_field(content_transfer_encoding)`) that the released 3.14.5
still accepts, so sigdrift is right to stay quiet against that release. The
rest were out of scope: changed defaults or keyword-only markers (pytest,
aiohttp), docstrings in `.py` files (psycopg, Pillow, pyzmq, numba), or not
about the docs at all.

The new `**kwargs` rule found three more real cases on the validation
projects, each proved by calling it as documented: aiohttp
`TestClient(app_or_server)`, distlib `DirectoryLocator(base_dir)` and eventlet
`import_patched(modulename)`. It added no false positives.

## `:param` fields (SD004)

SD004 came from a maintainer's review: [pyca/cryptography#16136](https://github.com/pyca/cryptography/pull/16136)
renamed `scts` to `signed_certificate_timestamps` in two signatures but left
`:param list scts:` under them. Nothing in SD001 to SD003 reads fields.

It was run on the same 42 projects and CPython (`tools/fields.py`). They have
3,283 parameter fields (315 in CPython). 19 findings:

| Project | Where | Field | Code says | Checked against |
|---|---|---|---|---|
| CPython | library/dbm.rst | `dbm.dumb.open`: `:type database:` | `filename` | code |
| aiohttp | abc.rst, client_reference.rst | `filter_cookies`: `:param response_url:` (twice) | `request_url` | code |
| Pillow | PIL.rst | `iTXt.__new__`: `:param value:` | `text`; `iTXt(value=...)` raises `TypeError` | code |
| cryptography | symmetric-encryption.rst | `reset_nonce`: `:type data:` | `nonce` | code |
| distlib | reference.rst | `PackageIndex`: `:param mirror_host:` | no such parameter | code |
| distlib | reference.rst | `upload_file`: `:param file_name:` | `filename` | code |
| moderngl | context.rst | `Context.texture`, `texture_cube`: `:param internal_format:` | missing from the signature line | docs |
| moderngl | texture.rst | `Texture.bind_to_image`: `:param texture:` | not in the signature line | docs |
| moderngl | vertex_array.rst | `VertexArray.bind`: `:param location:`, `:param format:` | `attribute`, `fmt` in the signature line | docs |
| pycryptodome | hash/md5.rst, hash/sha1.rst | `update(msg)`: `:type param:` | `msg` | docs |
| pyro5 | servercode.rst | `serve`: `:type ns:` | `use_ns` | docs |
| Sphinx | tests/roots/ (4) | test fixtures, not API | | docs |

"Checked against code" means the object was imported and the name compared
with its real signature; every one was confirmed. "Docs" means the object
couldn't be imported here (moderngl needs OpenGL; the others are pages without
a module), so the field was compared with the signature line above it, and the
two disagree.

The first run on the 42 projects had 25 findings. Reading them led to three
rules, each with a test, which brought it to 18:

- A positional-only parameter's name isn't part of the API, so a field may
  call it anything (pygame's `get_device(object, /)` documented as
  `:param int index:`).
- Without the code, a signature written with `...` is open-ended, and a name
  anywhere in the signature text counts, even if parsing a loose signature
  such as `serve(objects [host=None, ...])` lost it (pyro5, moderngl).
- Suggestions skip `cls` (Pillow's `__new__`).

The cost of the `...` rule: moderngl's `vertex_array` documents
`:param skip_errors:` but writes a default as `...`, so that field is not
checked.

To confirm SD004 changed nothing else, SD001 to SD003 were run on every
project with the 0.7.1 code and with the new code: the same findings, line for
line, and the same checked and unresolved counts.

## Findings confirmed by calling

A finding is only as good as the bug behind it. Before anything was reported
upstream or listed in the README, it was checked like this:

- **Proved by calling:** the callable was called with the documented name and
  raised `TypeError`, and called with the real name and got past argument
  binding.
- **Still present:** the wrong line is still on the project's main branch, and
  the code there still uses the other name.
- **Not a stub question:** no type stub or interface disagrees with the code.

The README's [results table](../README.md#results-on-real-projects) lists the
projects where findings were reported. Findings that turned out to be
sigdrift's mistakes became the bugs listed below.

**Every finding of one night on CPython.** On 2026-12-20 the 203 findings of
that night's [run on CPython `main`](#cpython-nightly) (default codes, on
Linux) were read one by one, with the documented line, the real signature
and the history of both:

- A build of the same commit on macOS reproduces 200 of them. Each of the
  200 was called with the documented name as a keyword, and every call
  raised `TypeError`.
- 4 of the 203 were sigdrift's mistakes, from two causes
  ([below](#bugs-this-found)): the 3 that only the Linux run reports, and 1
  where the name sigdrift suggested fails as well.
- For the other 199 the documented name does not work as a keyword, as
  reported. Whether the docs should change is another question, and the
  maintainers': some names are chosen for the docs on purpose, and an
  `ignore` entry or a baseline is the answer there.

## Bugs this found

- Example directives inside `::` literal blocks and `code-block`s were read as
  real ones (Sphinx's docs).
- `automodule`, `autoclass` and `autoexception` didn't set the module or class
  for hand-written directives inside them (tornado, psycopg2, scrapy).
- A dotted name under a module of the same prefix was reported with the module
  twice (`asyncio.asyncio.subprocess.Process`). 0.6.0 special-cased such names;
  the real cause, found later, was the `:module:` option below.
- A function in a class body documented with `.. function::` lost its first
  parameter, as if it were `self` (numba's `cuda.shared.array`).
- `__name` parameters, positional-only by typing convention and stored as
  `_Class__name`, were reported as renamed instead of positional-only
  (psycopg's Protocol classes). Fixed in 0.6.0, like those above.
- A name that binds only because of `**kwargs` wasn't reported, even when it
  left a required parameter unset (`assertRaises(exception)`). Found by the
  recall test, fixed in 0.7.0.

Found by explaining every CPython name missing from its inventory, and fixed
in 0.7.1:

- A directive's own `:module:` option was ignored, so
  `.. function:: find_library(name)` with `:module: ctypes.util` was read as
  `ctypes.find_library` and never checked (CPython's ctypes and
  multiprocessing docs). An empty `:module:` means the name is complete.
- Type parameters (`.. class:: Reader[T]`) stopped the signature from being
  read, so methods nested inside lost their class (CPython's io docs).
- A class directive naming several classes nested its methods under the first
  name; Sphinx uses the last (`Sequence` / `MutableSequence` in
  collections.abc).

Found by comparing the command line with Sphinx's own reading
([Two readers](#two-readers-sphinx-and-sigdrifts-parsers)):

- Directives inside list items and table cells (`* .. function::`,
  `* - .. function::`) weren't read: 214 llvmlite signatures and CPython's
  `math` aliases were never checked. A directive in a list item right after a
  class was also nested inside it, though RST puts it outside.
- Checking the new llvmlite findings by calling showed a matching bug.
  `inspect.signature()` follows a decorator's `__wrapped__`, but a call binds
  against the wrapper, the function that runs. llvmlite's `IRBuilder.add` is
  `wrapped(self, lhs, rhs, name='', flags=())` around
  `add(self, lhs, rhs, name='')`, so `flags=` works, and sigdrift would have
  reported it 23 times. A wrapper's own parameters now decide unless it takes
  `**kwargs`. The code-object cross-check followed `__wrapped__` the same way,
  which is why it agreed; it now follows the same rule. The 32 llvmlite
  findings left all raised `TypeError` when called as documented.
- Comparing all 41 corpus projects with Sphinx docs found three more. One
  space before the `::` (`.. class :: vec`, pyopencl) is allowed by docutils;
  the parsers missed the directive. A directive continuing the arguments of
  another (`.. rst:directive:: .. py:function:: name(parameters)` with a
  second `.. py:function::` line under it, in Sphinx's docs) was read as a
  real one, 8 times. And `.. function:: hookimpl` with a `:decorator:` option
  is shown as `@hookimpl`, a usage like `.. decorator::`, which the parsers
  now skip too (pytest, trio).

Found by a production-readiness pass over 1.0.0, each reproduced before it
was fixed in 1.0.1; the full list is in the changelog.

- By documenting objects that misbehave when they are looked at: a lookup
  that raised `SystemExit` (a lazy import of a module that calls
  `sys.exit()`) ended sigdrift with that status and no output, a pass if the
  status was 0. A proxy whose `__class__` raises ended the run as a crash.
- By reading the code for inputs the fuzzer had not tried: `:param  : text`
  (no name) crashed; three patterns took cubic time on a run of spaces; a
  form feed or U+2028 shifted every later line number, and split a `.po`
  string in two.
- By running it as people do: `sigdrift docs/ | head` ended in a traceback
  and status 120.
- By [generated pages](#generated-pages): in MyST, a code fence that starts
  a list item hid every directive up to the next fence, as did an inner
  fence left open; bare colon fences were read as code; `{eval-rst}` blocks
  ignored the `:module:` option of the directive around them, and their
  `:param` fields were not that directive's. In RST, directives in footnotes
  were skipped, and lines of doctest blocks and line blocks that look like
  directives were read.

Found by the first seeds of the nightly comparison, after 1.0.1:

- A `:module:` option on an `.. attribute::`, `.. data::` or `.. property::`
  directive was not applied to the directives nested in it, as it is on a
  function or a class. Three of 16 seeds wrote such a page.

Found by checking that fix against Sphinx by hand before 1.0.2 was released,
and by reading Sphinx's naming code for cases the generated pages left out:

- The prefix of a dotted name on such a directive was not applied either:
  a method nested in `.. attribute:: Widget.colour` was read as a module's
  function. The one case in the corpus, in cryptography, had been put down
  to Sphinx's naming a week earlier instead of being fixed.
- With several signatures of which one is repeated (`Foo(a)`, `Bar(b)`,
  `Foo(a, b)`), Sphinx nests the content under the last new name, `Bar`; the
  parsers took the last line.
- `.. module:: None` and `:module: None` name a module called None; only
  `.. currentmodule:: None` means no module. The parsers read all three as
  no module, so a name under them could be matched against a builtin.
- In MyST, a `:module:` option was dropped when the directive's own
  signature could not be read. And a function with the `:decorator:` option
  (sphinxcontrib-trio) is not checked, but its name and options still apply
  to what is nested in it.

Found by hand, while removing the differences that 1.0.2 had left on
purpose, and fixed with them in 1.0.3:

- In MyST, quotes around an option's value were part of it when the option
  was written as `:module: "pkg"` (in a `---` block they were not), and so
  was a `# comment` after it. And `:module:pkg`, which MyST cannot read and
  which costs the directive all its options, was read as an option.
- In MyST, `:param x:` lines right under a directive's fence were checked as
  fields. To MyST they are options, unknown ones, and the built page does
  not show them.
- A directive in a cell of a grid table or of a simple table was not read.
- In MyST, a fence in a block quote, in a footnote, in a definition or in a
  field's body was not read, and a fence in an HTML block or an HTML comment
  was read. The parser looked at lines one by one; it now follows the block
  rules of MyST's own parser.
- In MyST, a directive name in capitals (`{Function}`) was not read, and
  `{function}f(x)`, which MyST takes for code, was. Text after the name of
  a directive that takes no argument was not read as its first line, and
  a second footnote of the same name, of which MyST shows nothing, was read.
- In MyST, a `:param` field after a heading in a directive was checked as
  the directive's own. MyST starts a section of the document at the heading
  and shows the field there. The generated pages found this one.
- In RST, a directive right under a line of text, with no blank line, was
  read. To docutils it is more of the paragraph. So is a directive after
  `::` and a blank line when it is not indented: a quoted literal block.
- In RST, a directive name in capitals (`.. Function::`) was not read.
- The Sphinx extension looked for the ignore comment above a MyST directive
  at the wrong line on a page with a form feed or a Unicode line separator:
  it counted lines as docutils does, and MyST counts line endings only.

Found by the nightly comparison with markdown-it on the day markdown-it-py
4.4 came out, and by reading what that release, mdit-py-plugins 0.8 and
myst-parser 5.2.1 changed (in 1.0.5):

- Five block rules that the new versions read another way, which the block
  reader still read the old way: a fence left open at the end of a block
  quote, white space in an HTML tag, the label and the title of a link
  definition, a marker indented under a definition, and a backslash before
  a colon in a field's name.
- In a MyST `{epigraph}`, `{highlights}` or `{pull-quote}`, a directive in
  the lines of an attribution (`-- Author`) was read. MyST takes those
  lines for text.
- In RST, a directive in lines indented under an attribution in a block
  quote is read, and docutils takes those lines for text too. This one is
  not fixed: it is on the list of
  [known differences](reference.md#what-the-command-line-reads-differently-from-sphinx).

Found while checking those fixes against Sphinx line by line, where the
nightly comparison does not look (it compares what is read, not on which
line):

- On a MyST page, the Sphinx extension reported a directive inside another
  one a line or more too low, and did not find the ignore comment above
  it. MyST counts a line too many for each directive written with colons
  that starts with another one, and the extension is given MyST's numbers.
  It now looks the line up in the file. The same happened, on the command
  line too, after a form feed inside a directive.

Found by reading every finding of one night's run on CPython `main`
(2026-12-20, after 1.0.5):

- `importlib.resources.as_file(traversable)` was reported as renamed, with
  `path` as the real name. `as_file` is a `functools.singledispatch`
  function, which takes its first argument by position only: `path=` fails
  too. Such a parameter is now positional-only, also in a
  `functools.singledispatchmethod`.
- On Linux, the `headers`, `trailers` and `flags` of `os.sendfile` were
  reported as parameters that do not exist. The docs give them in a second
  signature, for macOS and FreeBSD. When one signature of a directive is
  exactly the real one, names that only its other signatures have are no
  longer reported.

Found by running 1.0.6 on the docs of about 120 projects outside the corpus,
on eight translations of CPython's docs, and by comparing what the two
readers read in the former:

- The special methods behind operators (`__getitem__`, `__contains__`,
  `__eq__`) were checked as if people called them with keywords: all five
  findings in pygit2, six of fifteen in peewee.
- `.. method:: open(...)` with no class and no module was compared with the
  builtin `open`: eight false findings in one line of PyMuPDF.
- Methods under a `currentmodule` that names a class were not checked: 25 in
  Django, with two renamed parameters among them.
- A directive indented under a link target (`.. _name:`) and a blank line
  was not read, and a `:param` line right under text was read as a field.
  Both by comparing the readers; the generated pages now have both.
- In the extension, `:param type_:` lost its underscore (to RST it is a
  link) and was reported as naming no parameter.
- `None` in a signature was taken for a parameter's name, `class\_` was not
  checked, and the docs of SQLAlchemy, in a folder named `build`, were not
  found.
- A translated word was named as the replacement of a parameter when it was
  another word's translation.

Found in two further rounds of projects, before the next release. The first,
about 130 projects with few signatures, showed that a method from Twisted's
`proxyForInterface`, documented by treq, had `protocol` reported as a wrong
name for `oself`. The second took the 15,000 most downloaded packages on PyPI,
counted the signatures written by hand in the docs of each source package, and
ran sigdrift on the ones with five or more that had a wheel to install: 82
projects, about 2,000 signatures checked. Every finding was read next to the
real signature, and the 138 of SD001 and SD003 that are left were decided again
from the code object (128) or by calling (8); the other two are examples of
directives, on a page without a module, compared with the builtin `compile`. Of
the 164 in the default codes, 14 were false, from five causes:

- C methods whose text signature leaves the receiver out: `name` in
  turbohtml's `has_attribute(name, /)` was taken for it.
- patsy's `scale(x)`, a function around a class that takes nothing, was read
  as taking nothing itself.
- `.. class:: In(object)` in pytensor names the base class.
- `zeros_like(model, dtype=None)`, also in pytensor, spells the receiver,
  which the code calls `model`.
- A tuple parameter, `(suffix, mode, type)` in modulegraph, was split.

In the opt-in codes, `__eq__` and `__init__` documented outside their class
were compared with those of the module object, and SD006 was reported after
`...`, where nothing says that a parameter has a position.

Found by a review of 0.9.1 by three AI reviewers (two Fable, one Opus),
each finding reproduced before it was fixed; the full list is in the
changelog. The ones that gave wrong answers:

- The Sphinx extension's default reader dropped every directive inside a MyST
  `{eval-rst}` block: MyST parses it into a separate document, and the
  signatures stored there were lost (since 0.9.0).
- A name the documented module lacks fell back to the bare name and to
  builtins, so `json.open` was compared with `builtins.open`.
- A class with an argument named like a base class, which includes every
  class with an `object` argument, was skipped whole.
- `bind_partial()` accepts some positional-only names as keywords since
  Python 3.12, so SD002 missed 175 of them in CPython's docs.
- On Python 3.14+, an annotation naming a `TYPE_CHECKING`-only import hid
  the whole signature.
- Directives inside RST comments were checked; `'\\'` defaults, `\*args`
  and commas inside annotations were misread.

## Running it

```console
$ python tools/validate.py aiohttp path/to/aiohttp out.json \
    --inventory https://docs.aiohttp.org/en/stable/objects.inv
```

Run it with the Python environment that has the project and sigdrift
installed. `--inventory` also takes a local `objects.inv` file. Set
`SIGDRIFT_SRC=/path/to/sigdrift/src` to test an unreleased checkout.

The golden corpus needs only `git` and `uv` 0.13 or later. The first run
installs and clones everything into the work folder (about 3 minutes); later
runs take seconds:

```console
$ python tools/golden.py ~/golden-work            # compare; exit 1 on any change
$ python tools/golden.py ~/golden-work --update   # accept the new output
```

The comparison with Sphinx on generated pages, and the fuzzer (`--seed`
repeats a run; the nightly log names the seed it used):

```console
$ python tools/generate_pages.py pages --seed 1
$ python tools/compare_readers.py pages --strict    # exit 1 on any difference
$ python tools/compare_blocks.py --count 200000     # exit 1 if markdown-it finds other fences
$ python tools/fuzz.py --seconds 60 --jobs 4        # exit 1 on a crash or a slow input
$ python tools/fuzz.py --replay fuzz-failures/rst-IndexError-1a2b3c4d/input.rst
```

For SD004, run `tools/fields.py` the same way:

```console
$ python tools/fields.py aiohttp path/to/aiohttp out.json
```

For recall, list the pull requests as `number<TAB>state<TAB>title` lines and
run, with `gh` signed in:

```console
$ python tools/recall.py python/cpython candidates.tsv out.json
```
