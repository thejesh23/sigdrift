"""Pull callable signatures out of MyST Markdown.

MyST writes directives as fenced blocks::

    ```{function} loads(data, *, fmt=None)
    Body.
    ```

    :::{py:method} Widget.resize(width, height)
    :::

The text after the directive name is the one signature (MyST reads a second
line as body text). Classes nest by wrapping fences in longer fences.
``{eval-rst}`` blocks are parsed as RST, starting from the current module.
Plain code fences are skipped, so examples inside them are never read.

Where the fences are is :mod:`sigdrift.mdblocks`' part: it reads the page
block by block as MyST's parser does. A directive's content is then a page
of its own, read the same way, as MyST reads it.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from textwrap import dedent

from . import rst
from .mdblocks import Fence, Field, Footnote, Heading, blocks
from .rst import (
    CALLABLE_DIRECTIVES,
    CLASS_DIRECTIVES,
    OTHER_OBJECT_DIRECTIVES,
    Context,
    DocField,
    DocSignature,
    _module_argument,
    _sphinx_name,
    _split_signature,
    csv_cells,
    csv_format,
    directive_kind,
    ignored_names,
    parse_field,
    parse_rst_fragment,
    source_lines,
)

# `% sigdrift: ignore [params]` (a MyST comment) or the HTML comment form;
# ignored_names() drops a closing "-->" along with any reason after "--".
# The RST form counts too, as it does in the Sphinx extension, which reads
# the line above a directive without asking what kind of file it is in.
_IGNORE = re.compile(r"^\s*(?:\.\.|%|<!--)\s*sigdrift:\s*ignore\b(?P<params>.*)$")
#: Directives whose body is literal text, not Markdown.
LITERAL_DIRECTIVES = rst.LITERAL_DIRECTIVES | {"code-cell", "literalinclude"}
#: Directives that take no argument: MyST reads text after their name as the
#: first line of their content.
NO_ARGUMENT_DIRECTIVES = frozenset(
    {
        "attention", "caution", "danger", "error", "hint", "important", "note", "tip", "warning", "seealso",
        "epigraph", "highlights", "pull-quote", "compound", "hlist",
    }
)
#: Directives whose content is a block quote: an attribution (``-- Author``)
#: in it is text, and ends the quote.
QUOTE_DIRECTIVES = frozenset({"epigraph", "highlights", "pull-quote"})
#: Directives nested deeper than this are not read. Sphinx reads some 120
#: levels of them, and stops with a RecursionError before 150.
MAX_DEPTH = 150
# What a text must hold for anything in it to be read here: a fence, a field
# at the start of a line, or a footnote or a target, whose names count for
# the footnotes after them. Most directives hold none, and their content is
# not parsed at all.
_WORTH_READING = ("```", "~~~", ":::", "\n:", "\n :", "\n  :", "\n   :", "[^", ")=")
# What Python's splitlines() takes for the end of a line, and markdown-it
# does not. MyST splits a directive's content with it.
_OTHER_LINE_ENDS = re.compile("[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


# One option, as MyST's restricted YAML reads it: a key, which ends at the
# first colon that a space or the end of the line follows, and a value.
# `module:pkg` is not one.
_OPTION = re.compile(r"^(?P<key>[^\s#\"'][^\t]*?) *:(?: +(?P<value>.*))?$")
# A value that is a block of text on the lines below: `|` or `>`, how to
# trim and indent it, and nothing after that but a comment.
_BLOCK_VALUE = re.compile(r"^[|>](?:[+-][1-9]?|[1-9][+-]?)?(?: +#.*| *)$")
# What a backslash stands for in a double-quoted value.
_ESCAPES = {"\\": "\\", '"': '"', "/": "/", " ": " ", "t": "\t", "n": "\n", "r": "\r", "0": "\0"}
_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def _option_value(text: str) -> str | None:
    """The value of an option written as ``text``, or None if MyST cannot
    read it: plain text up to a ``#`` comment, or a quoted string with
    nothing but a comment after it. (A quoted string that goes on over
    several lines is not read either, though MyST does read it.)"""
    text = text.strip(" ")
    if text[:1] not in ("'", '"'):
        if text[:1] in ("|", ">"):
            # A block of text on the lines below; nothing but a comment may follow the sign.
            return "" if _BLOCK_VALUE.match(text) else None
        if text.startswith("#"):
            return ""
        comment = text.find(" #")
        if comment >= 0:
            text = text[:comment].rstrip(" ")
        return None if "\t" in text else text  # YAML takes no tab outside quotes and comments
    quote, chars, i = text[0], [], 1
    while i < len(text):
        char = text[i]
        if char == quote:
            if quote == "'" and text[i + 1 : i + 2] == "'":
                chars.append("'")  # '' in a single-quoted value is one quote
                i += 2
                continue
            rest = text[i + 1 :].strip(" ")
            return "".join(chars) if not rest or rest.startswith("#") else None
        if quote == '"' and char == "\\":
            code = text[i + 1 : i + 2]
            digits = _HEX_ESCAPES.get(code)
            if digits is not None:
                number = text[i + 2 : i + 2 + digits]
                if len(number) != digits or not all(c in "0123456789abcdefABCDEF" for c in number):
                    return None
                try:
                    chars.append(chr(int(number, 16)))
                except (OverflowError, ValueError):
                    return None
                i += 2 + digits
                continue
            if code not in _ESCAPES:
                return None
            chars.append(_ESCAPES[code])
            i += 2
            continue
        chars.append(char)
        i += 1
    return None  # the quote is never closed


def _options(block: list[str]) -> dict[str, str]:
    """The options written in ``block``, as MyST's restricted YAML reads
    them: none of them if one cannot be read."""
    options: dict[str, str] = {}
    key = None
    for line in block:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace():
            if key is None:
                return {}
            options[key] = f"{options[key]} {line.strip()}".strip()  # a value that goes on
            continue
        option = _OPTION.match(line.rstrip(" "))
        value = _option_value(option["value"] or "") if option and " #" not in option["key"] else None
        if value is None:
            return {}
        key = option["key"]
        options[key] = value
    return options


def _content_options(content: list[str]) -> tuple[dict[str, str], list[str], int]:
    """What MyST makes of a directive's content: the options at its top,
    the lines of its body, and how many lines come before the body.

    The options are a ``---`` block, or the lines that start with a colon
    (``:key: value``; a colon fence is not one).
    """
    if content and content[0].startswith("---"):
        rest = content[1:]
        for index, line in enumerate(rest):
            if line.startswith("---"):
                # Text after the closing dashes is the first line of the body.
                remainder = line.lstrip("-").removeprefix(" ")
                body = [remainder, *rest[index + 1 :]] if remainder else rest[index + 1 :]
                skipped = index + 1 if remainder else index + 2
                break
        else:
            index, body, skipped = len(rest), [], len(content)
        return _options(dedent("\n".join(rest[:index])).split("\n")), body, skipped
    end = 0
    block = []
    while end < len(content):
        stripped = content[end].lstrip()
        if not stripped.startswith(":") or stripped.startswith(":::"):
            break
        block.append(stripped[1:])
        end += 1
    return _options(block), content[end:], end


# What MyST looks for in the lines of a block quote directive: the line that
# starts an attribution (two or three dashes, or an em dash, and text), the
# opening or closing line of a fence, and the first line of a list item.
_ATTRIBUTION = re.compile("^((?:---?(?!-)|\u2014) *)(.+)")
_FENCE_LINE = re.compile("^ {0,3}(`{3,}|~{3,}|:{3,})")
_LIST_ITEM_LINE = re.compile(r"^( *)([-*+]|[0-9]{1,9}[.)])( +)\S")


def _attribution_end(lines: list[str], start: int) -> int | None:
    """The index of the line after the attribution that line ``start``
    starts: it goes on to the next blank line. None if the lines it goes on
    with are not all indented alike: MyST then takes none of it for one."""
    indent = None
    for index in range(start + 1, len(lines)):
        line = lines[index].rstrip()
        if not line:
            return index
        if indent is None:
            indent = len(line) - len(line.lstrip())
        elif len(line) - len(line.lstrip()) != indent:
            return None
    return len(lines)


def _item_text_column(line: str | None, indent: int) -> int:
    """Where the text of the list item starts that a fence indented by
    ``indent`` is in, if ``line``, the nearest line above it that starts
    further left, is the first line of that item. If not, 0."""
    match = _LIST_ITEM_LINE.match(line) if line is not None else None
    if not match:
        return 0
    spaces = len(match[3])
    column = len(match[1]) + len(match[2]) + (1 if spaces > 4 else spaces)
    return column if column <= indent else 0


def _quote_parts(lines: list[str]) -> list[tuple[int, int]]:
    """The parts of the content of a block quote directive that MyST reads
    as Markdown, each as the indexes of its first line and of the line after
    its last.

    As docutils does for a block quote in RST, MyST (since 5.2.1) looks for
    an attribution before it parses anything: the first line after a blank
    line, with text somewhere above it, that starts with dashes, when it is
    in no fence. That line and the lines right under it are the
    attribution, which is text, whatever it holds. What is above it is one
    part, and what follows is read the same way: the next quote. This is
    ``block_quote`` and ``split_attribution`` of ``myst_parser.mocking``,
    which decide with the same patterns where the fences are.
    """
    parts = []
    start, count = 0, len(lines)
    while start < count:
        end = after = count  # with no attribution, all that is left is one part
        blank = None  # the last blank line so far
        text_seen = False
        fence = None  # the marker of the fence that is open
        fence_container = 0  # the indent a line needs to be in the list item the fence is in
        # nearest[k]: the last line so far with text that starts left of column k.
        nearest: list[str | None] = [None, None, None, None]
        for index in range(start, count):
            line = lines[index]
            has_text = bool(line.strip())
            indent = len(line) - len(line.lstrip(" "))
            fence_line = _FENCE_LINE.match(line)
            if fence is not None and has_text and indent < fence_container:
                fence = None  # the list item ends, and the fence in it
            if fence is not None:
                if not has_text:
                    blank = index
                else:
                    if (
                        fence_line
                        and fence_line[1][0] == fence[0]
                        and len(fence_line[1]) >= len(fence)
                        and not line.strip().strip(fence[0])
                    ):
                        fence = None
                    text_seen = True
            elif not has_text:
                blank = index
            elif fence_line:
                fence = fence_line[1]
                fence_container = _item_text_column(nearest[indent], indent)
                text_seen = True
            else:
                if text_seen and blank == index - 1 and _ATTRIBUTION.match(line):
                    attribution_end = _attribution_end(lines, index)
                    if attribution_end is not None:
                        end, after = index, attribution_end
                        break
                text_seen = True
            if has_text:
                for column in range(indent + 1, 4):
                    nearest[column] = line
        parts.append((start, end))
        start = after
        while start < count and not lines[start].strip():
            start += 1  # the blank lines before the next quote
    return parts


def _ignored_above(lines: list[str], line: int) -> frozenset[str]:
    """The names a ``sigdrift: ignore`` comment silences for the directive
    on ``line`` (counted from 1): the comment is the nearest line above it
    that is not blank, as in the Sphinx extension."""
    for index in range(min(line - 2, len(lines) - 1), -1, -1):
        text = lines[index]
        if text.strip():
            match = _IGNORE.match(text)
            return ignored_names(match["params"]) if match else frozenset()
    return frozenset()


@dataclass
class _Page:
    """What is known while a file is read."""

    path: Path
    lines: list[str]  # the lines of the file
    ctx: Context = field(default_factory=Context)
    found: list[DocSignature] = field(default_factory=list)
    #: The footnote labels and the targets so far: MyST shows the first
    #: footnote of a name, and nothing of one whose name is taken.
    names: set[str] = field(default_factory=set)


def parse_myst(path: Path, text: str | None = None) -> list[DocSignature]:
    """Return every callable signature documented in one MyST ``.md`` file."""
    if text is None:
        text = path.read_text(encoding="utf-8-sig")
    text = text.removeprefix("\ufeff")  # a byte-order mark, as Sphinx drops it
    page = _Page(path, source_lines(text))
    _read(page, text, 0, 0)
    return page.found


def _cut_as_python_does(content: list[str]) -> tuple[list[str], list[int]]:
    """The lines of a directive's content as MyST has them: it cuts the
    content with ``splitlines()``, at a form feed too, and at the other
    characters markdown-it takes for text. With them, for each line, how
    many lines further down it is than in the file."""
    lines, ahead = [], []
    original = 0  # the line of the content a piece is from
    for piece in "\n".join(content).splitlines(keepends=True):
        ahead.append(len(lines) - original)
        lines.append(piece.splitlines()[0] if piece.splitlines() else "")
        original += piece.endswith("\n")
    return lines, ahead


def _read(page: _Page, text: str, line_offset: int, depth: int, ahead: list[int] | None = None) -> list[DocField]:
    """Add the signatures in ``text`` to ``page.found``: the page, or a part
    of it that MyST reads as a page of its own (the content of a directive,
    a cell of a ``csv-table``), whose first line is line ``line_offset + 1``
    of the file. Returns the parameter fields at the top of the text: they
    are the directive's whose content it is.

    ``ahead``: for a text that has more lines than the file has for it (see
    _cut_as_python_does), how many more there are before each of its lines.
    Every line number given out is the file's."""
    # The fields so far, and the same list to add to until a heading: MyST
    # starts a section of the document at a heading in an object directive,
    # and the fields after it are in that section, not in the directive.
    top_fields: list[DocField] = []
    fields = top_fields
    if not text.startswith((":", " :", "  :", "   :")) and not any(part in text for part in _WORTH_READING):
        return top_fields
    hidden: set[int] = set()  # the footnotes MyST does not show
    other_line_ends = bool(_OTHER_LINE_ENDS.search(text))
    for block in blocks(text):
        if isinstance(block, Fence):
            if block.footnote not in hidden:
                _read_fence(page, block, line_offset, depth, fields, other_line_ends, ahead)
        elif isinstance(block, Field):
            parsed = parse_field(f":{block.name}:")
            if parsed:
                fields.append(DocField(line_offset + block.line + 1 - (ahead[block.line] if ahead else 0), *parsed))
        elif isinstance(block, Footnote):
            if block.parent in hidden or block.label in page.names:
                hidden.add(block.number)
            else:
                page.names.add(block.label)
        elif isinstance(block, Heading):
            fields = []  # what follows is no longer the directive's
        elif block.footnote not in hidden:
            page.names.add(" ".join(block.name.lower().split()))  # a target, under docutils' name for it
    return top_fields


