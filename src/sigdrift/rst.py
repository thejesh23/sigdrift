"""Pull callable signatures out of hand-written Sphinx reStructuredText.

Only the Python domain directives that document something callable are read
(``function``, ``method``, ``class`` and friends). The parser tracks
``module`` / ``currentmodule`` and the class a nested ``method`` belongs to,
so each signature comes back with the dotted name needed to import it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

# Directives whose arguments are call signatures we can check.
CALLABLE_DIRECTIVES = frozenset(
    {
        "function",
        "method",
        "class",
        "exception",
        "classmethod",
        "staticmethod",
        "coroutinefunction",
        "coroutinemethod",
        "awaitablefunction",
        "awaitablemethod",
        "abstractmethod",
    }
)
# Directives that open a scope for nested methods.
CLASS_DIRECTIVES = frozenset({"class", "exception"})
# The Python domain's other object directives. They document nothing to
# call, but a dotted name or a `:module:` option on one applies to what is
# nested in it, as on a function.
OTHER_OBJECT_DIRECTIVES = frozenset({"attribute", "data", "property", "type", "decorator", "decoratormethod"})
# autodoc directives that set the module or open a class scope for any
# hand-written directives nested inside them.
AUTO_CLASS_DIRECTIVES = frozenset({"autoclass", "autoexception"})
# Directives whose content is literal text (examples), never real directives.
LITERAL_DIRECTIVES = frozenset(
    {
        "code-block", "code", "sourcecode", "parsed-literal", "doctest", "testcode",
        "testoutput", "testsetup", "testcleanup", "ipython", "jupyter-execute",
        "productionlist", "math", "raw", "csv-table", "graphviz", "mermaid", "prompt",
        "line-block",
    }
)

# A directive may start a list item or a list-table cell: `* .. function::`,
# `#. .. class::`, `* - .. function::`. Its indent is then the column of "..".
# As in docutils, one space may come before the "::" (`.. class :: vec`).
_LIST_MARKERS = r"(?:(?:[*+-]|#\.|\d+[.)])[ \t]+)*"
_DIRECTIVE = re.compile(
    rf"^(?P<indent>\s*{_LIST_MARKERS})\.\.\s+(?:py:)?(?P<name>[a-z][a-z-]*) ?::\s*(?P<arg>.*)$"
)
# Any directive, of any domain (`.. rst:directive::`): its arguments may run on.
_ANY_DIRECTIVE = re.compile(rf"^(?P<indent>\s*{_LIST_MARKERS})\.\.\s+[\w.:-]+ ?::(?:\s|$)")
# Any other explicit markup: a comment, a target, a footnote or a substitution.
_EXPLICIT_MARKUP = re.compile(rf"^(?P<indent>\s*{_LIST_MARKERS})\.\.(?:\s|$)")
# The leading whitespace and list markers of a line: its text starts after them.
_LIST_PREFIX = re.compile(rf"\s*{_LIST_MARKERS}")
# A footnote or citation: `.. [1] text`, `.. [#name]`, `.. [CIT2002]`. Unlike
# a comment's, its indented body is rendered, directives included.
_FOOTNOTE = re.compile(rf"^\s*{_LIST_MARKERS}\.\.\s+\[[^\]\s]+\](?:\s|$)")
# A doctest block starts at ">>>" and runs to the next blank line.
_DOCTEST = re.compile(r"^\s*>>>(?:\s|$)")
_OPTION = re.compile(r"^\s*:[\w-]+:")
_OPTION_VALUE = re.compile(r"^\s*:(?P<key>[\w-]+):\s*(?P<value>.*)$")
# An RST comment (Sphinx never renders it) placed just above a directive:
#   .. sigdrift: ignore                  -> skip the whole signature
#   .. sigdrift: ignore urlstring, parts -> skip only these parameters
_IGNORE = re.compile(r"^\s*\.\.\s+sigdrift:\s*ignore\b(?P<params>.*)$")

#: Marker in DocSignature.ignored meaning "every parameter".
IGNORE_ALL = "*"


def ignored_names(params: str) -> frozenset[str]:
    """The names a ``sigdrift: ignore`` comment lists, or :data:`IGNORE_ALL`.

    A reason may follow ``--`` or ``#``: ``.. sigdrift: ignore data -- legacy name``.
    """
    params = re.split(r"--|#", params, maxsplit=1)[0]
    names = [n for n in re.split(r"[\s,]+", params) if n]
    return frozenset(names or [IGNORE_ALL])

#: Sphinx's Python-domain field names that name a parameter:
#: ``:param x:``, ``:param int x:``, ``:keyword x:``, ``:type x:``, ...
PARAM_FIELDS = frozenset(
    {"param", "parameter", "arg", "argument", "keyword", "kwarg", "kwparam", "type", "paramtype"}
)
# A field-list item: `:param list scts: A list of ...`. The argument starts
# and ends with a character that is not a space, so no two parts of the
# pattern can match the same run of spaces: a long run is rejected in one
# pass, and `:param  : text` (no name) is not a field.
_FIELD = re.compile(r"^:(?P<kind>[A-Za-z]+)\s+(?P<arg>[^:`\s](?:[^:`]*[^:`\s])?)\s*:(?:\s|$)")


def source_lines(text: str) -> list[str]:
    """Split ``text`` at its line endings, and only there.

    ``str.splitlines()`` also splits at form feeds, vertical tabs and the
    Unicode separators (U+2028, U+0085 and others), which editors and GitHub
    don't count as line endings: every line number after one would be off,
    and a ``.po`` string that contains one would be cut in two.
    """
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()  # the text was empty, or ended with a line ending
    return lines


@dataclass(frozen=True)
class DocField:
    """A ``:param name:`` (or ``:type name:``, ``:keyword name:``) field in a directive body."""

    line: int
    kind: str
    name: str


def parse_field(text: str) -> tuple[str, str] | None:
    """``(kind, name)`` for a parameter field line, else None.

    Sphinx takes the last word of the field argument as the name, so
    ``:param list of str names:`` documents ``names``. Escaped stars mark
    ``*args`` / ``**kwargs`` entries, which are not keyword names.
    """
    match = _FIELD.match(text.strip())
    if not match or match["kind"] not in PARAM_FIELDS:
        return None
    name = match["arg"].split()[-1].replace("\\", "")
    if not name.isidentifier():
        return None
    return match["kind"], name


@dataclass(frozen=True)
class DocSignature:
    """One documented signature, e.g. ``urlsplit(urlstring, scheme='')``."""

    path: Path
    line: int
    directive: str
    #: The module, None if none was declared, or "" for an explicit ``:module:``
    #: with no value (the qualname is complete).
    module: str | None
    #: Dotted name relative to ``module``, e.g. ``Path.match``.
    qualname: str
    #: Text between the outer parentheses, or None when no parentheses were written.
    params: str | None
    #: Parameters silenced by a ``.. sigdrift: ignore`` comment; IGNORE_ALL for all.
    ignored: frozenset[str] = frozenset()
    #: Parameter fields in the directive body. Only the directive's first
    #: signature carries them, so each field is checked once.
    fields: tuple[DocField, ...] = ()
    #: The parameter text of every signature of the directive (overloads),
    #: set alongside ``fields``: a field may describe any of them.
    overloads: tuple[str | None, ...] = ()

    @property
    def fullname(self) -> str:
        """The name Sphinx registers: the module, then the qualname as written.

        Sphinx always prefixes the module, even to a dotted name that already
        starts with it: ``logging.Formatter.__init__`` under ``logging`` is
        registered as ``logging.logging.Formatter.__init__``. Docs avoid that
        with an empty ``:module:`` option, which sets ``module`` to "".
        """
        return f"{self.module}.{self.qualname}" if self.module else self.qualname


def _split_signature(text: str) -> tuple[str, str | None] | None:
    """Split ``name(params) -> ret`` into ``(name, params)``."""
    text = text.strip()
    match = re.match(r"^(?P<name>[^\W\d][\w.]*)\s*(?P<rest>.*)$", text)
    if not match:
        return None
    name, rest = match["name"], match["rest"].strip()
    # PEP 695 type parameters, as Sphinx accepts them: ``Reader[T](...)``.
    if rest.startswith("["):
        depth = 0
        for i, ch in enumerate(rest):
            depth += {"[": 1, "]": -1}.get(ch, 0)
            if depth == 0:
                rest = rest[i + 1 :].strip()
                break
        else:
            return None  # unbalanced brackets
    if not rest:
        return name, None
    if not rest.startswith("("):
        return None
    depth = 0
    quote: str | None = None
    escaped = False
    for i, ch in enumerate(rest):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return name, rest[1:i]
    # Unbalanced: keep the text, so the check reports it as unparsable
    # instead of the signature silently disappearing.
    return name, rest[1:]


def _is_argument_line(line: str, indent: int) -> bool:
    """Whether ``line``, right after a directive's first line, continues its
    arguments: not blank, not an option, and indented past the ".." column."""
    if not line.strip() or _OPTION.match(line):
        return False
    expanded = line.expandtabs()
    return len(expanded) - len(expanded.lstrip()) > indent


def _indent(line: str) -> int:
    expanded = line.expandtabs()
    return len(expanded) - len(expanded.lstrip())


def _starts_block(lines: list[str], idx: int, indent: int) -> bool:
    """Whether ``lines[idx]`` starts a new block: it is the first line, comes
    after a blank line, or is indented past where the text of the line above
    starts (after any list marker)."""
    if idx == 0 or not lines[idx - 1].strip():
        return True
    above = lines[idx - 1].expandtabs()
    return len(_LIST_PREFIX.match(above).group()) < indent


def _first_line_literal(lines: list[str], start: int, column: int) -> tuple[int | None, int]:
    """After a directive whose first-line text ends in "::" (``.. note::
    Write::``), where its literal block is: ``(indent, start)`` when it is
    indented past the rest of the content (lines indented past ``indent``
    are example text), or ``(None, end)`` for a quoted literal block, lines
    ``start..end`` that all begin with the same punctuation (a ``..``
    directive written at the content's own indent)."""
    end = start
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > column):
        end += 1
    content = [i for i in range(start, end) if lines[i].strip()]
    # A literal block follows a blank line.
    if not content or content[0] == start:
        return None, start
    first = content[0]
    lowest = min(_indent(lines[i]) for i in content)
    if _indent(lines[first]) > lowest:
        return lowest, start
    char = lines[first].lstrip()[0]
    if char.isalnum() or char.isspace() or not char.isascii():
        return None, start
    quoted = first
    while (
        quoted < len(lines)
        and lines[quoted].strip()
        and _indent(lines[quoted]) == lowest
        and lines[quoted].lstrip().startswith(char)
    ):
        quoted += 1
    return None, quoted


