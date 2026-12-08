"""The extension's default reader: Sphinx's own doctree."""

import io
from pathlib import Path
from textwrap import dedent

import pytest

pytest.importorskip("sphinx")

from sphinx.application import Sphinx  # noqa: E402
from sphinx.util.docutils import docutils_namespace  # noqa: E402

from sigdrift.doctree import capture, take_signatures  # noqa: E402
from sigdrift.rst import IGNORE_ALL, parse_rst  # noqa: E402

from test_sphinxext import build  # noqa: E402

PAGE = dedent(
    """\
    Sample
    ======

    .. module:: sample_pkg

    .. sigdrift: ignore data
    .. function:: loads(data, *, fmt=None)
                  loads(data, extra)

       :param list data: The input.
       :type data: list

       .. method:: nested(x)

          :param x: Belongs to nested.

    .. function:: old(a[, b[, c]])

    .. class:: Widget(size)
       :module:

       .. method:: resize(w, h)

    Example::

       .. function:: example_only(x)

    .. code-block:: rst

       .. function:: in_code_block(x)
    """
)


def read(tmp_path, files, conf=""):
    """Build ``files`` and return what read_doctree saw, per document."""
    src = tmp_path / "src"
    src.mkdir()
    seen = {}

    def on_read(app, doctree):
        seen[app.env.docname] = take_signatures(app.env)

    (src / "conf.py").write_text(conf, encoding="utf-8")
    for name, text in files.items():
        (src / name).write_text(text, encoding="utf-8")
    with docutils_namespace():
        app = Sphinx(src, src, tmp_path / "out", tmp_path / "doctrees", "dummy",
                     status=io.StringIO(), warning=io.StringIO(), freshenv=True)
        app.connect("object-description-transform", capture)
        app.connect("doctree-read", on_read)
        app.build()
    return seen


def test_reads_what_sphinx_read(tmp_path):
    sigs = read(tmp_path, {"index.rst": PAGE})["index"]
    assert [(s.line, s.directive, s.module, s.qualname, s.params) for s in sigs] == [
        (7, "function", "sample_pkg", "loads", "data, *, fmt=None"),
        (7, "function", "sample_pkg", "loads", "data, extra"),
        (13, "method", "sample_pkg", "nested", "x"),
        (17, "function", "sample_pkg", "old", "a[, b[, c]]"),
        (19, "class", "", "Widget", "size"),
        (22, "method", "", "Widget.resize", "w, h"),
    ]


def test_matches_the_rst_parser_except_lines_of_overloads(tmp_path):
    from_sphinx = read(tmp_path, {"index.rst": PAGE})["index"]
    from_rst = parse_rst(Path("index.rst"), PAGE)
    key = lambda s: (s.directive, s.module, s.qualname, s.params, s.ignored)  # noqa: E731
    assert [key(s) for s in from_sphinx] == [key(s) for s in from_rst]
    # Sphinx gives every signature of a directive the directive's line.
    assert [s.line for s in from_rst] == [7, 8, 13, 17, 19, 22]


def test_fields_and_ignores(tmp_path):
    loads, second, nested, *_ = read(tmp_path, {"index.rst": PAGE})["index"]
    assert [(f.line, f.kind, f.name) for f in loads.fields] == [(10, "param", "data"), (11, "type", "data")]
    assert loads.overloads == ("data, *, fmt=None", "data, extra")
    assert second.fields == ()
    assert [f.name for f in nested.fields] == ["x"]
    assert loads.ignored == frozenset({"data"})
    assert nested.ignored == frozenset()


def test_myst_fields_and_ignore_comments(tmp_path):
    pytest.importorskip("myst_parser")
    page = dedent(
        """\
        # Sample

        ```{module} sample_pkg
        ```

        % sigdrift: ignore value
        ```{function} loads(value, *, fmt=None)

        :param value: The input.
        ```

        <!-- sigdrift: ignore -->
        ```{function} only_positional(data)
        ```
        """
    )
    loads, positional = read(
        tmp_path, {"index.md": page},
        'extensions = ["myst_parser"]\nmyst_enable_extensions = ["fieldlist"]\n',
    )["index"]
    assert loads.ignored == frozenset({"value"})
    assert [(f.line, f.name) for f in loads.fields] == [(9, "value")]
    assert positional.ignored == frozenset({IGNORE_ALL})


def test_autodoc_signatures_are_skipped(tmp_path):
    page = "Sample\n======\n\n.. autofunction:: sample_pkg.loads\n"
    sigs = read(tmp_path, {"index.rst": page}, 'extensions = ["sphinx.ext.autodoc"]\n')["index"]
    assert sigs == []


