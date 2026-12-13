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

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import rst
from .rst import (
    CALLABLE_DIRECTIVES,
    CLASS_DIRECTIVES,
    OTHER_OBJECT_DIRECTIVES,
    DocField,
    DocSignature,
    _sphinx_name,
    _split_signature,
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
    kind: str  # "markdown" (directive body), "literal" (code), "eval-rst"
    class_name: str | None = None
    #: A ``:module:`` option on this directive: None inherits, "" means none.
    module: str | None = None
    start: int = 0  # index of the opening line
    indent: int = 0  # column of the opening fence
    content: list[str] = field(default_factory=list)
    #: Index in ``found`` of the signature this directive documents.
    sig_index: int | None = None
    #: Parameter fields (``:param x:``) in this directive's own body.
    fields: list[DocField] = field(default_factory=list)


def _closes(line: str, fence: _Fence) -> bool:
    match = _CLOSING_FENCE.match(line)
    return bool(match and match["fence"][0] == fence.char and len(match["fence"]) >= fence.length)


_OPTION = re.compile(r"^:(?P<key>[\w-]+):\s*(?P<value>.*)$")
_YAML_OPTION = re.compile(r"^(?P<key>[\w-]+):\s*(?P<value>.*)$")


def _fence_options(lines: list[str], start: int) -> dict[str, str]:
    """Options right after a directive's opening fence: ``:key: value`` lines
    or a ``---`` YAML block."""
    options: dict[str, str] = {}
    if start + 1 < len(lines) and lines[start + 1].strip() == "---":
        for i in range(start + 2, len(lines)):
            line = lines[i]
            if line.strip() == "---":
                break
            option = _YAML_OPTION.match(line.strip())
            if option:
                options[option["key"]] = option["value"].strip().strip("'\"")
        return options
    for i in range(start + 1, len(lines)):
        option = _OPTION.match(lines[i].strip())
        if not option:
            break
        options[option["key"]] = option["value"].strip()
    return options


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
    lines = source_lines(text)
    module: str | None = None
    stack: list[_Fence] = []
    found: list[DocSignature] = []
    pending_ignore: frozenset[str] = frozenset()

    def flush_eval_rst(fence: _Fence) -> None:
        # The block starts in the enclosing MyST class, and a module it sets
        # (`.. currentmodule::`) applies to the rest of the page.
        nonlocal module
        outer = next((f.class_name for f in reversed(stack) if f.class_name), None)
        # A `:module:` option on a directive around the block applies to it too.
        override = next((f.module for f in reversed(stack) if f.module is not None), None)
        sigs, module = parse_rst_fragment(
            path, "\n".join(fence.content), module=module, line_offset=fence.start + 1,
            classname=outer, scope_module=override,
        )
        found.extend(sigs)
        # A field list at the top of the block lands in the body of the
        # directive around it (a common way to write `:param:` fields in
        # MyST without its fieldlist extension): they are that directive's.
        directive = stack[-1] if stack else None
        if directive is not None and directive.sig_index is not None:
            for offset, text in enumerate(fence.content):
                if text[fence.indent : fence.indent + 1] == ":":
                    parsed = parse_field(text)
                    if parsed:
                        directive.fields.append(DocField(fence.start + 2 + offset, *parsed))

    def close(fence: _Fence) -> None:
        if fence.kind == "eval-rst":
            flush_eval_rst(fence)
        elif fence.sig_index is not None and fence.fields:
            sig = found[fence.sig_index]
            found[fence.sig_index] = replace(sig, fields=tuple(fence.fields), overloads=(sig.params,))

    for idx, line in enumerate(lines):
        # CommonMark reads a fenced block as raw text up to the first line
        # that can close it, whatever is open inside: a closing fence ends
        # the outermost block it matches, and every block inside with it.
        closing = next((i for i, open_fence in enumerate(stack) if _closes(line, open_fence)), None)
        if closing is not None:
            for inner in reversed(stack[closing:]):
                stack.pop()
                close(inner)
            pending_ignore = frozenset()
            continue
        top = stack[-1] if stack else None
        if top is not None and top.kind != "markdown":
            if top.kind == "eval-rst":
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
                if top is not None and top.sig_index is not None and line[top.indent : top.indent + 1] == ":":
                    parsed = parse_field(line)
                    if parsed:
                        top.fields.append(DocField(idx + 1, *parsed))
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
        if name in LITERAL_DIRECTIVES:
            stack.append(_Fence(char, length, "literal", indent=indent))
            continue
        if name in ("module", "currentmodule", "automodule"):
            module = None if arg in ("", "None") else arg
            stack.append(_Fence(char, length, "markdown", indent=indent))
            continue

        class_name = None
        override = None
        sig_index = None
        if name in CALLABLE_DIRECTIVES or name in OTHER_OBJECT_DIRECTIVES:
            options = _fence_options(lines, idx)
            # Only something to call is checked. An attribute, and a decorator
            # (`{decorator}`, or the `:decorator:` option of sphinxcontrib-trio:
            # shown as "@name", a usage), are read only for what their name
            # and options do to the directives nested in them.
            checked = name in CALLABLE_DIRECTIVES and "decorator" not in options
            if name == "method" and "staticmethod" in options:
                name = "staticmethod"
            # `:module:` names this object's module and the module of what is
            # nested in it; empty means the names are complete.
            if "module" in options:
                override = "" if options["module"] in ("", "None") else options["module"]
            split = _split_signature(arg)
            if split is not None:
                outer = next((f.class_name for f in reversed(stack) if f.class_name), None)
                # Sphinx's naming, as in the RST reader: `Inner.go` inside
                # `Widget` is `Widget.Inner.go`; inside `{method} C.cm` or
                # `{attribute} C.size`, names are put under C.
                qualname, content_class = _sphinx_name(split[0], outer)
                class_name = qualname if name in CLASS_DIRECTIVES else content_class or None
                if checked:
                    sig_module = override
                    if sig_module is None:
                        sig_module = next((f.module for f in reversed(stack) if f.module is not None), module)
                    sig_index = len(found)
                    found.append(DocSignature(path, idx + 1, name, sig_module, qualname, split[1], ignored))
        stack.append(
            _Fence(char, length, "markdown", class_name=class_name, module=override,
                   sig_index=sig_index, indent=indent)
        )

    # CommonMark closes unterminated fences at the end of the document.
    for fence in reversed(stack):
        close(fence)
    return found