def _directive_arguments(
    lines: list[str], start: int, first: str, indent: int
) -> list[tuple[int, str]]:
    """Collect the signature lines of a directive starting at ``lines[start]``.

    Sphinx treats each following line indented past the directive's ".." (and
    not an option) as another signature, and a trailing backslash as a line
    continuation.
    """
    sigs: list[tuple[int, str]] = []
    current, current_line = first, start + 1
    i = start + 1
    while True:
        if current.rstrip().endswith("\\") and i < len(lines):
            current = current.rstrip()[:-1] + " " + lines[i].strip()
            i += 1
            continue
        if current.strip():
            sigs.append((current_line, current.strip()))
        if i >= len(lines):
            break
        nxt = lines[i]
        if not _is_argument_line(nxt, indent):
            break
        current, current_line = nxt, i + 1
        i += 1
    return sigs


def _directive_options(lines: list[str], start: int) -> dict[str, str]:
    """The ``:key: value`` options of the directive at ``lines[start]``."""
    options: dict[str, str] = {}
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip() or not line[:1].isspace() or _EXPLICIT_MARKUP.match(line):
            break  # a directive right below is a sibling, with options of its own
        option = _OPTION_VALUE.match(line)
        if option:
            options[option["key"]] = option["value"].strip()
    return options


