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
    set_forms,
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
#: How many lines above the one Sphinx gives the extension looks for what is
#: written, on a page MyST parsed (see _written_at).
MAX_LINES_AHEAD = 10
_BACKSLASH = re.compile(r"\\(.)")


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


def _written_at(source: str, line: int, holds, after: int = 0) -> int:
    """The line of a MyST page where something is written, given the line
    Sphinx has for it. ``holds(text)`` says whether a line is that line.

    MyST's line numbers are the file's at the top of a page, and not always
    inside a directive:

    - where a directive written with colons starts with another one, MyST
      puts a blank line before its content and counts it, so every line in
      that directive is one further down for it, and one more for each such
      directive around it;
    - it cuts the content of a directive into lines as Python does, at a
      form feed too, and counts the lines after one a line further down;
    - up to 5.1 it counts one line too many under text that follows a
      directive's name.

    A finding would point below the directive, and the comment above it
    would be looked for on the wrong line. So the line is looked for where
    the file has it: at the line Sphinx gives, then on the lines above it,
    up to MAX_LINES_AHEAD of them and none at or above line ``after``. If no
    line there holds it, Sphinx's line stands.
    """
    lines = _lines(source, True)
    for candidate in range(min(line, len(lines)), max(line - MAX_LINES_AHEAD - 1, after, 0), -1):
        if holds(lines[candidate - 1]):
            return candidate
    return line


def _opens(signature: str):
    """Whether a line is the first line of a directive with this signature:
    the signature right after the directive's name (``{py:function} f(a)``,
    or ``.. py:function:: f(a)`` in an ``{eval-rst}`` block), with nothing
    but white space after it. Backslashes don't count: Sphinx can be set to
    drop them from a signature."""
    pattern = re.compile(r"(?:\}|::)[ \t]+" + re.escape(_BACKSLASH.sub(r"\1", signature)) + r"(?:\s|$)")
    return lambda text: pattern.search(_BACKSLASH.sub(r"\1", text)) is not None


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


def _field_name(node: nodes.Element) -> str:
    """A field's name as written. In RST a name that ends in an underscore is
    a link (``:param type_:``), and the text of the link is without it."""
    return "".join(
        child.rawsource
        if isinstance(child, nodes.reference) and re.fullmatch(r"\w+_", child.rawsource)
        else child.astext()
        for child in node.children
    )


def _fields(content: addnodes.desc_content, source: str = "", top: int = 0) -> tuple[DocField, ...]:
    """The directive's own top-level ``:param`` fields. Nested directives have
    been processed already, and their fields belong to them. ``source``: the
    MyST page they are on, to give each the line it is written on, below the
    directive's own line ``top``."""
    fields = []
    for child in content.children:
        if not isinstance(child, nodes.field_list):
            continue
        for field in child.children:
            if not isinstance(field, nodes.field) or not len(field):
                continue
            written = f":{_field_name(field[0])}:"
            parsed = parse_field(written)
            if parsed:
                line = field.line or child.line or 0
                if source and line:
                    line = _written_at(source, line, lambda text: written in _BACKSLASH.sub(r"\1", text), top)
                fields.append(DocField(line, *parsed))
    return tuple(fields)


def capture(app, domain: str, objtype: str, content: addnodes.desc_content) -> None:
    """``object-description-transform`` handler: record this directive's signatures."""
    desc = content.parent
    kinds = {k.lower().removeprefix("py:"): v for k, v in (getattr(app.config, "sigdrift_directives", None) or {}).items()}
    if objtype in kinds and domain in ("py", ""):
        # A project's own directive, in the Python domain or registered without one.
        domain, objtype = "py", kinds[objtype]
    if domain != "py" or objtype not in CALLABLE_DIRECTIVES or not isinstance(desc, addnodes.desc):
        return
    signodes = [s for s in desc.children if isinstance(s, addnodes.desc_signature)]
    if not signodes or any(_is_decorator(s) for s in signodes):
        return
    source, line = signodes[0].source or "", signodes[0].line or 0
    if _is_autodoc(source):
        return
    suffixes = getattr(app.config, "source_suffix", None) or {}
    markdown = dict(suffixes).get(Path(source).suffix) == "markdown"
    if markdown and line and signodes[0].rawsource.strip():
        line = _written_at(source, line, _opens(signodes[0].rawsource.strip()))
    ignored = _ignored(source, line, markdown)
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
    set_forms(sigs)
    fields = _fields(content, source if markdown else "", line)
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
