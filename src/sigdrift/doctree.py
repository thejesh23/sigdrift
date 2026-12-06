"""Read documented signatures from Sphinx's own doctree.

Inside a Sphinx build this replaces sigdrift's RST and MyST parsers for the
extension: Sphinx has already decided which directives are real, which module
and class each object belongs to, and what its full name is, so sigdrift uses
those answers instead of re-deriving them. Only the parameter text is parsed by
sigdrift, from the exact signature Sphinx was given, so the matching rules are
the same as on the command line.

Two hooks are needed:

- ``object-description-transform`` fires while a directive is processed,
  before Sphinx merges ``:param`` fields into a "Parameters" list. That is the
  last moment each field's own name, spelling and line are visible, so they are
  copied onto the ``desc`` node here.
- ``doctree-read`` fires once the document is complete. :func:`read_doctree`
  then collects every Python-domain callable, its fields, and any
  ``sigdrift: ignore`` comment just above it.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from docutils import nodes
from sphinx import addnodes

from .rst import CALLABLE_DIRECTIVES, IGNORE_ALL, DocField, DocSignature, _split_signature, parse_field

#: Attribute on a ``desc`` node holding the fields captured before Sphinx
#: transforms them: a list of (line, kind, name).
FIELDS_ATTR = "sigdrift_fields"

# `sigdrift: ignore [params]` as the text of an RST/MyST comment, or inside an
# HTML comment (MyST turns those into raw nodes).
_IGNORE = re.compile(r"^\s*(?:<!--)?\s*sigdrift:\s*ignore\b(?P<params>.*?)\s*(?:-->)?\s*$")


def capture_fields(app, domain: str, objtype: str, content: addnodes.desc_content) -> None:
    """``object-description-transform`` handler: keep the raw parameter fields."""
    if domain != "py" or objtype not in CALLABLE_DIRECTIVES:
        return
    fields = []
    # Only the directive's own top-level field lists: nested directives have
    # already been processed, and their fields belong to them.
    for child in content.children:
        if not isinstance(child, nodes.field_list):
            continue
        for field in child.children:
            if not isinstance(field, nodes.field) or not len(field):
                continue
            parsed = parse_field(f":{field[0].astext()}:")
            if parsed:
                line = field.line or child.line or content.line or 0
                fields.append((line, *parsed))
    if fields and isinstance(content.parent, addnodes.desc):
        content.parent[FIELDS_ATTR] = fields


def _ignored(desc: addnodes.desc) -> frozenset[str]:
    """Names silenced by a ``sigdrift: ignore`` comment right above ``desc``."""
    parent = desc.parent
    if parent is None:
        return frozenset()
    for sibling in reversed(parent.children[: parent.index(desc)]):
        # Sphinx puts index entries and targets between the comment and the object.
        if isinstance(sibling, (addnodes.index, nodes.target)):
            continue
        is_comment = isinstance(sibling, nodes.comment) or (
            isinstance(sibling, nodes.raw) and "html" in sibling.get("format", "")
        )
        match = _IGNORE.match(sibling.astext().strip()) if is_comment else None
        if match is None:
            return frozenset()
        names = [n for n in re.split(r"[\s,]+", match["params"]) if n]
        return frozenset(names or [IGNORE_ALL])
    return frozenset()


def _is_autodoc(signode: addnodes.desc_signature) -> bool:
    """Signatures autodoc wrote from the code itself: nothing to compare.

    Their source is empty or names a docstring ("mod.py:docstring of f"),
    never a docs file.
    """
    source = signode.source or ""
    return not source or "docstring of " in source or Path(source).suffix in (".py", ".pyi", ".pyx")


def read_doctree(doctree: nodes.document) -> list[DocSignature]:
    """Every documented Python callable in a read document."""
    found: list[DocSignature] = []
    for desc in doctree.findall(addnodes.desc):
        if desc.get("domain") != "py" or desc.get("objtype") not in CALLABLE_DIRECTIVES:
            continue
        raw_fields = desc.attributes.pop(FIELDS_ATTR, [])
        signodes = [s for s in desc.children if isinstance(s, addnodes.desc_signature)]
        if not signodes or any(_is_autodoc(s) for s in signodes):
            continue
        ignored = _ignored(desc)
        sigs = []
        for signode in signodes:
            fullname = signode.get("fullname")
            if not fullname:
                continue  # Sphinx could not parse this signature either
            split = _split_signature(signode.rawsource)
            params = split[1] if split else None
            sigs.append(
                DocSignature(
                    Path(signode.source or doctree["source"]), signode.line or 0, desc["objtype"],
                    # None: no module declared; "": an empty `:module:` option.
                    signode.get("module"), fullname, params, ignored,
                )
            )
        if not sigs:
            continue
        if raw_fields:
            # As in the RST parser: the first signature carries the fields, and
            # they may describe any of the directive's signatures.
            sigs[0] = replace(
                sigs[0],
                fields=tuple(DocField(line, kind, name) for line, kind, name in raw_fields),
                overloads=tuple(s.params for s in sigs),
            )
        found.extend(sigs)
    return found
