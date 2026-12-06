"""Sphinx extension: report sigdrift findings as build warnings.

Add it to ``conf.py``::

    extensions = [..., "sigdrift.sphinxext"]

Each finding becomes a warning at its file and line, of type ``sigdrift``
and subtype the code, so ``suppress_warnings = ["sigdrift.SD003"]`` silences
one code and ``sphinx-build -W`` fails the build. Settings mirror
``[tool.sigdrift]``: ``sigdrift_select``, ``sigdrift_ignore``,
``sigdrift_include_brackets``, ``sigdrift_skip_modules`` and
``sigdrift_aliases``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sphinx.application import Sphinx
from sphinx.util import logging

from . import __version__
from .check import DEFAULT_CODES, DEFAULT_SKIP_MODULES, Resolver, check_signatures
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


def _on_source_read(app: Sphinx, docname: str, source: list[str]) -> None:
    path = Path(app.env.doc2path(docname))
    # source_suffix maps each suffix to "restructuredtext" or "markdown".
    filetype = dict(app.config.source_suffix).get(path.suffix)
    if filetype not in ("restructuredtext", "markdown"):
        return
    sigs = parse_doc(path, source[0], filetype)
    if not sigs:
        return
    report = check_signatures(
        sigs,
        ignore=app.config.sigdrift_ignore,
        select=app.config.sigdrift_select,
        include_brackets=app.config.sigdrift_include_brackets,
        resolver=_resolver(app),
    )
    for finding in report.findings:
        # Same shape as the CLI; Sphinx 8+ also appends "[sigdrift.<code>]".
        logger.warning(
            "%s %s: %s",
            finding.code,
            finding.name,
            finding.message,
            location=(docname, finding.line),
            type="sigdrift",
            subtype=finding.code,
        )


def setup(app: Sphinx) -> dict[str, Any]:
    app.add_config_value("sigdrift_select", list(DEFAULT_CODES), "env", list)
    app.add_config_value("sigdrift_ignore", [], "env", list)
    app.add_config_value("sigdrift_include_brackets", False, "env", bool)
    app.add_config_value("sigdrift_skip_modules", [], "env", list)
    app.add_config_value("sigdrift_aliases", {}, "env", dict)
    app.connect("source-read", _on_source_read)
    return {"version": __version__, "parallel_read_safe": True, "parallel_write_safe": True}
