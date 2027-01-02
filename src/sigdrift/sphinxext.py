"""Sphinx extension: report sigdrift findings as build warnings.

Add it to ``conf.py``::

    extensions = [..., "sigdrift.sphinxext"]

Each finding becomes a warning at its file and line, of type ``sigdrift``
and subtype the code, so ``suppress_warnings = ["sigdrift.SD003"]`` silences
one code and ``sphinx-build -W`` fails the build. Settings mirror
``[tool.sigdrift]``: ``sigdrift_select``, ``sigdrift_ignore``,
``sigdrift_include_brackets``, ``sigdrift_skip_modules``,
``sigdrift_aliases``, ``sigdrift_directives``, ``sigdrift_default_module`` and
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
from .check import ALL_CODES, DEFAULT_CODES, DEFAULT_SKIP_MODULES, Resolver, check_signatures
from .doctree import capture, take_signatures
from .rst import KNOWN_KINDS, directive_kinds
from .sources import parse_doc

logger = logging.getLogger(__name__)

READERS = ("doctree", "source")
#: Per document: (checked, unresolved, without a signature, unparsable), kept in the
#: environment so incremental and parallel builds still add up.
COUNTS_ATTR = "sigdrift_counts"


def _check_config(app: Sphinx, config: Any) -> None:
    """``config-inited``: settings that would otherwise silently check nothing."""
    if config.sigdrift_reader not in READERS:
        logger.warning(
            "sigdrift_reader must be one of %s, not %r; using %r",
            ", ".join(repr(r) for r in READERS), config.sigdrift_reader, READERS[0],
            type="sigdrift", subtype="config",
        )
        config.sigdrift_reader = READERS[0]
    select = config.sigdrift_select
    if isinstance(select, str):
        select = [c for c in select.replace(",", " ").split()]
    select = [str(c).upper() for c in select]
    unknown = [c for c in select if c not in ALL_CODES]
    if unknown:
        logger.warning(
            "sigdrift_select: unknown code(s) %s (known: %s)",
            ", ".join(unknown), ", ".join(ALL_CODES), type="sigdrift", subtype="config",
        )
    if not select:
        logger.warning(
            "sigdrift_select is empty, so sigdrift reports nothing (leave it out for the default codes)",
            type="sigdrift", subtype="config",
        )
    config.sigdrift_select = [c for c in select if c in ALL_CODES]
    kinds = dict(config.sigdrift_directives or {})
    wrong = sorted(f"{name!r}: {kind!r}" for name, kind in kinds.items() if kind not in KNOWN_KINDS)
    if wrong:
        logger.warning(
            "sigdrift_directives: unknown kind(s) %s (known: %s)",
            ", ".join(wrong), ", ".join(sorted(KNOWN_KINDS)), type="sigdrift", subtype="config",
        )
        config.sigdrift_directives = {name: kind for name, kind in kinds.items() if kind in KNOWN_KINDS}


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


def _counts(env: Any) -> dict[str, tuple[int, ...]]:
    counts = getattr(env, COUNTS_ATTR, None)
    if counts is None:
        counts = {}
        setattr(env, COUNTS_ATTR, counts)
    return counts


def _report(app: Sphinx, docname: str, sigs: list) -> None:
    if not sigs:
        _counts(app.env).pop(docname, None)
        return
    report = check_signatures(
        sigs,
        ignore=app.config.sigdrift_ignore,
        select=app.config.sigdrift_select,
        include_brackets=app.config.sigdrift_include_brackets,
        resolver=_resolver(app),
        default_module=app.config.sigdrift_default_module or None,
    )
    _counts(app.env)[docname] = (
        report.checked, len(report.unresolved), len(report.no_signature), len(report.unparsable),
    )
    # Entries written by 1.0.5 and earlier put the default module in front
    # of a name written in full: read them under the name reported now.
    accepted = {(report.as_written.get(n, n), p, c) for n, p, c in _baseline(app)}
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
    _report(app, app.env.docname, take_signatures(app.env))


def _on_source_read(app: Sphinx, docname: str, source: list[str]) -> None:
    """``sigdrift_reader = "source"``: sigdrift's own parsers, as on the command line."""
    if app.config.sigdrift_reader != "source":
        return
    path = Path(app.env.doc2path(docname))
    # source_suffix maps each suffix to "restructuredtext" or "markdown".
    filetype = dict(app.config.source_suffix).get(path.suffix)
    if filetype not in ("restructuredtext", "markdown"):
        return
    with directive_kinds(dict(app.config.sigdrift_directives or {})):
        sigs = parse_doc(path, source[0], filetype)
    _report(app, docname, sigs)


def _purge(app: Sphinx, env: Any, docname: str) -> None:
    _counts(env).pop(docname, None)


def _merge(app: Sphinx, env: Any, docnames: Any, other: Any) -> None:
    """Parallel reads: bring each worker's counts into the main environment."""
    theirs = _counts(other)
    mine = _counts(env)
    for docname in docnames:
        if docname in theirs:
            mine[docname] = theirs[docname]


def _summarize(app: Sphinx, exception: BaseException | None) -> None:
    """``build-finished``: how much was checked, and a warning if nothing was."""
    if exception is not None:
        return
    counts = list(_counts(app.env).values())
    if not counts:
        return
    checked = sum(c[0] for c in counts)
    unresolved = sum(c[1] for c in counts)
    no_signature = sum(c[2] for c in counts)
    # An environment pickled by 1.0.6 or earlier has no fourth count.
    unparsable = sum(c[3] for c in counts if len(c) > 3)
    logger.info(
        "sigdrift: %d checked signature(s); %d unresolved, %d without a signature%s",
        checked, unresolved, no_signature, f", {unparsable} unparsable" if unparsable else "",
    )
    if checked == 0 and unresolved:
        logger.warning(
            "sigdrift: none of the %d documented name(s) could be imported, so nothing was "
            "checked; is the documented package installed in the Python running Sphinx?",
            unresolved, type="sigdrift", subtype="unresolved",
        )


def setup(app: Sphinx) -> dict[str, Any]:
    app.add_config_value("sigdrift_select", list(DEFAULT_CODES), "env", list)
    app.add_config_value("sigdrift_ignore", [], "env", list)
    app.add_config_value("sigdrift_include_brackets", False, "env", bool)
    app.add_config_value("sigdrift_skip_modules", [], "env", list)
    app.add_config_value("sigdrift_aliases", {}, "env", dict)
    app.add_config_value("sigdrift_directives", {}, "env", dict)
    app.add_config_value("sigdrift_baseline", "", "env", str)
    app.add_config_value("sigdrift_default_module", "", "env", str)
    app.add_config_value("sigdrift_reader", "doctree", "env", str)
    app.connect("config-inited", _check_config)
    app.connect("env-purge-doc", _purge)
    app.connect("env-merge-info", _merge)
    app.connect("build-finished", _summarize)
    app.connect("object-description-transform", capture)
    app.connect("doctree-read", _on_doctree_read)
    app.connect("source-read", _on_source_read)
    return {"version": __version__, "parallel_read_safe": True, "parallel_write_safe": True}