def _read_fence(
    page: _Page,
    block: Fence,
    line_offset: int,
    depth: int,
    fields: list[DocField],
    other_line_ends: bool,
    ahead: list[int] | None = None,
) -> None:
    """Read one fenced block of the text ``_read`` is reading. ``fields`` are
    that text's own: an ``{eval-rst}`` block at its top can add to them.
    ``ahead``: as in ``_read``, for the lines of that text."""
    # The opening fence, counted from 1 as the lines of the text are: what
    # the lines of the content are counted from. `written` is its line in
    # the file.
    line = line_offset + block.line + 1
    written = line - (ahead[block.line] if ahead else 0)
    parts = block.info.strip().split(maxsplit=1)
    name = parts[0] if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    content = block.content
    # How far ahead each line of the content is, if any is.
    inner = ahead[block.line + 1 : block.line + 1 + len(content)] if ahead else None
    if not (name.startswith("{") and name.endswith("}")):
        # A plain ``` or ~~~ fence is code. A colon fence with no directive
        # (`:::` or `:::name`) is a container: MyST renders its content.
        if block.char == ":" and depth < MAX_DEPTH:
            _read(page, "\n".join(content) + "\n", line, depth + 1, inner)
        return
    if name == "{eval-rst}":
        # MyST only knows {eval-rst} on ``` and ~~~ fences; on a colon
        # fence it is an unknown directive, and nothing in it is rendered.
        if block.char != ":":
            # The block starts where the page is (in a class, under a
            # `:module:` option), and what it sets (`.. currentmodule::`)
            # applies after it.
            from_rst = parse_rst_fragment(page.path, "\n".join(content), context=page.ctx, line_offset=line)
            if inner:
                from_rst = [_in_the_file(sig, line, inner) for sig in from_rst]
            page.found.extend(from_rst)
            # A field list at the top of the block lands in the body of
            # the directive around it (a common way to write `:param:`
            # fields in MyST without its fieldlist extension).
            if block.level == 0:
                for offset, text in enumerate(content):
                    if text[:1] == ":":
                        parsed = parse_field(text)
                        if parsed:
                            fields.append(DocField(line + 1 + offset - (inner[offset] if inner else 0), *parsed))
        return
    # docutils looks a directive up by its name in lower case.
    name = directive_kind(name[1:-1].lower().removeprefix("py:"))
    if name in LITERAL_DIRECTIVES or depth >= MAX_DEPTH:
        return
    if other_line_ends and _OTHER_LINE_ENDS.search("\n".join(content)):
        # MyST cuts a directive's content into lines as Python does: there
        # are then more lines than the file has, here and in all that is
        # nested in the content.
        content, cut = _cut_as_python_does(content)
        inner = [more + (inner[index - more] if inner else 0) for index, more in enumerate(cut)]
    options, body, skipped = _content_options(content)
    if name in NO_ARGUMENT_DIRECTIVES and arg:
        body = [arg, *body]
        skipped -= 1
    if body and not body[0].strip():
        body = body[1:]
        skipped += 1
    # The body's first line is line `inside + 1`, counted as the content's
    # lines are. `body_ahead`: how far ahead of the file each of its lines
    # is (the first can be the text after the directive's name).
    inside = line + skipped
    body_ahead = None
    if inner is not None:
        body_ahead = [inner[skipped + index] if skipped + index >= 0 else line - written for index in range(len(body))]
    if name == "csv-table":
        _read_csv(page, options, body, written, inside, depth, body_ahead)
        return

    ctx, found = page.ctx, page.found
    if name in ("module", "currentmodule", "automodule"):
        ctx.module = _module_argument(name, arg)
    if name not in CALLABLE_DIRECTIVES and name not in OTHER_OBJECT_DIRECTIVES:
        # Any other directive is taken to show its content, as most do.
        # (Sphinx shows nothing of one it does not know, or of the content
        # of one that takes none; what it rejects is still read here.)
        if name in QUOTE_DIRECTIVES:
            # MyST reads each part of a block quote on its own, and nothing
            # of an attribution between two of them.
            for start, end in _quote_parts(body):
                part_ahead = body_ahead[start:end] if body_ahead else None
                _read(page, "\n".join(body[start:end]) + "\n", inside + start, depth + 1, part_ahead)
            return
        _read(page, "\n".join(body) + "\n", inside, depth + 1, body_ahead)
        return

    # Only something to call is checked. An attribute, and a decorator
    # (`{decorator}`, or the `:decorator:` option of sphinxcontrib-trio:
    # shown as "@name", a usage), are read only for what their name
    # and options do to the directives nested in them.
    checked = name in CALLABLE_DIRECTIVES and "decorator" not in options
    if name == "method" and "staticmethod" in options:
        name = "staticmethod"
    named = None
    sig_index = None
    split = _split_signature(arg)
    if split is not None:
        # Sphinx's naming, as in the RST reader: `Inner.go` inside
        # `Widget` is `Widget.Inner.go`.
        named = _sphinx_name(split[0], ctx.klass)
        if checked:
            sig_index = len(found)
            # `:module:` names this object's module; empty means its name is complete.
            sig_module = options.get("module", ctx.module)
            ignored = _ignored_above(page.lines, written)
            found.append(DocSignature(page.path, written, name, sig_module, named[0], split[1], ignored))
    # The content goes under the name, as in the RST reader: under
    # a class, or under the prefix of a dotted name (`{method} C.cm`,
    # `{attribute} C.size`), and under a `:module:` option.
    nesting = name in CLASS_DIRECTIVES
    ctx.enter(named, nesting, options.get("module"))
    own_fields = _read(page, "\n".join(body) + "\n", inside, depth + 1, body_ahead)
    if sig_index is not None and own_fields:
        sig = found[sig_index]
        found[sig_index] = replace(sig, fields=tuple(own_fields), overloads=(sig.params,))
    ctx.leave(nesting, "module" in options)


