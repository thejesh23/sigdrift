"""Read documented signatures from what Sphinx itself parsed.

Inside a Sphinx build this replaces sigdrift's RST and MyST parsers for the
extension: Sphinx has already decided which directives are real, which module
and class each object belongs to, and what its full name is, so sigdrift uses
those answers instead of re-deriving them. Only the parameter text is parsed by
sigdrift, from the exact signature Sphinx was given, so the matching rules are
the same as on the command line.

Everything is captured in the ``object-description-transform`` event, which
Sphinx fires while processing each object directive:

- the signatures are complete by then, with Sphinx's module and full name;
- the ``:param`` fields are still separate, before Sphinx merges them into a
  "Parameters" list, so each keeps its own name and line;
- it fires even for ``:no-typesetting:`` directives, whose entries never reach
  the finished document (CPython documents many aliases that way).

The captured signatures wait in Sphinx's per-document storage until
``doctree-read``, where :func:`take_signatures` collects them. They are not
kept on the doctree itself: MyST parses an ``{eval-rst}`` block into a
separate, temporary document and moves only its nodes, so anything stored on
that document would be lost.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from docutils import nodes
from sphinx import addnodes

from .rst import (
    CALLABLE_DIRECTIVES,
    DocField,
    DocSignature,
    _split_signature,
    ignored_names,
    parse_field,
    source_lines,
)

#: Key, in Sphinx's storage for the document being read, of the signatures
#: captured while reading it.
SIGNATURES_KEY = "sigdrift_signatures"


def _current(env) -> object:
    """Sphinx's storage for the document being read: ``env.current_document``
    (Sphinx 8.2+), or the ``env.temp_data`` dict it replaced."""
    current = getattr(env, "current_document", None)
    return current if current is not None else env.temp_data

# A `sigdrift: ignore [params]` comment in RST (`..`), MyST (`%`) or HTML;
# ignored_names() drops a closing "-->" along with any reason after "--".
_IGNORE = re.compile(r"^\s*(?:\.\.|%|<!--)\s*sigdrift:\s*ignore\b(?P<params>.*)$")
# docutils turns these into spaces before it splits a file into lines.
_VERTICAL_SPACE = re.compile(r"[\v\f]")


class _SourceLines:
    """Lines of the files directives come from, read once per file version
    (``sphinx-autobuild`` rereads edited files in the same process)."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, bool], tuple[float, list[str]]] = {}

    def __call__(self, path: str, markdown: bool = False) -> list[str]:
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            return []
        cached = self._cache.get((path, markdown))
        if cached is None or cached[0] != mtime:
            try:
                text = Path(path).read_text(encoding="utf-8-sig")
                # Sphinx's line numbers count lines as the parser splits
                # them: MyST at line endings only, docutils at more.
                lines = source_lines(text) if markdown else _VERTICAL_SPACE.sub(" ", text).splitlines()
            except (OSError, UnicodeDecodeError):
                lines = []
            self._cache[(path, markdown)] = cached = (mtime, lines)
        return cached[1]


_lines = _SourceLines()


def _ignored(source: str, line: int, markdown: bool = False) -> frozenset[str]:
    """Names silenced by a ``sigdrift: ignore`` comment on the nearest non-blank
    line above the directive, as the command line reads it. ``markdown``:
    the file is one MyST parses."""
    lines = _lines(source, markdown)
    for index in range(min(line - 2, len(lines) - 1), -1, -1):
        text = lines[index]
        if not text.strip():
            continue
        match = _IGNORE.match(text)
        if match is None:
            return frozenset()
        return ignored_names(match["params"])
    return frozenset()


def _is_autodoc(source: str) -> bool:
    """Signatures autodoc wrote from the code itself: nothing to compare.

    Their source is empty or names a docstring ("mod.py:docstring of f"),
    never a docs file.
    """
    return not source or "docstring of " in source or Path(source).suffix in (".py", ".pyi", ".pyx")


def _is_decorator(signode: addnodes.desc_signature) -> bool:
    """``.. decorator::`` becomes a ``py:function`` whose signature starts with "@".

    Its parameters describe a usage (``lru_cache(user_function)``), not a call,
    so it is skipped, as on the command line.
    """
    first = signode.children[0] if signode.children else None
    return isinstance(first, addnodes.desc_addname) and first.astext() == "@"


def _is_static(signode: addnodes.desc_signature) -> bool:
    """``.. method::`` with the ``:staticmethod:`` option: shown as "static"."""
    return any(
        isinstance(child, addnodes.desc_annotation) and "static" in child.astext().split()
        for child in signode.children
    )


def _fields(content: addnodes.desc_content) -> tuple[DocField, ...]:
    """The directive's own top-level ``:param`` fields. Nested directives have
    been processed already, and their fields belong to them."""
    fields = []
    for child in content.children:
        if not isinstance(child, nodes.field_list):
            continue
        for field in child.children:
            if not isinstance(field, nodes.field) or not len(field):
                continue
            parsed = parse_field(f":{field[0].astext()}:")
            if parsed:
                fields.append(DocField(field.line or child.line or 0, *parsed))
    return tuple(fields)


def capture(app, domain: str, objtype: str, content: addnodes.desc_content) -> None:
    """``object-description-transform`` handler: record this directive's signatures."""
    desc = content.parent
    if domain != "py" or objtype not in CALLABLE_DIRECTIVES or not isinstance(desc, addnodes.desc):
        return
    signodes = [s for s in desc.children if isinstance(s, addnodes.desc_signature)]
    if not signodes or any(_is_decorator(s) for s in signodes):
        return
    source, line = signodes[0].source or "", signodes[0].line or 0
    if _is_autodoc(source):
        return
    suffixes = getattr(app.config, "source_suffix", None) or {}
    ignored = _ignored(source, line, dict(suffixes).get(Path(source).suffix) == "markdown")
    if objtype == "method" and _is_static(signodes[0]):
        objtype = "staticmethod"
    sigs = []
    for signode in signodes:
        fullname = signode.get("fullname")
        if not fullname:
            continue  # Sphinx could not parse this signature either
        split = _split_signature(signode.rawsource)
        sigs.append(
            DocSignature(
                Path(source), line, objtype,
                # None: no module declared; "": an empty `:module:` option.
                signode.get("module"), fullname, split[1] if split else None, ignored,
            )
        )
    if not sigs:
        return
    fields = _fields(content)
    if fields:
        # As in the RST parser: the first signature carries the fields, and
        # they may describe any of the directive's signatures.
        sigs[0] = replace(sigs[0], fields=fields, overloads=tuple(s.params for s in sigs))
    current = _current(app.env)
    pending = current.get(SIGNATURES_KEY)
    if pending is None:
        pending = []
        current[SIGNATURES_KEY] = pending
    pending.extend(sigs)


def take_signatures(env) -> list[DocSignature]:
    """``doctree-read``: the signatures captured while reading the current
    document, in file order. They are removed, so each is reported once."""
    current = _current(env)
    sigs = current.get(SIGNATURES_KEY) or []
    current[SIGNATURES_KEY] = []
    return sorted(sigs, key=lambda s: (str(s.path), s.line))
