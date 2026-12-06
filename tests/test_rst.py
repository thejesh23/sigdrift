from pathlib import Path
from textwrap import dedent

from sigdrift.rst import iter_rst_files, parse_rst

DOC = dedent(
    """\
    Title
    =====

    .. module:: pkg

    .. function:: loads(data, *, fmt=None)
                  loads(data, fmt)

       Body text.

    .. function:: long(a, \\
                       b)

    .. function:: no_parens

    .. class:: Widget(size, colour="red")

       .. method:: resize(width, height)
          :no-index:

       .. versionadded:: 1.0

       .. py:staticmethod:: build(spec)

    .. method:: Other.go(x)

    .. data:: CONSTANT

    .. currentmodule:: None

    .. function:: open(file)
    """
)


def sigs():
    return parse_rst(Path("doc.rst"), DOC)


def test_finds_callable_directives_with_module():
    names = [(s.fullname, s.params) for s in sigs()]
    assert names == [
        ("pkg.loads", "data, *, fmt=None"),
        ("pkg.loads", "data, fmt"),
        ("pkg.long", "a,  b"),
        ("pkg.no_parens", None),
        ("pkg.Widget", 'size, colour="red"'),
        ("pkg.Widget.resize", "width, height"),
        ("pkg.Widget.build", "spec"),
        ("pkg.Other.go", "x"),
        ("open", "file"),
    ]


def test_line_numbers_point_at_each_signature():
    lines = {(s.fullname, s.params): s.line for s in sigs()}
    assert lines[("pkg.loads", "data, *, fmt=None")] == 6
    assert lines[("pkg.loads", "data, fmt")] == 7


def test_iter_rst_files_expands_folders(tmp_path):
    (tmp_path / "a.rst").write_text("")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.rst").write_text("")
    (tmp_path / "c.txt").write_text("")
    assert [p.name for p in iter_rst_files([tmp_path])] == ["a.rst", "b.rst"]
