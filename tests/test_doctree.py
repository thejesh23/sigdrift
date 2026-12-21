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


def test_signatures_of_one_name_are_its_forms_as_in_the_rst_parser(tmp_path):
    page = dedent(
        """\
        Sample
        ======

        .. module:: sample_pkg

        .. function:: loads(value, *, fmt=None)
                      loads(value, *, fmt=None, strict=False)
                      only_positional(data, /)

        .. function:: loads(value, *, fmt=None, hook=None)
           :no-index:
        """
    )
    from_sphinx = read(tmp_path, {"index.rst": page})["index"]
    from_rst = parse_rst(Path("index.rst"), page)
    assert [(s.qualname, s.forms) for s in from_sphinx] == [(s.qualname, s.forms) for s in from_rst]
    assert [s.forms for s in from_sphinx] == [
        ("value, *, fmt=None", "value, *, fmt=None, strict=False"),
        ("value, *, fmt=None", "value, *, fmt=None, strict=False"),
        (),
        (),
    ]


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


def test_the_parsers_read_markup_under_text_as_sphinx_does(tmp_path):
    # The pages of tests/test_rst.py that say where markup is text, built
    # by the Sphinx installed here.
    from collections import Counter

    import test_rst as pages

    files = {"under_text.rst": pages.UNDER_TEXT, "quoted.rst": pages.QUOTED_LITERAL_BLOCKS}
    seen = read(tmp_path, {**files, "index.rst": "Index\n=====\n\n.. toctree::\n   :glob:\n\n   *\n"})

    def key(sig):
        return (sig.directive, sig.module, sig.qualname, sig.params, sig.ignored)

    for name, text in files.items():
        from_rst = parse_rst(Path(name), text)
        assert from_rst, name
        assert Counter(map(key, seen[name[:-4]])) == Counter(map(key, from_rst)), name


def test_the_parsers_read_myst_blocks_as_sphinx_does(tmp_path):
    # The pages of tests/test_myst.py that say where a fence is one, built
    # by the Sphinx and the MyST installed here.
    pytest.importorskip("myst_parser")
    from collections import Counter

    import test_myst as pages
    from sigdrift.myst import parse_myst

    names = ("BLOCK_QUOTES", "HTML_BLOCKS", "LIST_ITEMS", "FOOTNOTES_AND_FIELDS", "AFTER_TEXT", "FIRST_LINES",
             "FOOTNOTE_NAMES", "IGNORE_COMMENTS", "LINE_ENDS", "NAMES", "FIELDS", "HEADINGS")
    files = {f"{name.lower()}.md": getattr(pages, name) for name in names}
    files["index.rst"] = "Index\n=====\n\n.. toctree::\n   :glob:\n\n   *\n"
    conf = 'extensions = ["myst_parser"]\nmyst_enable_extensions = ["colon_fence", "fieldlist", "deflist"]\n'
    seen = read(tmp_path, files, conf)

    def key(sig):
        return (sig.directive, sig.module, sig.qualname, sig.params, tuple(f.name for f in sig.fields), sig.ignored)

    for name, text in files.items():
        if name.endswith(".md"):
            from_myst = parse_myst(Path(name), text)
            assert from_myst, name
            assert Counter(map(key, seen[name[:-3]])) == Counter(map(key, from_myst)), name


def test_the_extension_gives_the_lines_of_the_file_where_myst_counts_others(tmp_path):
    # Inside a directive with colons that starts with another one, and after a
    # form feed in a directive, MyST's line numbers are not the file's. The
    # extension is given MyST's: it has to find the line a directive is written
    # on, or it reports another line and takes the wrong line for the comment
    # above it. The pages say themselves what is right (tests/test_myst.py).
    pytest.importorskip("myst_parser")
    import test_myst as pages
    from sigdrift.myst import parse_myst

    files = {"nested.md": pages.NESTED_LINES, "line_ends.md": pages.LINES_AFTER_LINE_ENDS}
    conf = 'extensions = ["myst_parser"]\nmyst_enable_extensions = ["colon_fence", "fieldlist", "deflist"]\n'
    seen = read(tmp_path, {**files, "index.rst": "Index\n=====\n\n.. toctree::\n   :glob:\n\n   *\n"}, conf)

    def key(sig):
        return (sig.qualname, sig.line, sig.ignored, tuple((field.name, field.line) for field in sig.fields))

    for name, page in files.items():
        from_sphinx = seen[name[:-3]]
        pages.written_where_they_say(from_sphinx, page)
        # And all of it as the command line reads the page.
        assert [key(sig) for sig in from_sphinx] == [key(sig) for sig in parse_myst(Path(name), page)], name


def test_a_line_is_looked_for_just_above_the_one_sphinx_gives(tmp_path):
    from sigdrift.doctree import MAX_LINES_AHEAD, _opens, _written_at

    page = tmp_path / "page.md"
    page.write_text(":::{py:function} f(a)\n" + "text\n" * 12 + ":::{py:function} f(a, b)\n", encoding="utf-8")
    opens = _opens("f(a)")
    assert _written_at(str(page), 1, opens) == 1
    assert _written_at(str(page), 3, opens) == 1
    assert _written_at(str(page), 1 + MAX_LINES_AHEAD, opens) == 1
    # No further up than that: Sphinx's line stands.
    assert _written_at(str(page), 2 + MAX_LINES_AHEAD, opens) == 2 + MAX_LINES_AHEAD
    # Not at or above the line it has to be below, and not past the end of the file.
    assert _written_at(str(page), 3, opens, after=1) == 3
    assert _written_at(str(page), 40, opens) == 40
    # The whole signature, right after the directive's name.
    assert _written_at(str(page), 14, opens) == 14
    assert _written_at(str(page), 15, _opens("f(a, b)")) == 14
    assert _written_at(str(page), 15, _opens("b)")) == 15
    # A backslash that Sphinx dropped from the signature, or kept. (Another
    # file: the lines of one are read once for each time it was changed.)
    escaped = tmp_path / "escaped.md"
    escaped.write_text("```{py:function} g(\\*args)\n```\n", encoding="utf-8")
    assert _written_at(str(escaped), 2, _opens("g(*args)")) == 1
    assert _written_at(str(escaped), 2, _opens("g(\\*args)")) == 1


def test_the_extension_counts_the_lines_of_a_myst_page_as_myst_does(tmp_path):
    # A line separator is the end of a line to docutils, and text to MyST,
    # whose line numbers the extension is given: it finds the comment above
    # a directive only if it counts the lines of the file the same way.
    pytest.importorskip("myst_parser")
    page = "# Sample\n\nA separator\u2028here and a NEL\x85there.\n\n% sigdrift: ignore\n```{function} f(a)\n```\n"
    (sig,) = read(tmp_path, {"index.md": page}, 'extensions = ["myst_parser"]\n')["index"]
    assert (sig.line, sig.ignored) == (6, frozenset({IGNORE_ALL}))