def _in_the_file(sig: DocSignature, line: int, ahead: list[int]) -> DocSignature:
    """A signature read from an ``{eval-rst}`` block whose fence is counted
    as ``line``, with its lines and its fields' as the file has them:
    ``ahead`` says how far ahead each line of the block is counted."""

    def written(counted: int) -> int:
        index = counted - line - 1
        return counted - (ahead[index] if 0 <= index < len(ahead) else 0)

    fields = tuple(replace(item, line=written(item.line)) for item in sig.fields)
    return replace(sig, line=written(sig.line), fields=fields)


def _read_csv(
    page: _Page,
    options: dict[str, str],
    body: list[str],
    line: int,
    inside: int,
    depth: int,
    ahead: list[int] | None = None,
) -> None:
    """Read the cells of a ``{csv-table}`` whose fence is on ``line``. MyST
    reads each cell as a small page of its own: the cells of the ``header``
    option first, then those of the rows. ``ahead``: how far ahead of the
    file each row is counted, if any is."""
    fmt = csv_format(options)
    rows = [(inside + n - (ahead[n] if ahead else 0), text) for n, text in enumerate(body)]
    if fmt is None or "file" in options or "url" in options or not any(text.strip() for text in body):
        return  # no table: an option is wrong, or the rows are elsewhere
    header = [(line - 1, text) for text in options.get("header", "").split("\n")]
    try:
        cells = csv_cells(header, fmt) + csv_cells(rows, fmt)
    except csv.Error:
        return
    for cell_line, cell in cells:
        _read(page, cell + "\n", cell_line, depth + 1)
