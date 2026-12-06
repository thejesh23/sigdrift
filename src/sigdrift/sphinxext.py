"""Sphinx extension: report sigdrift findings as build warnings.

Add it to ``conf.py``::

    extensions = [..., "sigdrift.sphinxext"]

Each finding becomes a warning at its file and line, of type ``sigdrift``
and subtype the code, so ``suppress_warnings = ["sigdrift.SD003"]`` silences
one code and ``sphinx-build -W`` fails the build. Settings mirror
``[tool.sigdrift]``: ``sigdrift_select``, ``sigdrift_ignore``,
``sigdrift_include_brackets``, ``sigdrift_skip_modules`` and
``sigdrift_aliases`` and
``sigdrift_baseline`` (a baseline file, relative to ``conf.py``).

By default it checks what Sphinx itself read (``sigdrift_reader =
"doctree"``): Sphinx's own module and full name for every object, so the
extension never disagrees with Sphinx about what the docs say. Set
``sigdrift_reader = "source"`` to use sigdrift's RST and MyST parsers instead,
as the command line does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docutils import nodes
from sphinx.application import Sphinx
from sphinx.util import logging

from . import __version__
from .baseline import BaselineError, Key, key, load_baseline
from .check import DEFAULT_CODES, DEFAULT_SKIP_MODULES, Resolver, check_signatures
from .doctree import capture_fields, read_doctree
from .sources import parse_doc

logger = logging.getLogger(__name__)


def _resolver(app: Sphinx) -> Resolver:
    resolver = getattr(app, "_sigdrift_resolver", None)
    if resolver is None:
        resolver = Resolver(
            skip_modules=[*DEFAULT_SKIP_MODULES, *app.config.sigdrift_skip_modules],
            aliases=dict(app.config.sigdrift_aliases),
        )
        app._sigdrift_resolver = resolver  # type: ignore[attr-defined]
    return resolver


def _baseline(app: Sphinx) -> set[Key]:
    """Accepted findings from ``sigdrift_baseline`` (relative to conf.py), loaded once."""
    cached = getattr(app, "_sigdrift_baseline", None)
    if cached is None:
        cached = set()
        if app.config.sigdrift_baseline:
            path = Path(app.confdir) / app.config.sigdrift_baseline
            try:
                cached = load_baseline(path)
            except BaselineError as exc:
                logger.warning("%s", exc, type="sigdrift", subtype="baseline")
        app._sigdrift_baseline = cached  # type: ignore[attr-defined]
    return cached


def _report(app: Sphinx, docname: str, sigs: list) -> None:
    if not sigs:
        return
    report = check_signatures(
        sigs,
        ignore=app.config.sigdrift_ignore,
        select=app.config.sigdrift_select,
        include_brackets=app.config.sigdrift_include_brackets,
        resolver=_resolver(app),
        default_module=app.config.sigdrift_default_module or None,
    )
    accepted = _baseline(app)
    doc_path = Path(app.env.doc2path(docname)).resolve()
    for finding in report.findings:
        if key(finding) in accepted:
            continue
        # A file pulled in with `.. include::` is reported at its own path.
        if Path(finding.path).resolve() == doc_path:
            location: Any = (docname, finding.line)
        else:
            location = f"{finding.path}:{finding.line}"
        # Same shape as the CLI; Sphinx 8+ also appends "[sigdrift.<code>]".
        logger.warning(
            "%s %s: %s",
            finding.code,
            finding.name,
            finding.message,
            location=location,
            type="sigdrift",
            subtype=finding.code,
        )


def _on_doctree_read(app: Sphinx, doctree: nodes.document) -> None:
    """The default reader: what Sphinx itself parsed."""
    if app.config.sigdrift_reader != "doctree":
        return
    _report(app, app.env.docname, read_doctree(doctree))


def _on_source_read(app: Sphinx, docname: str, source: list[str]) -> None:
    """``sigdrift_reader = "source"``: sigdrift's own parsers, as on the command line."""
    if app.config.sigdrift_reader != "source":
        return
    path = Path(app.env.doc2path(docname))
    # source_suffix maps each suffix to "restructuredtext" or "markdown".
    filetype = dict(app.config.source_suffix).get(path.suffix)
    if filetype not in ("restructuredtext", "markdown"):
        return
    _report(app, docname, parse_doc(path, source[0], filetype))


def setup(app: Sphinx) -> dict[str, Any]:
    app.add_config_value("sigdrift_select", list(DEFAULT_CODES), "env", list)
    app.add_config_value("sigdrift_ignore", [], "env", list)
    app.add_config_value("sigdrift_include_brackets", False, "env", bool)
    app.add_config_value("sigdrift_skip_modules", [], "env", list)
    app.add_config_value("sigdrift_aliases", {}, "env", dict)
    app.add_config_value("sigdrift_baseline", "", "env", str)
    app.add_config_value("sigdrift_default_module", "", "env", str)
    app.add_config_value("sigdrift_reader", "doctree", "env", str)
    app.connect("object-description-transform", capture_fields)
    app.connect("doctree-read", _on_doctree_read)
    app.connect("source-read", _on_source_read)
    return {"version": __version__, "parallel_read_safe": True, "parallel_write_safe": True}