def _directive_fields(lines: list[str], start: int, indent: int) -> tuple[DocField, ...]:
    """Parameter fields at the top level of the body of the directive at ``lines[start]``.

    The body is every following line indented past the directive; its own
    indent is the smallest of those. Deeper lines belong to nested
    directives or literal blocks, so their fields are not this directive's.
    """
    body: list[tuple[int, int, str]] = []
    for i in range(start + 1, len(lines)):
        line = lines[i].expandtabs()
        if not line.strip():
            continue
        line_indent = len(line) - len(line.lstrip())
        if line_indent <= indent:
            break
        body.append((i, line_indent, line))
    if not body:
        return ()
    body_indent = min(ind for _, ind, _ in body)
    fields = []
    for i, line_indent, line in body:
        if line_indent == body_indent:
            parsed = parse_field(line)
            if parsed:
                fields.append(DocField(i + 1, *parsed))
    return tuple(fields)


def parse_rst(
    path: Path, text: str | None = None, *, module: str | None = None, line_offset: int = 0
) -> list[DocSignature]:
    """Return every callable signature documented in one ``.rst`` file.

    ``module`` is the module the page starts in, and ``line_offset`` is added
    to every line number.
    """
    return parse_rst_fragment(path, text, context=Context(module), line_offset=line_offset)


