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
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import rst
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
    ignored_names,
    parse_field,
    parse_rst_fragment,
    source_lines,
)

# A fence may start a list item (`- ```{function} f(x)`, `1. ```python`): its
# indent is then the column of the fence itself.
_FENCE = re.compile(
    r"^(?P<indent>\s*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*)(?P<fence>`{3,}|~{3,}|:{3,})(?P<info>.*)$"
)
# A closing fence stands alone on its line.
_CLOSING_FENCE = re.compile(r"^\s*(?P<fence>`{3,}|~{3,}|:{3,})\s*$")
# A list item: a fence inside one may be indented 4 or more spaces.
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
_DIRECTIVE = re.compile(r"^\{(?:py:)?(?P<name>[a-z][\w-]*)\}\s*(?P<arg>.*)$")
# `% sigdrift: ignore [params]` (a MyST comment) or the HTML comment form;
# ignored_names() drops a closing "-->" along with any reason after "--".
_IGNORE = re.compile(r"^\s*(?:%|<!--)\s*sigdrift:\s*ignore\b(?P<params>.*)$")
#: Directives whose body is literal text, not Markdown.
LITERAL_DIRECTIVES = rst.LITERAL_DIRECTIVES | {"code-cell", "literalinclude"}


@dataclass
class _Fence:
    char: str
    length: int
    kind: str  # "markdown" (directive body), "literal" (code), "eval-rst", "csv" (a csv-table)
    start: int = 0  # index of the opening line
    indent: int = 0  # column of the opening fence
    #: The lines of an eval-rst block or a csv-table.
    content: list[str] = field(default_factory=list)
    #: The first line after the directive's options: a `:param x:` line
    #: before it is an option to MyST (an unknown one), not a field.
    body: int = 0
    #: For a Python directive, what Context.leave() needs when its content
    #: ends: whether it is a class, and whether it has a ``:module:`` option.
    leave: tuple[bool, bool] | None = None
    #: Index in ``found`` of the signature this directive documents.
    sig_index: int | None = None
    #: Parameter fields (``:param x:``) in this directive's own body.
    fields: list[DocField] = field(default_factory=list)


def _closes(line: str, fence: _Fence) -> bool:
    match = _CLOSING_FENCE.match(line)
    return bool(match and match["fence"][0] == fence.char and len(match["fence"]) >= fence.length)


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


def _content_options(lines: list[str], start: int, indent: int = 0) -> tuple[dict[str, str], int]:
    """The options at the top of a directive's content, which starts at
    ``lines[start]``, and the index of the first line after them. ``indent``
    is the column of the directive's fence: its content starts there too.

    They are a ``---`` block, or the lines that start with a colon
    (``:key: value``; a colon fence is not one). MyST reads both as a
    restricted YAML, and takes none of the options if one cannot be read.
    """
    block: list[str] = []
    end = start
    if start < len(lines) and _without_indent(lines[start], indent).startswith("---"):
        end = len(lines)
        for i in range(start + 1, len(lines)):
            line = _without_indent(lines[i], indent)
            if line.startswith("---"):
                end = i + 1
                break
            block.append(line)
    else:
        while end < len(lines):
            stripped = lines[end].lstrip()
            if not stripped.startswith(":") or stripped.startswith(":::"):
                break
            block.append(stripped[1:])
            end += 1
    options: dict[str, str] = {}
    key = None
    for line in block:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace():
            if key is None:
                return {}, end
            options[key] = f"{options[key]} {line.strip()}".strip()  # a value that goes on
            continue
        option = _OPTION.match(line.rstrip(" "))
        value = _option_value(option["value"] or "") if option and " #" not in option["key"] else None
        if value is None:
            return {}, end
        key = option["key"]
        options[key] = value
    return options, end


def _fence_options(lines: list[str], start: int, indent: int) -> tuple[dict[str, str], int]:
    """The options right after a directive's opening fence at
    ``lines[start]``, in column ``indent``, and the index of the first line
    of its body."""
    return _content_options(lines, start + 1, indent)


def _without_indent(text: str, indent: int) -> str:
    """``text`` without the first ``indent`` columns, if they are spaces: a
    line of a fenced block, as CommonMark takes the fence's indent off it."""
    n = 0
    while n < indent and n < len(text) and text[n] == " ":
        n += 1
    return text[n:]