def test_extension_reports_stale_param_fields(tmp_path):
    page = dedent(
        """\
        Sample
        ======

        .. module:: sample_pkg

        .. function:: loads(value, *, fmt=None)

           :param bytes data: The input.
        """
    )
    _, warnings = build(tmp_path, files={"index.rst": page})
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1, warnings
    assert "index.rst:8" in lines[0]
    assert "SD004 sample_pkg.loads: ':param data:' names no parameter; the real name is 'value'" in lines[0]


def test_included_file_is_reported_at_its_own_path(tmp_path):
    page = "Sample\n======\n\n.. module:: sample_pkg\n\n.. include:: part.inc\n"
    part = "\n.. function:: loads(data, *, fmt=None)\n"
    _, warnings = build(tmp_path, files={"index.rst": page, "part.inc": part})
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1, warnings
    assert "part.inc:2" in lines[0] and "SD001 sample_pkg.loads" in lines[0]


def test_source_reader_is_still_available(tmp_path):
    page = "Sample\n======\n\n.. module:: sample_pkg\n\n.. function:: loads(data, *, fmt=None)\n"
    _, warnings = build(tmp_path, 'sigdrift_reader = "source"\n', files={"index.rst": page})
    lines = [line for line in warnings.splitlines() if "SD0" in line]
    assert len(lines) == 1 and "index.rst:6" in lines[0], warnings


def test_no_typesetting_directives_are_still_read(tmp_path):
    # CPython documents aliases this way; Sphinx keeps no entry for them.
    page = dedent(
        """\
        Sample
        ======

        .. module:: sample_pkg

        .. function:: loads(data, *, fmt=None)
           :no-typesetting:
        """
    )
    sigs = read(tmp_path, {"index.rst": page})["index"]
    assert [(s.line, s.qualname, s.params) for s in sigs] == [(6, "loads", "data, *, fmt=None")]


def test_decorators_are_skipped_as_on_the_command_line(tmp_path):
    page = "Sample\n======\n\n.. module:: sample_pkg\n\n.. decorator:: loads(user_function)\n"
    assert read(tmp_path, {"index.rst": page})["index"] == []
    assert parse_rst(Path("index.rst"), page) == []


def test_myst_eval_rst_blocks_are_read(tmp_path):
    # MyST parses {eval-rst} into a separate document; nothing may be lost there.
    pytest.importorskip("myst_parser")
    page = dedent(
        """\
        # Sample

        ```{py:module} sample_pkg
        ```

        ```{eval-rst}
        .. function:: loads(value, *, fmt=None)

           :param value: The input.
        ```

        ```{function} only_positional(data)
        ```
        """
    )
    sigs = read(tmp_path, {"index.md": page}, 'extensions = ["myst_parser"]\n')["index"]
    assert [(s.line, s.qualname, s.params) for s in sigs] == [
        (7, "loads", "value, *, fmt=None"),
        (12, "only_positional", "data"),
    ]
    assert [f.name for f in sigs[0].fields] == ["value"]


TRICKY = dedent(
    """\
    Sample
    ======

    .. module:: pkg

    .. class:: C

       .. method:: C.own(a)
       .. method:: D.other(b)
       .. method:: build(spec)
          :staticmethod:

    .. method:: IMAP4.idle(c)

       .. method:: Idler.burst(d)

    .. class:: D2()

       Body.

    A paragraph after the class.

    1. First:

       .. function:: outside(a)

    - Usage::

          example(x)

      .. function:: real(a)

    .. note::
       .. function:: inside_note(a)

    .. class:: D3

       .. method:: bar(y)
       .. method:: lc(y)
          :module: other

    .. function:: élan(a)

    ..
       .. function:: commented(a)

    .. old entry:

       .. function:: also_commented(b)

    * - .. function:: in_cell(x)
      - .. function:: next_cell(y)

    .. function:: hookimpl()
       :decorator:
    """
)


def test_the_parsers_read_tricky_pages_as_sphinx_does(tmp_path):
    # The cases where the command line once read RST differently from Sphinx.
    key = lambda s: (s.directive, s.module, s.qualname, s.params)  # noqa: E731
    from_sphinx = read(tmp_path, {"index.rst": TRICKY})["index"]
    from_rst = parse_rst(Path("index.rst"), TRICKY)
    assert sorted(map(key, from_sphinx)) == sorted(map(key, from_rst))
    assert ("staticmethod", "pkg", "C.build", "spec") in map(key, from_sphinx)