class Context:
    """Where the next name on a page goes: what Sphinx's Python domain keeps
    while it reads one (``py:module``, ``py:class`` and the stacks behind
    them).

    Sphinx sets these before a directive's content and resets them after it,
    and the result is not plain nesting. The prefix of a dotted name
    (``IMAP4`` of ``.. method:: IMAP4.idle``) lasts only until the first
    directive nested under it ends, and a module set inside a directive that
    has a ``:module:`` option is undone when that directive ends. Taking the
    same steps gives the same names.
    """

    def __init__(self, module: str | None = None) -> None:
        #: The module of the next name: None if none is set, "" after an
        #: empty ``:module:`` option (the names under it are complete).
        self.module = module
        #: What the next name is put under: a class, or a dotted name's prefix.
        self.klass: str | None = None
        self._classes: list[str] = []  # the classes now open, the innermost last
        self._modules: list[str | None] = []  # what `:module:` options replaced

    def enter(self, name: tuple[str, str | None] | None, nesting: bool, module: str | None) -> None:
        """Before a directive's content (``PyObject.before_content``).

        ``name`` is the last of the directive's names with the prefix it was
        written with, as :func:`_sphinx_name` gives them, or None if it has
        none. ``nesting`` says it is a class. ``module`` is its ``:module:``
        option, None if it has none.
        """
        if name is not None:
            fullname, prefix = name
            if nesting:
                self.klass = fullname
                self._classes.append(fullname)
            elif prefix:
                self.klass = prefix
        if module is not None:
            self._modules.append(self.module)
            self.module = module

    def leave(self, nesting: bool, module: bool) -> None:
        """After a directive's content (``PyObject.after_content``): for a
        directive that is a class (``nesting``) and one that has a
        ``:module:`` option (``module``).

        As in Sphinx, a class is taken off even if the directive put none
        there (its name could not be read), and whatever was nested, the
        class goes back to the innermost one still open.
        """
        if nesting and self._classes:
            self._classes.pop()
        self.klass = self._classes[-1] if self._classes else None
        if module:
            self.module = self._modules.pop() if self._modules else None


def _module_argument(directive: str, arg: str) -> str | None:
    """The module a ``module``, ``currentmodule`` or ``automodule`` directive
    sets. ``.. currentmodule:: None`` means none; for ``.. module::``, Sphinx
    takes "None" as a name like any other."""
    arg = arg.strip()
    if not arg or (arg == "None" and directive == "currentmodule"):
        return None
    return arg


def _sphinx_name(qualname: str, classname: str | None) -> tuple[str, str | None]:
    """The full name Sphinx gives ``qualname`` inside class ``classname``, and
    the class context it sets for the directive's own content: None for a
    name written without a dot, "" for one whose prefix is the class itself.

    As in Sphinx's ``PyObject.handle_signature``: a prefix that already starts
    with the class is complete (``C.meth`` inside ``C``); any other dotted
    name is put under the class (``D.meth`` inside ``C`` is ``C.D.meth``).
    """
    prefix = qualname.rpartition(".")[0] if "." in qualname else None
    if not classname:
        return qualname, prefix
    if prefix and (prefix == classname or prefix.startswith(classname + ".")):
        return qualname, prefix[len(classname) :].lstrip(".")
    return f"{classname}.{qualname}", prefix


