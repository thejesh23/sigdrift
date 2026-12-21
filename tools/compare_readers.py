"""Compare the extension's reader (what Sphinx parsed) with the command line's.

    python tools/compare_readers.py DOCS_DIR [--bare] [--strict]

Builds the docs with Sphinx's "dummy" builder (reading only, nothing
written) and, for every document, collects the signatures both ways:

- doctree: what the Sphinx extension checks (sigdrift.doctree);
- source: what ``sigdrift DOCS_DIR`` checks (sigdrift's RST and MyST parsers).

Then prints each signature only one of them found. Sphinx is the reference:
a signature only Sphinx found is one the command line misses, and one only
the command line found is usually text Sphinx doesn't treat as a signature.

``--bare`` uses a minimal conf.py (MyST only) instead of the project's own,
so the project's docs dependencies needn't be installed. Directives from
missing extensions (autodoc's ``automodule``, project-specific ones) then
don't run, which shows up as differences that a real build wouldn't have.

``--strict`` exits with status 1 if there is any difference. On a real
project some are expected and explained; on pages written by
generate_pages.py there should be none, which is what the nightly check
tests (.github/workflows/nightly-checks.yml).

Run it with a Python that has Sphinx (and myst-parser for .md pages).
Set SIGDRIFT_SRC=/path/to/sigdrift/src to test an unreleased checkout.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from sphinx.application import Sphinx  # noqa: E402

from sigdrift.doctree import capture, take_signatures  # noqa: E402
from sigdrift.sources import parse_doc  # noqa: E402

# Directives Sphinx records under a more general object type.
_SAME_AS = {
    "classmethod": "method", "staticmethod": "method", "abstractmethod": "method",
    "coroutinemethod": "method", "awaitablemethod": "method",
    "coroutinefunction": "function", "awaitablefunction": "function",
}

BARE_CONF = (
    "extensions = ['myst_parser']\n"
    "myst_enable_extensions = ['fieldlist', 'colon_fence', 'deflist']\n"
    "source_suffix = {'.rst': 'restructuredtext', '.md': 'markdown'}\n"
    "exclude_patterns = ['_build', '**/.venv', '**/node_modules']\n"
)


def key(sig, root: Path) -> tuple:
    path = Path(sig.path).resolve()
    rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
    params = _one_space(sig.params)
    # The forms too: which signatures of the directive document the same name
    # decides what is reported of each (see check._has_exact_form).
    return (rel, _SAME_AS.get(sig.directive, sig.directive), sig.module, sig.qualname, params,
            tuple(f.name for f in sig.fields), tuple(sorted(sig.ignored)),
            tuple(_one_space(form) for form in sig.forms))


def _one_space(params: str | None) -> str | None:
    return re.sub(r"\s+", " ", params) if params else params


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("docs", type=Path)
    ap.add_argument("--bare", action="store_true", help="minimal conf.py instead of the project's")
    ap.add_argument("--strict", action="store_true", help="exit with status 1 if there is any difference")
    args = ap.parse_args()

    root = args.docs.resolve()
    from_sphinx: Counter = Counter()
    from_source: Counter = Counter()

    def on_read(app, doctree):
        for sig in take_signatures(app.env):
            from_sphinx[key(sig, root)] += 1
        path = Path(app.env.doc2path(app.env.docname))
        filetype = dict(app.config.source_suffix).get(path.suffix)
        if filetype in ("restructuredtext", "markdown"):
            for sig in parse_doc(path, path.read_text(encoding="utf-8"), filetype):
                from_source[key(sig, root)] += 1

    # What the build writes (more than a gigabyte for 5,000 pages) is only
    # needed while it runs: left behind, a day of comparisons fills a disk.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        confdir = root
        if args.bare:
            confdir = work / "conf"
            confdir.mkdir()
            (confdir / "conf.py").write_text(BARE_CONF)
        app = Sphinx(root, confdir, work / "out", work / "doctrees", "dummy",
                     status=io.StringIO(), warning=io.StringIO(), freshenv=True)
        app.connect("object-description-transform", capture)
        app.connect("doctree-read", on_read)
        app.build()

    def order(key: tuple) -> tuple:
        # A module can be None (none declared): sort it as text.
        return tuple(str(part) for part in key)

    only_sphinx = sorted((from_sphinx - from_source).elements(), key=order)
    only_source = sorted((from_source - from_sphinx).elements(), key=order)
    print(f"{sum(from_sphinx.values())} signatures from Sphinx, {sum(from_source.values())} from "
          f"sigdrift's parsers; {len(only_sphinx)} only from Sphinx, {len(only_source)} only from the parsers")
    for label, group in (("sphinx-only", only_sphinx), ("parser-only", only_source)):
        for path, directive, module, qualname, params, fields, ignored, forms in group:
            name = f"{module}.{qualname}" if module else qualname
            also = f" [{len(forms)} forms]" if forms else ""
            print(f"{label} {path} {directive} {name}({params if params is not None else ''}){also}")
    if args.strict and (only_sphinx or only_source):
        sys.exit(1)


if __name__ == "__main__":
    main()