def _indented_code(lines: list[str], idx: int, indent: int) -> bool:
    """Whether a fence at ``lines[idx]``, ``indent`` columns in, is really in an
    indented code block: 4 or more columns past its container, where the
    container is a list item above it (CommonMark)."""
    if indent < 4:
        return False
    for i in range(idx - 1, -1, -1):
        line = lines[i]
        if not line.strip():
            continue
        expanded = line.expandtabs()
        line_indent = len(expanded) - len(expanded.lstrip())
        if line_indent < indent:
            if _LIST_ITEM.match(expanded):
                marker = _LIST_ITEM.match(expanded)
                return indent - len(marker.group()) >= 4
            return line_indent + 4 <= indent and not _LIST_ITEM.match(expanded)
    return True


def parse_myst(path: Path, text: str | None = None) -> list[DocSignature]:
    """Return every callable signature documented in one MyST ``.md`` file."""
    if text is None:
        text = path.read_text(encoding="utf-8-sig")
    text = text.removeprefix("\ufeff")  # a byte-order mark, as Sphinx drops it
    found: list[DocSignature] = []
    _parse_lines(path, source_lines(text), Context(), 0, found)
    return found


def _parse_lines(
    path: Path, lines: list[str], ctx: Context, line_offset: int, found: list[DocSignature]
) -> None:
    """Add the signatures in ``lines`` to ``found``: a page, or a part of
    one that MyST reads as a page of its own (a cell of a ``csv-table``).
    ``ctx`` is the page's and is changed as the lines are read;
    ``line_offset`` is added to every line number."""
    stack: list[_Fence] = []
    pending_ignore: frozenset[str] = frozenset()

    def flush_eval_rst(fence: _Fence) -> None:
        # The block starts where the page is (in a class, under a `:module:`
        # option), and what it sets (`.. currentmodule::`) applies after it.
        found.extend(
            parse_rst_fragment(
                path, "\n".join(fence.content), context=ctx, line_offset=line_offset + fence.start + 1
            )
        )
        # A field list at the top of the block lands in the body of the
        # directive around it (a common way to write `:param:` fields in
        # MyST without its fieldlist extension): they are that directive's.
        directive = stack[-1] if stack else None
        if directive is not None and directive.sig_index is not None:
            for offset, text in enumerate(fence.content):
                if text[fence.indent : fence.indent + 1] == ":":
                    parsed = parse_field(text)
                    if parsed:
                        directive.fields.append(DocField(line_offset + fence.start + 2 + offset, *parsed))

    def flush_csv(fence: _Fence) -> None:
        # MyST reads each cell as a small page of its own: the cells of the
        # `header` option first, then those of the rows.
        options, body = _content_options(fence.content, 0, fence.indent)
        fmt = csv_format(options)
        rows = [
            (fence.start + 1 + n, _without_indent(text, fence.indent)) for n, text in enumerate(fence.content)
        ][body:]
        if fmt is None or "file" in options or "url" in options or not any(text.strip() for _, text in rows):
            return  # no table: an option is wrong, or the rows are elsewhere
        header = [(fence.start, text) for text in options.get("header", "").split("\n")]
        try:
            cells = csv_cells(header, fmt) + csv_cells(rows, fmt)
        except csv.Error:
            return
        for cell_line, cell in cells:
            _parse_lines(path, cell.split("\n"), ctx, line_offset + cell_line, found)

    def close(fence: _Fence) -> None:
        if fence.kind == "eval-rst":
            flush_eval_rst(fence)
        elif fence.kind == "csv":
            flush_csv(fence)
        elif fence.sig_index is not None and fence.fields:
            sig = found[fence.sig_index]
            found[fence.sig_index] = replace(sig, fields=tuple(fence.fields), overloads=(sig.params,))
        if fence.leave is not None:
            ctx.leave(*fence.leave)

    for idx, line in enumerate(lines):
        # CommonMark reads a fenced block as raw text up to the first line
        # that can close it, whatever is open inside: a closing fence ends
        # the outermost block it matches, and every block inside with it.
        closing = next((i for i, open_fence in enumerate(stack) if _closes(line, open_fence)), None)
        if closing is not None:
            while len(stack) > closing:
                close(stack.pop())
            pending_ignore = frozenset()
            continue
        top = stack[-1] if stack else None
        if top is not None and top.kind != "markdown":
            if top.kind in ("eval-rst", "csv"):
                top.content.append(line)
            continue

        ignore = _IGNORE.match(line)
        if ignore:
            pending_ignore = ignored_names(ignore["params"])
            continue

        fence = _FENCE.match(line)
        if fence and fence["fence"][0] == "`" and "`" in fence["info"]:
            fence = None  # CommonMark: inline code (```x``` at the start of a line), not a fence
        if not fence:
            if line.strip():
                pending_ignore = frozenset()
                # A field list item directly in a directive's body (MyST's
                # fieldlist syntax), not in a nested fence.
                if (
                    top is not None
                    and top.sig_index is not None
                    and idx >= top.body
                    and line[top.indent : top.indent + 1] == ":"
                ):
                    parsed = parse_field(line)
                    if parsed:
                        top.fields.append(DocField(line_offset + idx + 1, *parsed))
            continue

        char, length = fence["fence"][0], len(fence["fence"])
        indent = len(fence["indent"].expandtabs())
        expanded = line.expandtabs()
        if _indented_code(lines, idx, len(expanded) - len(expanded.lstrip())):
            continue  # an example in an indented code block, not a fence
        directive = _DIRECTIVE.match(fence["info"].strip())
        ignored, pending_ignore = pending_ignore, frozenset()
        if directive is None:
            # A plain ``` or ~~~ fence is code. A colon fence with no directive
            # (`:::` or `:::name`) is a container: MyST renders its content.
            stack.append(_Fence(char, length, "markdown" if char == ":" else "literal", indent=indent))
            continue
        name, arg = directive["name"], directive["arg"].strip()
        if name == "eval-rst":
            # MyST only knows {eval-rst} on ``` and ~~~ fences; on a colon
            # fence it is an unknown directive, and nothing in it is rendered.
            kind = "literal" if char == ":" else "eval-rst"
            stack.append(_Fence(char, length, kind, start=idx, indent=indent))
            continue
        if name == "csv-table":
            stack.append(_Fence(char, length, "csv", start=idx, indent=indent))
            continue
        if name in LITERAL_DIRECTIVES:
            stack.append(_Fence(char, length, "literal", indent=indent))
            continue
        if name in ("module", "currentmodule", "automodule"):
            ctx.module = _module_argument(name, arg)
            stack.append(_Fence(char, length, "markdown", indent=indent))
            continue

        leave = None
        sig_index = None
        body = 0
        if name in CALLABLE_DIRECTIVES or name in OTHER_OBJECT_DIRECTIVES:
            options, body = _fence_options(lines, idx, indent)
            # Only something to call is checked. An attribute, and a decorator
            # (`{decorator}`, or the `:decorator:` option of sphinxcontrib-trio:
            # shown as "@name", a usage), are read only for what their name
            # and options do to the directives nested in them.
            checked = name in CALLABLE_DIRECTIVES and "decorator" not in options
            if name == "method" and "staticmethod" in options:
                name = "staticmethod"
            named = None
            split = _split_signature(arg)
            if split is not None:
                # Sphinx's naming, as in the RST reader: `Inner.go` inside
                # `Widget` is `Widget.Inner.go`.
                named = _sphinx_name(split[0], ctx.klass)
                if checked:
                    sig_index = len(found)
                    # `:module:` names this object's module; empty means its name is complete.
                    sig_module = options.get("module", ctx.module)
                    found.append(
                        DocSignature(path, line_offset + idx + 1, name, sig_module, named[0], split[1], ignored)
                    )
            # The content goes under the name, as in the RST reader: under
            # a class, or under the prefix of a dotted name (`{method} C.cm`,
            # `{attribute} C.size`), and under a `:module:` option.
            nesting = name in CLASS_DIRECTIVES
            ctx.enter(named, nesting, options.get("module"))
            leave = (nesting, "module" in options)
        stack.append(
            _Fence(char, length, "markdown", sig_index=sig_index, indent=indent, body=body, leave=leave)
        )

    # CommonMark closes unterminated fences at the end of the document.
    while stack:
        close(stack.pop())