def parse_rst_fragment(
    path: Path, text: str | None = None, *, context: Context | None = None, line_offset: int = 0
) -> list[DocSignature]:
    """:func:`parse_rst`, for a fragment of a page: a MyST ``{eval-rst}``
    block.

    ``context`` is the page's, where the fragment starts; it is changed as
    the fragment is read, so the page goes on from where the fragment ends
    (a ``.. currentmodule::`` in an ``{eval-rst}`` block applies to the rest
    of the page).
    """
    if text is None:
        text = path.read_text(encoding="utf-8-sig")
    text = text.removeprefix("\ufeff")  # a byte-order mark, as Sphinx drops it
    lines = source_lines(text)
    ctx = context if context is not None else Context()
    # The Python directives whose content is being read, the innermost last:
    # (indent, is a class, has a `:module:` option).
    opened: list[tuple[int, bool, bool]] = []
    found: list[DocSignature] = []
    # Set by a `.. sigdrift: ignore` comment; applies to the next directive only.
    pending_ignore: frozenset[str] = frozenset()
    # Indent of the line that opened a literal block (``Example::`` or a
    # code-block); more-indented lines after it are example text.
    literal_indent: int | None = None
    # Lines before this index continue the arguments of the directive above
    # them, so a directive written there (`.. rst:directive:: .. py:function::`
    # on two lines) is only text.
    arguments_end = 0
    # Indent of the doctest block being read (">>> ..." up to a blank line):
    # its lines are a session's text, even one that looks like a directive.
    doctest_indent: int | None = None

    for idx, line in enumerate(lines):
        if idx < arguments_end:
            continue
        expanded = line.expandtabs()
        line_indent = len(expanded) - len(expanded.lstrip())
        if literal_indent is not None:
            if not line.strip() or line_indent > literal_indent:
                continue
            literal_indent = None
        if doctest_indent is not None:
            if line.strip() and line_indent >= doctest_indent:
                continue
            doctest_indent = None
        if line.strip():
            # Text at or left of a directive's ".." ends its content. Where
            # the line starts decides: `* .. function::` at column 0 is
            # outside a class at column 0, though its ".." is further right.
            while opened and opened[-1][0] >= line_indent:
                ctx.leave(*opened.pop()[1:])
        if ">>>" in line and _DOCTEST.match(line) and _starts_block(lines, idx, line_indent):
            doctest_indent = line_indent
            pending_ignore = frozenset()
            continue
        if ".." not in line:
            # Fast path for plain text (most lines): no directive, comment or
            # ignore marker can start here, so skip the regular expressions.
            if line.strip():
                pending_ignore = frozenset()
                if line.rstrip().endswith("::"):
                    literal_indent = len(_LIST_PREFIX.match(expanded).group())
            continue
        ignore = _IGNORE.match(line)
        if ignore:
            pending_ignore = ignored_names(ignore["params"])
            continue
        any_directive = _ANY_DIRECTIVE.match(line)
        markup = None if any_directive else _EXPLICIT_MARKUP.match(line)
        if markup:
            # A comment (or target, footnote, substitution): Sphinx renders
            # none of its indented body, even directives written there. An
            # empty ".." followed by a blank line is an empty comment, and
            # the indented text after it is not part of it.
            pending_ignore = frozenset()
            if _FOOTNOTE.match(line):
                # Its body is content like any other; text ending in "::"
                # still opens a literal block.
                if line.rstrip().endswith("::"):
                    literal_indent = len(markup["indent"].expandtabs())
                continue
            empty = not line[markup.end() :].strip()
            if not (empty and (idx + 1 >= len(lines) or not lines[idx + 1].strip())):
                literal_indent = len(markup["indent"].expandtabs())
            continue
        if any_directive:
            column = len(any_directive["indent"].expandtabs())
            # A directive with nothing after its "::" (`.. note::`) may start
            # its content on the next line; a directive or a doctest block
            # written there is content, not an argument.
            has_argument = bool(line[any_directive.end() :].strip())
            arguments_end = idx + 1
            while (
                arguments_end < len(lines)
                and _is_argument_line(lines[arguments_end], column)
                and (
                    has_argument
                    or not (_EXPLICIT_MARKUP.match(lines[arguments_end]) or _DOCTEST.match(lines[arguments_end]))
                )
            ):
                arguments_end += 1
            # `.. note:: To document a function, write::` opens a literal
            # block, like a paragraph ending in "::": the example after it
            # is not a directive. (`.. code-block::` alone is handled below.)
            if (has_argument or arguments_end > idx + 1) and lines[arguments_end - 1].rstrip().endswith("::"):
                known = _DIRECTIVE.match(line)
                if not known or known["name"] not in CALLABLE_DIRECTIVES:
                    literal_indent, arguments_end = _first_line_literal(lines, arguments_end, column)
                    pending_ignore = frozenset()
                    continue
        match = _DIRECTIVE.match(line)
        if not match:
            if line.strip():
                pending_ignore = frozenset()
                # A paragraph ending in "::" introduces a literal block, indented
                # past where its text starts (after any list marker).
                if line.rstrip().endswith("::") and not line.lstrip().startswith(".."):
                    literal_indent = len(_LIST_PREFIX.match(expanded).group())
            continue
        ignored, pending_ignore = pending_ignore, frozenset()
        # The column of "..": the directive's own body is indented past it.
        indent = len(match["indent"].expandtabs())
        name, arg = match["name"], match["arg"]

        if name in ("module", "currentmodule", "automodule"):
            ctx.module = _module_argument(name, arg)
            # Sphinx changes only the module: an enclosing class stays open.
            continue
        if name in LITERAL_DIRECTIVES:
            literal_indent = indent
            continue
        if name in AUTO_CLASS_DIRECTIVES:
            split = _split_signature(arg)
            if split is not None:
                # A dotted target (scrapy.Request) is fully qualified: its own
                # module, then the class.
                owner, _, cls = split[0].rpartition(".")
                ctx.enter((cls, None), True, owner or None)
                opened.append((indent, True, bool(owner)))
            continue
        if name not in CALLABLE_DIRECTIVES and name not in OTHER_OBJECT_DIRECTIVES:
            continue

        options = _directive_options(lines, idx)
        # Only something to call is checked. An attribute, and a decorator
        # (`.. decorator::`, or the `:decorator:` option of sphinxcontrib-trio:
        # shown as "@name", a usage), are read only for what their name and
        # options do to the directives nested in them.
        checked = name in CALLABLE_DIRECTIVES and "decorator" not in options
        if name == "method" and "staticmethod" in options:
            name = "staticmethod"
        # `:module:` names this object's module; empty means its name is complete.
        sig_module = options.get("module", ctx.module)
        first = len(found)
        # The names of the directive's signatures, each once, as Sphinx keeps them.
        names: list[tuple[str, str | None]] = []
        for lineno, sig in _directive_arguments(lines, idx, arg, indent):
            split = _split_signature(sig)
            if split is None:
                continue
            named = _sphinx_name(split[0], ctx.klass)
            if named not in names:
                names.append(named)
            if checked:
                found.append(
                    DocSignature(path, lineno + line_offset, name, sig_module, named[0], split[1], ignored)
                )
        if checked:
            fields = _directive_fields(lines, idx, indent)
            if fields and len(found) > first:
                fields = tuple(replace(f, line=f.line + line_offset) for f in fields)
                overloads = tuple(s.params for s in found[first:])
                found[first] = replace(found[first], fields=fields, overloads=overloads)

        # The content goes under the last of those names: under the name
        # itself for a class, under its prefix (`IMAP4` of `IMAP4.idle`) for
        # anything else. A `:module:` option applies to the content too.
        nesting = name in CLASS_DIRECTIVES
        ctx.enter(names[-1] if names else None, nesting, options.get("module"))
        opened.append((indent, nesting, "module" in options))
    # The end of the text ends every directive in it: a page goes on after
    # an `{eval-rst}` block.
    while opened:
        ctx.leave(*opened.pop()[1:])
    return found


def iter_rst_files(paths: list[Path]) -> list[Path]:
    """Expand directories into their ``.rst`` files, sorted for stable output."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(path.rglob("*.rst")))
        else:
            files.append(path)
    return files
