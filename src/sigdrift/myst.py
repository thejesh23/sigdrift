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

from .rst import (
    CALLABLE_DIRECTIVES,
    CLASS_DIRECTIVES,
    IGNORE_ALL,
    DocField,
    DocSignature,
    _split_signature,
    parse_field,
    parse_rst,
)

_FENCE = re.compile(r"^\s*(?P<fence>`{3,}|~{3,}|:{3,})(?P<info>.*)$")
_DIRECTIVE = re.compile(r"^\{(?:py:)?(?P<name>[a-z][\w-]*)\}\s*(?P<arg>.*)$")
# `% sigdrift: ignore [params]` (a MyST comment) or the HTML comment form.
_IGNORE = re.compile(
    r"^\s*(?:%|<!--)\s*sigdrift:\s*ignore\b(?P<params>.*?)\s*(?:-->)?\s*$"
)
#: Directives whose body is literal text, not Markdown.
LITERAL_DIRECTIVES = frozenset(
    {
        "code", "code-block", "sourcecode", "code-cell", "literalinclude",
        "math", "raw", "csv-table", "mermaid", "graphviz", "doctest",
        "testcode", "testoutput", "ipython",
    }
)


@dataclass
class _Fence:
    char: str
    length: int
    kind: str  # "markdown" (directive body), "literal" (code), "eval-rst"
    class_name: str | None = None
    #: A ``:module:`` option on this directive: None inherits, "" means none.
    module: str | None = None
    start: int = 0  # index of the opening line
    content: list[str] = field(default_factory=list)
    #: Index in ``found`` of the signature this directive documents.
    sig_index: int | None = None
    #: Parameter fields (``:param x:``) in this directive's own body.
    fields: list[DocField] = field(default_factory=list)


def _closes(line: str, fence: _Fence) -> bool:
    match = _FENCE.match(line)
    return bool(
        match
        and match["fence"][0] == fence.char
        and len(match["fence"]) >= fence.length
        and not match["info"].strip()
    )


_OPTION = re.compile(r"^:(?P<key>[\w-]+):\s*(?P<value>.*)$")
_YAML_OPTION = re.compile(r"^(?P<key>[\w-]+):\s*(?P<value>.*)$")


def _fence_options(lines: list[str], start: int) -> dict[str, str]:
    """Options right after a directive's opening fence: ``:key: value`` lines
    or a ``---`` YAML block."""
    options: dict[str, str] = {}
    rest = lines[start + 1 :]
    if rest and rest[0].strip() == "---":
        for line in rest[1:]:
            if line.strip() == "---":
                break
            option = _YAML_OPTION.match(line.strip())
            if option:
                options[option["key"]] = option["value"].strip().strip("'\"")
        return options
    for line in rest:
        option = _OPTION.match(line.strip())
        if not option:
            break
        options[option["key"]] = option["value"].strip()
    return options


def parse_myst(path: Path, text: str | None = None) -> list[DocSignature]:
    """Return every callable signature documented in one MyST ``.md`` file."""
    if text is None:
        text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    module: str | None = None
    stack: list[_Fence] = []
    found: list[DocSignature] = []
    pending_ignore: frozenset[str] = frozenset()

    def flush_eval_rst(fence: _Fence) -> None:
        found.extend(
            parse_rst(path, "\n".join(fence.content), module=module, line_offset=fence.start + 1)
        )

    def close(fence: _Fence) -> None:
        if fence.kind == "eval-rst":
            flush_eval_rst(fence)
        elif fence.sig_index is not None and fence.fields:
            sig = found[fence.sig_index]
            found[fence.sig_index] = replace(sig, fields=tuple(fence.fields), overloads=(sig.params,))

    for idx, line in enumerate(lines):
        top = stack[-1] if stack else None
        if top is not None and _closes(line, top):
            stack.pop()
            close(top)
            pending_ignore = frozenset()
            continue
        if top is not None and top.kind != "markdown":
            if top.kind == "eval-rst":
                top.content.append(line)
            continue

        ignore = _IGNORE.match(line)
        if ignore:
            names = [n for n in re.split(r"[\s,]+", ignore["params"]) if n]
            pending_ignore = frozenset(names or [IGNORE_ALL])
            continue

        fence = _FENCE.match(line)
        if not fence:
            if line.strip():
                pending_ignore = frozenset()
                # A field list item directly in a directive's body (MyST's
                # fieldlist syntax), not in a nested fence.
                if top is not None and top.sig_index is not None and line[:1] == ":":
                    parsed = parse_field(line)
                    if parsed:
                        top.fields.append(DocField(idx + 1, *parsed))
            continue

        char, length = fence["fence"][0], len(fence["fence"])
        directive = _DIRECTIVE.match(fence["info"].strip()) if char != "~" else None
        ignored, pending_ignore = pending_ignore, frozenset()
        if directive is None:
            stack.append(_Fence(char, length, "literal"))
            continue
        name, arg = directive["name"], directive["arg"].strip()
        if name == "eval-rst":
            stack.append(_Fence(char, length, "eval-rst", start=idx))
            continue
        if name in LITERAL_DIRECTIVES:
            stack.append(_Fence(char, length, "literal"))
            continue
        if name in ("module", "currentmodule"):
            module = None if arg in ("", "None") else arg
            stack.append(_Fence(char, length, "markdown"))
            continue

        class_name = None
        override = None
        sig_index = None
        options = _fence_options(lines, idx) if name in CALLABLE_DIRECTIVES else {}
        # `:decorator:` shows it as "@name": a usage, skipped like `{decorator}`.
        if name in CALLABLE_DIRECTIVES and "decorator" not in options:
            split = _split_signature(arg)
            if split is not None:
                qualname, params = split
                outer = next((f.class_name for f in reversed(stack) if f.class_name), None)
                if outer and "." not in qualname:
                    qualname = f"{outer}.{qualname}"
                sig_module = next((f.module for f in reversed(stack) if f.module is not None), module)
                if "module" in options:
                    # `:module:` names this object's module; empty means its name is complete.
                    value = options["module"]
                    override = sig_module = "" if value in ("", "None") else value
                sig_index = len(found)
                found.append(DocSignature(path, idx + 1, name, sig_module, qualname, params, ignored))
                if name in CLASS_DIRECTIVES:
                    class_name = qualname
        stack.append(
            _Fence(char, length, "markdown", class_name=class_name, module=override, sig_index=sig_index)
        )

    # CommonMark closes unterminated fences at the end of the document.
    for fence in reversed(stack):
        close(fence)
    return found
