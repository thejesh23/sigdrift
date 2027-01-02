from pathlib import Path
from textwrap import dedent

import pytest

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


IGNORED_DOC = dedent(
    """\
    .. module:: pkg

    .. sigdrift: ignore

    .. function:: all_ignored(a)

    .. sigdrift: ignore urlstring, parts
    .. function:: some_ignored(urlstring, parts, other)

    .. sigdrift: ignore
    Some paragraph in between cancels it.

    .. function:: not_ignored(a)

    .. function:: also_not_ignored(a)
    """
)


def test_ignore_comment_applies_to_next_directive_only():
    got = {s.qualname: s.ignored for s in parse_rst(Path("doc.rst"), IGNORED_DOC)}
    assert got == {
        "all_ignored": frozenset({"*"}),
        "some_ignored": frozenset({"urlstring", "parts"}),
        "not_ignored": frozenset(),
        "also_not_ignored": frozenset(),
    }


def test_literal_blocks_and_code_blocks_are_examples_not_directives():
    doc = dedent(
        """\
        .. module:: pkg

        Write it like this::

           .. function:: example_one(a)

        .. code-block:: rst

           .. function:: example_two(b)

        .. function:: real(c)

           Its body can have an example too::

              .. method:: example_three(d)

        .. function:: also_real(e)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), doc)] == ["real", "also_real"]


def test_automodule_and_autoclass_set_the_scope():
    doc = dedent(
        """\
        .. automodule:: pkg.sub

        .. autoclass:: Thing

           .. method:: go(x)

        .. currentmodule:: scrapy.http

        .. autoclass:: scrapy.Request

           .. method:: Request.copy()

        .. function:: top(y)
        """
    )
    assert [(s.fullname, s.params) for s in parse_rst(Path("x.rst"), doc)] == [
        ("pkg.sub.Thing.go", "x"),
        ("scrapy.Request.copy", ""),
        ("scrapy.http.top", "y"),
    ]


def test_fullname_follows_sphinx_for_dotted_names():
    from sigdrift.rst import DocSignature

    def full(module, qualname):
        return DocSignature(Path("x.rst"), 1, "class", module, qualname, None).fullname

    # Sphinx always prefixes the module, as CPython's objects.inv shows...
    assert full("logging", "logging.Formatter.__init__") == "logging.logging.Formatter.__init__"
    assert full("datetime", "datetime.now") == "datetime.datetime.now"
    assert full("pkg", "Cart.add") == "pkg.Cart.add"
    # ...unless an empty `:module:` option says the name is complete.
    assert full("", "asyncio.subprocess.Process") == "asyncio.subprocess.Process"
    assert full(None, "len") == "len"


def test_module_option_overrides_the_current_module():
    # As in CPython's ctypes and multiprocessing docs.
    doc = dedent(
        """\
        .. module:: ctypes

        .. function:: find_library(name)
           :module: ctypes.util

           Body.

        .. class:: SharedMemoryManager(address=None)
           :module: multiprocessing.managers

           .. method:: SharedMemory(size)

        .. function:: multiprocessing.Manager()
           :module:

        .. function:: CDLL(name)
        """
    )
    assert [(s.fullname, s.module) for s in parse_rst(Path("x.rst"), doc)] == [
        ("ctypes.util.find_library", "ctypes.util"),
        ("multiprocessing.managers.SharedMemoryManager", "multiprocessing.managers"),
        ("multiprocessing.managers.SharedMemoryManager.SharedMemory", "multiprocessing.managers"),
        ("multiprocessing.Manager", ""),
        ("ctypes.CDLL", "ctypes"),
    ]


def test_type_parameters_are_not_part_of_the_name():
    # As in CPython's io docs: `.. class:: Reader[T]`, with methods nested inside.
    doc = dedent(
        """\
        .. module:: io

        .. class:: Reader[T]

           .. method:: read(size, /)

        .. function:: first[T: (int, str)](items, default=None)
        """
    )
    assert [(s.fullname, s.params) for s in parse_rst(Path("x.rst"), doc)] == [
        ("io.Reader", None),
        ("io.Reader.read", "size, /"),
        ("io.first", "items, default=None"),
    ]


def test_methods_nest_under_the_last_class_name_like_sphinx():
    # `.. class:: Sequence` + `MutableSequence` on the next line, as in collections.abc.
    doc = ".. module:: collections.abc\n\n.. class:: Sequence\n           MutableSequence\n\n   .. method:: index(value)\n"
    assert [s.fullname for s in parse_rst(Path("x.rst"), doc)] == [
        "collections.abc.Sequence",
        "collections.abc.MutableSequence",
        "collections.abc.MutableSequence.index",
    ]


def test_param_fields_in_the_directive_body():
    text = """.. function:: f(a, b)

   Some text with :param fake: inside a paragraph.

   :param a: First.
   :param list of str b: Second.
   :type b: list
   :keyword c: Third.
   :param \\*args: Not a name.
   :raises ValueError: Not a parameter.
   :returns: Nothing.

   Example::

      :param inside_literal: Not a field.

   .. method:: nested(x)

      :param x: Belongs to nested.
"""
    outer, nested = parse_rst(Path("x.rst"), text)
    assert [(f.line, f.kind, f.name) for f in outer.fields] == [
        (5, "param", "a"),
        (6, "param", "b"),
        (7, "type", "b"),
        (8, "keyword", "c"),
    ]
    assert outer.overloads == ("a, b",)
    assert [f.name for f in nested.fields] == ["x"]


def test_param_fields_go_to_the_first_signature_of_a_directive():
    text = """.. function:: pack(value)
              pack(value, width)

   :param width: Only for the second form.
"""
    first, second = parse_rst(Path("x.rst"), text)
    assert [f.name for f in first.fields] == ["width"]
    assert first.overloads == ("value", "value, width")
    assert second.fields == ()


def test_directives_in_list_items_and_table_cells():
    # llvmlite writes `* .. function::`; CPython's math and ctypes docs put
    # directives in list-table cells.
    text = dedent(
        """\
        .. module:: pkg

        * .. function:: add_symbol(name, address)

             Register a symbol.

             :param name: The name.

        #. .. function:: numbered(x)

        .. list-table::

           * - .. function:: comb(n, k)
                  :no-typesetting:

             - Alias of :func:`math.integer.comb`.

           * - .. class:: Widget(size)

                  .. method:: resize(w, h)

        * Plain item text, not a directive: .. function:: nope(x)
        """
    )
    sigs = parse_rst(Path("x.rst"), text)
    assert [(s.line, s.module, s.qualname, s.params) for s in sigs] == [
        (3, "pkg", "add_symbol", "name, address"),
        (9, "pkg", "numbered", "x"),
        (13, "pkg", "comb", "n, k"),
        (18, "pkg", "Widget", "size"),
        (20, "pkg", "Widget.resize", "w, h"),
    ]
    assert [f.name for f in sigs[0].fields] == ["name"]


def test_list_item_after_a_class_is_not_inside_it():
    # llvmlite: an unindented bullet after `.. class::` is outside the class.
    text = dedent(
        """\
        .. module:: pkg

        .. class:: Ref

        * .. function:: create(x)

        .. class:: Other

           * .. method:: inside(y)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["Ref", "create", "Other", "Other.inside"]


def test_space_before_the_double_colon():
    # pyopencl writes `.. class :: vec`; docutils allows one space there.
    text = ".. module:: pkg\n\n.. class :: vec\n\n.. function ::  run(x)\n"
    assert [(s.qualname, s.params) for s in parse_rst(Path("x.rst"), text)] == [("vec", None), ("run", "x")]


def test_directive_text_in_another_directives_arguments_is_not_read():
    # Sphinx's own docs: the second line continues `.. rst:directive::`.
    text = dedent(
        """\
        .. rst:directive:: .. py:function:: name(parameters)
                           .. py:function:: name[type parameters](parameters)

           Describes a module-level function.

        .. function:: real(x)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real"]


def test_signature_lines_must_be_indented_past_the_directive():
    text = dedent(
        """\
        .. list-table::

           * - .. function:: a(x)
             - .. function:: b(y)
        """
    )
    sigs = parse_rst(Path("x.rst"), text)
    assert [(s.line, s.qualname, s.params) for s in sigs] == [(3, "a", "x"), (4, "b", "y")]


def test_decorator_option_is_skipped_like_the_decorator_directive():
    # pytest and trio: `.. function:: hookimpl` + `:decorator:` renders "@hookimpl".
    text = ".. function:: hookimpl()\n   :decorator:\n\n.. function:: plain(x)\n"
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["plain"]


def test_comment_blocks_are_not_read():
    # Sphinx renders nothing inside a comment, directives included.
    text = dedent(
        """\
        .. module:: pkg

        ..
           .. function:: commented(a)

        .. old entry, kept for reference:

           .. function:: also_commented(b)

        .. _target:

        .. function:: real(c)

        ..

           .. function:: after_an_empty_comment(d)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real", "after_an_empty_comment"]


def test_tab_indented_methods_stay_in_their_class():
    text = ".. module:: pkg\n\n.. note::\n\n   .. class:: K\n\n\t.. method:: meth(e)\n"
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["K", "K.meth"]


def test_escaped_backslash_default_keeps_the_signature():
    sigs = parse_rst(Path("x.rst"), ".. function:: esc(sep='\\\\', wrong=1)\n")
    assert [(s.qualname, s.params) for s in sigs] == [("esc", "sep='\\\\', wrong=1")]


def test_dotted_names_inside_a_class_follow_sphinx():
    # Sphinx: a prefix starting with the class is complete; any other is put under it.
    text = dedent(
        """\
        .. module:: pkg

        .. class:: C

           .. method:: C.own(a)
           .. method:: D.other(b)

        .. method:: IMAP4.idle(c)

           .. method:: Idler.burst(d)
        """
    )
    names = [s.qualname for s in parse_rst(Path("x.rst"), text)]
    assert names == ["C", "C.own", "C.D.other", "IMAP4.idle", "IMAP4.Idler.burst"]


def test_dedented_text_ends_a_class():
    text = dedent(
        """\
        .. module:: pkg

        .. class:: D()

           Body.

        A paragraph after the class.

        1. First:

           .. function:: outside(a)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["D", "outside"]


def test_literal_block_in_a_list_item_ends_at_the_items_text():
    text = dedent(
        """\
        - Usage::

              example(x)

          .. function:: real(a)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real"]


def test_directive_right_after_a_directive_without_arguments_is_content():
    text = ".. note::\n   .. function:: inside_note(a)\n"
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["inside_note"]


def test_options_belong_to_their_own_directive():
    text = dedent(
        """\
        .. module:: pkg

        .. class:: D

           .. method:: bar(y)
           .. method:: lc(y)
              :module: other
        """
    )
    sigs = parse_rst(Path("x.rst"), text)
    assert [(s.module, s.qualname) for s in sigs] == [("pkg", "D"), ("pkg", "D.bar"), ("other", "D.lc")]


def test_non_ascii_names_and_byte_order_mark():
    sigs = parse_rst(Path("x.rst"), "\ufeff.. module:: pkg\n\n.. function:: élan(a)\n")
    assert [(s.module, s.qualname) for s in sigs] == [("pkg", "élan")]


def test_ignore_comment_may_give_a_reason():
    text = ".. sigdrift: ignore data -- legacy name, kept\n.. function:: loads(data, legacy)\n"
    (sig,) = parse_rst(Path("x.rst"), text)
    assert sig.ignored == frozenset({"data"})


def test_staticmethod_option_is_a_staticmethod():
    text = ".. class:: K\n\n   .. method:: build(spec)\n      :staticmethod:\n"
    assert [s.directive for s in parse_rst(Path("x.rst"), text)] == ["class", "staticmethod"]


def test_currentmodule_inside_a_class_keeps_the_class(tmp_path):
    path = tmp_path / "a.rst"
    path.write_text(".. class:: C\n\n   .. currentmodule:: m2\n\n   .. method:: meth(val)\n")
    assert [s.fullname for s in parse_rst(path)] == ["C", "m2.C.meth"]


def test_module_option_of_a_function_applies_to_its_content(tmp_path):
    """Sphinx pushes `:module:` for the directive's content, whatever it is."""
    path = tmp_path / "a.rst"
    path.write_text(
        ".. module:: json\n\n.. function:: dumps(obj)\n   :module: pickle\n\n"
        "   .. function:: loads(data)\n\n.. function:: after(x)\n"
    )
    assert [s.fullname for s in parse_rst(path)] == ["pickle.dumps", "pickle.loads", "json.after"]


def test_a_literal_block_opened_on_a_directive_line(tmp_path):
    """`.. note:: Write::` opens a literal block like a paragraph does; checked
    against Sphinx: aaa, ccc and ddd are example text, bbb and eee are real."""
    path = tmp_path / "a.rst"
    path.write_text(
        dedent(
            """\
            .. note:: To document a function, write::

                  .. function:: aaa(text)

            .. note:: No literal block follows, write::

               More note text.

                  .. function:: bbb(text)

            .. note:: Quoted, write::

               .. function:: ccc(text)

            .. note::
               On the next line, write::

                  .. function:: ddd(text)

               .. function:: eee(text)
            """
        )
    )
    assert [s.qualname for s in parse_rst(path)] == ["bbb", "eee"]


def test_a_param_field_without_a_name_is_not_a_field():
    from sigdrift.rst import parse_field

    # ":param  : text" (two spaces, no name) used to raise IndexError.
    assert parse_field(":param  : text") is None
    assert parse_field(":type \t:") is None
    assert parse_field(":param  kwargs: Passed on.") == ("param", "kwargs")
    assert parse_field(":param int  count : How many.") == ("param", "count")
    text = ".. function:: f(a)\n\n   :param  : the first\n\n   :param a: the second\n"
    (sig,) = parse_rst(Path("x.rst"), text)
    assert [f.name for f in sig.fields] == ["a"]


def test_long_runs_of_spaces_are_read_in_linear_time():
    import time

    from sigdrift import doctree, myst
    from sigdrift.rst import parse_field

    # Each of these took time cubic in the length of the run: 1,600 spaces
    # took seconds, 20,000 would take hours. Now it is microseconds.
    spaces = " " * 20_000
    start = time.perf_counter()
    assert parse_field(":param" + spaces + "x") is None
    assert parse_field(":param x" + spaces + "y") is None
    assert myst._IGNORE.match("% sigdrift: ignore" + spaces + "x")
    assert doctree._IGNORE.match(".. sigdrift: ignore" + spaces + "x")
    assert time.perf_counter() - start < 2


def test_only_line_endings_count_as_lines():
    from sigdrift.rst import source_lines

    assert source_lines("a\r\nb\rc\n\nd") == ["a", "b", "c", "", "d"]
    assert source_lines("") == [] and source_lines("\n") == [""]
    # A form feed, a Unicode line separator and a NEL are not line endings:
    # the directive is on line 7, as an editor and GitHub count it.
    text = "Title\n=====\n\n\x0c\nA separator\u2028here and a NEL\x85there.\n\n.. function:: f(a)\n"
    (sig,) = parse_rst(Path("x.rst"), text)
    assert (sig.line, sig.qualname) == (7, "f")


def test_a_doctest_block_is_a_session_not_directives():
    text = dedent(
        """\
        >>> print(render(page))
        .. function:: shown(a)

        .. function:: real(a)

        Text
        >>> not_a_doctest()

        .. note::
           >>> in_a_note()
           .. function:: also_shown(b)

        - item text
          >>> part_of_the_paragraph()

            >>> indented()
            .. function:: shown_too(c)
        .. function:: after_the_dedent(d)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real", "after_the_dedent"]


def test_footnote_and_citation_bodies_are_content():
    text = dedent(
        """\
        .. [1] A footnote.

           .. function:: in_footnote(a)

        .. [#named] Another.

           .. function:: in_named_footnote(a)

        .. [CIT2002] A citation.

           .. function:: in_citation(a)

        .. [2] Example::

              .. function:: literal_after_footnote(a)

        .. A comment.

           .. function:: in_comment(a)
        """
    )
    names = [s.qualname for s in parse_rst(Path("x.rst"), text)]
    assert names == ["in_footnote", "in_named_footnote", "in_citation"]


def test_line_block_directive_holds_lines_not_directives():
    text = ".. line-block::\n\n   .. function:: shown(a)\n\n.. function:: real(a)\n"
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real"]


def test_module_option_of_an_attribute_applies_to_its_content():
    # `.. attribute::` documents nothing to call, but Sphinx applies its
    # `:module:` option to the directives nested in it, as for a function.
    text = dedent(
        """\
        .. module:: pkg

        .. class:: Widget(size)

           .. attribute:: colour
              :module: other

              .. method:: paint(shade)

           .. data:: LIMIT
              :module:

              .. function:: bare(a)

           .. method:: resize(w)

        .. property:: Widget.area
           :module: third

           .. function:: under_a_property(b)
        """
    )
    found = [(s.module, s.qualname) for s in parse_rst(Path("x.rst"), text)]
    assert found == [
        ("pkg", "Widget"), ("other", "Widget.paint"), ("", "Widget.bare"), ("pkg", "Widget.resize"),
        ("third", "Widget.under_a_property"),  # under the name's prefix too
    ]


def test_dotted_name_of_an_attribute_applies_to_its_content():
    # Sphinx puts what is nested in `.. attribute:: Widget.colour` under
    # Widget, as it does in `.. method:: Widget.resize`. Checked against
    # Sphinx 9.2 and 7.3 (`.. type::` is new in 7.4).
    text = dedent(
        """\
        .. module:: pkg

        .. attribute:: Widget.colour

           .. method:: paint(shade)

        .. class:: Gadget(size)

           .. attribute:: Inner.colour

              .. method:: tint(shade)

           .. attribute:: Gadget.size

              .. method:: grow(by)

           .. method:: resize(w)

        .. data:: Limits.MAX

           .. note::

              * .. function:: in_a_list_in_a_note(z)

        .. decorator:: Registry.register(name)

           .. function:: under_a_decorator(b)

        .. type:: Alias.Name

           .. function:: under_a_type(b)

        .. data:: Outer.CONST

           .. class:: Nested(b)

              .. method:: run(c)

        .. data:: X.LIMIT = 3

           .. function:: under_a_name_that_is_not_one(b)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "Widget.paint",
        "Gadget", "Inner.tint", "Gadget.grow", "Gadget.resize",
        "Limits.in_a_list_in_a_note",
        "Registry.under_a_decorator",
        "Alias.under_a_type",
        "Outer.Nested", "Outer.Nested.run",
        "under_a_name_that_is_not_one",
    ]


def test_content_nests_under_the_last_new_name():
    # Sphinx keeps each name of a directive once, and nests the content
    # under the last of them: a signature written again is not a new name.
    text = dedent(
        """\
        .. class:: Foo(a)
                   Bar(b)
                   Foo(a, b)

           .. method:: which(c)

        .. function:: Outer.f1(a)
                      g1(b)
                      Outer.f1(a, b)

           .. function:: after_a_repeat(c)

        .. class:: C(a)

           .. method:: C.m(a)
                       X.n(b)
                       m(c)

              .. function:: same_name_without_the_class(d)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "Foo", "Bar", "Foo", "Bar.which",
        "Outer.f1", "g1", "Outer.f1", "after_a_repeat",
        "C", "C.m", "C.X.n", "C.m", "C.same_name_without_the_class",
    ]


def test_none_is_no_module_only_after_currentmodule():
    # `.. currentmodule:: None` means no module. Anywhere else Sphinx takes
    # "None" as a module's name, which no import will find.
    text = dedent(
        """\
        .. module:: None

        .. function:: a(x)

        .. currentmodule:: None

        .. function:: b(x)

        .. function:: c(x)
           :module: None

           .. function:: d(x)
        """
    )
    found = [(s.module, s.qualname) for s in parse_rst(Path("x.rst"), text)]
    assert found == [("None", "a"), (None, "b"), ("None", "c"), ("None", "d")]


def test_decorator_option_still_applies_to_its_content():
    # Not checked itself, but with sphinxcontrib-trio its name and options
    # apply to what is nested in it, as those of `.. decorator::` do.
    text = dedent(
        """\
        .. module:: pkg

        .. function:: Registry.deco(arg)
           :decorator:
           :module: other

           .. function:: inner(b)

        .. function:: after(x)
        """
    )
    found = [(s.module, s.qualname) for s in parse_rst(Path("x.rst"), text)]
    assert found == [("other", "Registry.inner"), ("pkg", "after")]


def test_a_dotted_names_prefix_lasts_until_a_nested_directive_ends():
    # Sphinx puts what is nested in `.. method:: Pre.fix` under Pre, but only
    # until the first directive nested there ends: after that, names go
    # under the class around them, or under none. Checked against Sphinx
    # 9.2 and 7.3.
    text = dedent(
        """\
        .. class:: Outer(a)

           .. method:: Other.one(b)

              .. method:: first(c)

              .. method:: second(d)

           .. method:: after_dotted(e)

        .. method:: Pre.fix(a)

           .. note::

              .. function:: in_a_note(b)

           .. function:: after_the_note(c)

        .. method:: Pre.two(a)

           .. function:: child(b)

              .. function:: grandchild_one(c)

              .. function:: grandchild_two(d)

           .. function:: second_child(e)

        .. attribute:: Pre.attr

           .. attribute:: inner_attr

           .. function:: after_an_attribute(b)

        .. method:: Pre.cls(a)

           .. class:: In(b)

              .. method:: m1(c)

              .. method:: m2(d)

           .. method:: after_the_class(e)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "Outer", "Outer.Other.one", "Other.first", "Outer.second", "Outer.after_dotted",
        "Pre.fix", "Pre.in_a_note", "after_the_note",
        "Pre.two", "Pre.child", "Pre.grandchild_one", "grandchild_two", "second_child",
        "after_an_attribute",
        "Pre.cls", "Pre.In", "Pre.In.m1", "Pre.In.m2", "after_the_class",
    ]


def test_a_class_with_no_readable_name_ends_the_class_around_it():
    # What Sphinx does: when a class directive ends it takes a class off its
    # list, whether or not the directive put one there.
    text = dedent(
        """\
        .. class:: Outer(a)

           .. class:: (bad)

              .. method:: under_bad(f)

           .. method:: after_bad(g)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["Outer", "Outer.under_bad", "after_bad"]


def test_a_module_set_under_a_module_option_is_undone_when_the_directive_ends():
    # A `:module:` option replaces the module for the directive's content,
    # and Sphinx puts the old one back afterwards, whatever was set in
    # between. A module set in a directive without the option stays.
    text = dedent(
        """\
        .. module:: base

        .. function:: outer(a)
           :module: opt

           .. function:: before(b)

           .. currentmodule:: inner

           .. function:: after(c)

        .. function:: after_outer(d)

        .. function:: plain(a)

           .. currentmodule:: kept

        .. function:: after_plain(d)

        .. class:: K(a)
           :module: kmod

           .. method:: m1(b)

           .. module:: inside_k

           .. method:: m2(c)

           .. function:: nested(d)
              :module: deeper

              .. currentmodule:: deepest

              .. function:: in_nested(e)

           .. method:: m3(f)

        .. function:: after_k(g)

        .. function:: empty_option(a)
           :module:

           .. function:: under_empty(b)

           .. currentmodule:: set_inside

           .. function:: after_set_inside(c)

        .. function:: at_the_end(h)

        .. currentmodule:: None

        .. function:: no_module(a)
           :module: tmp

           .. function:: under_tmp(b)

        .. function:: none_again(c)
        """
    )
    found = [(s.module, s.qualname) for s in parse_rst(Path("x.rst"), text)]
    assert found == [
        ("opt", "outer"), ("opt", "before"), ("inner", "after"), ("base", "after_outer"),
        ("base", "plain"), ("kept", "after_plain"),
        ("kmod", "K"), ("kmod", "K.m1"), ("inside_k", "K.m2"), ("deeper", "K.nested"),
        ("deepest", "K.in_nested"), ("inside_k", "K.m3"), ("kept", "after_k"),
        ("", "empty_option"), ("", "under_empty"), ("set_inside", "after_set_inside"), ("kept", "at_the_end"),
        ("tmp", "no_module"), ("tmp", "under_tmp"), (None, "none_again"),
    ]


def test_directives_in_csv_table_cells_are_read():
    # docutils parses every cell of a `csv-table` as a small page of its
    # own: the `:header:` option's first, then the rows'. Each signature is
    # reported on the line it is written on. Checked against Sphinx.
    text = dedent(
        """\
        .. module:: pkg

        .. csv-table:: Plain

           .. function:: plain_cell(a), text

        .. csv-table:: Quoted
           :header: ".. function:: in_the_header(a)", "Text"

           ".. function:: quoted_cell(a, b)", "text"
           plain, ".. class:: InSecondCell(x)"

        .. csv-table:: On several lines

           ".. function:: several_lines(a, b)

              Body of the cell.

              .. function:: nested_in_the_cell(c)", "other", ".. function:: after_it(d)"

        .. csv-table:: Its own delimiter and quote
           :delim: ;
           :quote: '

           '.. function:: semicolons(a; b)'; .. function:: second(a, b)

        .. csv-table:: Escapes
           :escape: \\

           ".. function:: escaped(a, b=\\"x\\")", text

        .. csv-table:: Doubled quotes, and spaces kept
           :keepspace:

           ".. function:: doubled(a, b=""x"")",   .. function:: after_spaces(a)

        .. function:: after_the_tables(x)
        """
    )
    found = [(s.line, s.fullname, s.params) for s in parse_rst(Path("x.rst"), text)]
    assert found == [
        (5, "pkg.plain_cell", "a"),
        (8, "pkg.in_the_header", "a"),
        (10, "pkg.quoted_cell", "a, b"),
        (11, "pkg.InSecondCell", "x"),
        (15, "pkg.several_lines", "a, b"),
        (19, "pkg.nested_in_the_cell", "c"),
        (19, "pkg.after_it", "d"),
        (25, "pkg.semicolons", "a; b"),
        (25, "pkg.second", "a, b"),
        (30, "pkg.escaped", 'a, b="x"'),
        (35, "pkg.doubled", 'a, b="x"'),
        (35, "pkg.after_spaces", "a"),
        (37, "pkg.after_the_tables", "x"),
    ]


def test_a_csv_table_cell_is_read_where_the_page_is():
    # In a class, a cell's names are the class's; and what a cell opens, a
    # class or a dotted name's prefix, ends with the cell.
    text = dedent(
        """\
        .. class:: Holder(a)

           .. csv-table:: In a class

              .. method:: in_a_cell(a), text

           .. method:: after_the_table(b)

        .. function:: Outer.dotted(a)

           .. csv-table:: Under a dotted name

              .. function:: first_cell(a), .. function:: second_cell(b)

        .. csv-table:: A class in a cell

           ".. class:: InCell(a)

              .. method:: of_it(b)", ".. method:: next_cell(c)"
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "Holder", "Holder.in_a_cell", "Holder.after_the_table",
        "Outer.dotted", "Outer.first_cell", "second_cell",
        "InCell", "InCell.of_it", "next_cell",
    ]


def test_a_csv_table_sphinx_cannot_show_has_no_cells():
    # No rows of its own (no blank line before them, or they come from a
    # file), or rows that are not CSV: Sphinx shows no table.
    text = dedent(
        """\
        .. csv-table:: No blank line
           .. function:: no_blank_line(a)

        .. csv-table:: Not CSV

           ".. function:: unterminated(a), text

        .. csv-table:: From a file
           :file: rows.csv

           .. function:: with_a_file(a)

        .. csv-table:: Two characters
           :delim: ab

           .. function:: bad_delimiter(a)

        .. function:: real(x)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == ["real"]


def test_directives_in_grid_table_cells_are_read():
    # docutils parses every cell of a grid table as a small page of its
    # own: a class in a cell holds its methods, a cell may span columns or
    # rows, and a header row is a row like any other. Checked against
    # Sphinx 9.2 and 7.3.
    text = dedent(
        """\
        .. module:: pkg

        +------------------------------+---------------------+
        | .. function:: in_a_cell(a)   | text                |
        +------------------------------+---------------------+
        | text                         | .. class:: InCell(b)|
        |                              |                     |
        |                              |    .. method:: m(c) |
        +------------------------------+---------------------+

        +---------------------------+----------------------------+
        | Header                    | .. function:: in_head(a)   |
        +===========================+============================+
        | .. function:: spans(a, b)                              |
        +---------------------------+----------------------------+
        | .. function:: tall(a)     | .. function:: right_top(b) |
        |                           +----------------------------+
        |    Body of tall.          | .. function:: right_low(c) |
        +---------------------------+----------------------------+

        .. function:: after_the_tables(x)
        """
    )
    found = [(s.line, s.fullname, s.params) for s in parse_rst(Path("x.rst"), text)]
    assert found == [
        (4, "pkg.in_a_cell", "a"),
        (6, "pkg.InCell", "b"),
        (8, "pkg.InCell.m", "c"),
        (12, "pkg.in_head", "a"),
        (14, "pkg.spans", "a, b"),
        (16, "pkg.tall", "a"),
        (16, "pkg.right_top", "b"),
        (18, "pkg.right_low", "c"),
        (21, "pkg.after_the_tables", "x"),
    ]


def test_directives_in_simple_table_cells_are_read():
    # In a simple table a row starts where the first column has text, so a
    # directive in the first column cannot have a body: the line under it
    # is the next row. Text may run past the end of the last column, and a
    # line of dashes makes the row above it span columns.
    text = dedent(
        """\
        .. module:: pkg

        ==============================  =============================
        Header                          .. function:: in_the_head(a)
        ==============================  =============================
        .. function:: first_column(a)   .. class:: SimpleCls(b)

           A new row, not a body.          .. method:: not_in_the_class(c)
        text                            .. function:: past_the_end_of_the_last_column(d)

                                        .. function:: same_row_after_a_blank_line(e)
        ------------------------------  -----------------------------
        .. function:: spans_both_columns(a, b)
        -------------------------------------------------------------
        .. function:: last_row(f)       text
        ==============================  =============================

        .. function:: after_the_table(x)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "in_the_head",
        "first_column", "SimpleCls", "not_in_the_class",
        "past_the_end_of_the_last_column", "same_row_after_a_blank_line",
        "spans_both_columns",
        "last_row",
        "after_the_table",
    ]


def test_a_table_is_read_where_the_page_is():
    # In a class, a cell's names are the class's. A table can sit in a list
    # item, in a directive, in a block quote and in another table's cell,
    # and it can start a list item, as in a `list-table`.
    text = dedent(
        """\
        .. class:: Holder(a)

           +-------------------------------+--------+
           | .. method:: in_a_cell(a)      | text   |
           +-------------------------------+--------+

           ==============================  =====
           .. method:: in_a_simple_one(a)  text
           ==============================  =====

           .. method:: after_the_tables(b)

        .. function:: Outer.dotted(a)

           +------------------------------+-------------------------------+
           | .. function:: first_cell(a)  | .. function:: second_cell(b)  |
           +------------------------------+-------------------------------+

        * Item:

          +------------------------------+
          | .. function:: in_a_list(a)   |
          +------------------------------+

        .. table:: A title
           :widths: auto

           +---------------------------------------+
           | .. function:: in_a_table_directive(a) |
           +---------------------------------------+

        .. note::
           +-------------------------------------+
           | +---------------------------------+ |
           | | .. function:: in_a_nested_one(a)| |
           | +---------------------------------+ |
           +-------------------------------------+

            +-----------------------------------+
            | .. function:: in_a_block_quote(a) |
            +-----------------------------------+

        .. list-table::

           * - +---------------------------------------+
               | .. function:: starts_a_list_item(a)   |
               +---------------------------------------+
             - =====  ==================================
               text   .. function:: simple_in_a_list(b)
               =====  ==================================

        +----------------------------------------+
        | * .. function:: after_a_marker(a)      |
        +----------------------------------------+
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "Holder", "Holder.in_a_cell", "Holder.in_a_simple_one", "Holder.after_the_tables",
        "Outer.dotted", "Outer.first_cell", "second_cell",
        "in_a_list",
        "in_a_table_directive",
        "in_a_nested_one",
        "in_a_block_quote",
        "starts_a_list_item", "simple_in_a_list",
        "after_a_marker",
    ]


def test_a_table_docutils_rejects_has_no_cells():
    # A border that goes on a paragraph is text. A grid table with a ragged
    # right edge or no bottom border is shown as text. A simple table with
    # no bottom border takes the rest of the block it is in with it.
    text = dedent(
        """\
        Paragraph right above, with no blank line.
        +----------------------------+
        | .. function:: no_blank(a)  |
        +----------------------------+

        +----------------------------+
        | .. function:: ragged(a)  |
        +----------------------------+

        +-----------------------------+
        | .. function:: no_bottom(a)  |

        +--------------------------------+
        | .. function:: text_below(a)    |
        +--------------------------------+
        Text right below is fine.

        .. note::

           =====  =====
           never closed

           .. function:: gone_with_the_table(a)

        .. function:: after_the_note(b)

        =====  =====================================
        a      b
        =====  ==============
        .. function:: after_a_border_of_another_length(c)

        =====  =====================================
        x    y .. function:: text_between_columns(d)
        =====  =====================================

        =====  =====
        never closed, at the top level

        .. function:: gone_to_the_end_of_the_page(a)
        """
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "text_below", "after_the_note", "after_a_border_of_another_length",
    ]


def test_wide_and_combining_characters_in_a_table():
    # A table is cut by columns. A wide character (here three of them)
    # takes two, and a combining one (the accent on the e) takes none.
    wide = chr(0x65E5) + chr(0x672C) + chr(0x8A9E)
    accented = "e" + chr(0x301) + "a"
    text = (
        "+------------+----------------------------------+\n"
        f"| {wide}     | .. function:: after_wide(a)      |\n"
        "+------------+----------------------------------+\n"
        f"| {accented}         | .. function:: after_combining(b) |\n"
        "+------------+----------------------------------+\n"
        "\n"
        "==========  ================================\n"
        f"{wide}      .. function:: simple_after_wide(c)\n"
        f"{accented}          .. function:: simple_after_combining(d)\n"
        "==========  ================================\n"
    )
    assert [s.qualname for s in parse_rst(Path("x.rst"), text)] == [
        "after_wide", "after_combining", "simple_after_wide", "simple_after_combining",
    ]



def test_directive_names_in_any_case():
    # docutils looks a directive up by its name in lower case, so Sphinx
    # reads these (checked with Sphinx 9.2 and 7.3).
    text = dedent(
        """\
        .. Module:: pkg

        .. Function:: capital_name(a)

        .. PY:function:: capital_domain(a)

        .. CLASS:: Loud(a)

           .. Method:: run(b)
        """
    )
    sigs = parse_rst(Path("x.rst"), text)
    assert [(s.directive, s.module, s.qualname) for s in sigs] == [
        ("function", "pkg", "capital_name"),
        ("function", "pkg", "capital_domain"),
        ("class", "pkg", "Loud"),
        ("method", "pkg", "Loud.run"),
    ]


# ---------------------------------------------------------------------------
# Where markup is text. Both pages were built with Sphinx 9.2 and 7.3 first:
# what is expected here is what Sphinx read.
def names(text):
    out = []
    for sig in parse_rst(Path("x.rst"), text):
        name = f"{sig.module}.{sig.qualname}" if sig.module else sig.qualname
        out.append(name + (" !" + ",".join(sorted(sig.ignored)) if sig.ignored else ""))
    return out


UNDER_TEXT = """\
Paragraphs
==========

Some text
.. function:: right_after_text(a)

Some text::
.. function:: right_after_text_with_colons(a)

- item text
  .. function:: right_after_item_text(a)

- item text

  more text
  .. function:: right_after_second_paragraph_in_item(a)

.. note::
   Text.
   .. function:: right_after_text_in_note(a)

.. note:: Text.
   .. function:: right_after_first_line_of_note(a)

:field: text
   .. function:: right_after_field_text(a)

term
   definition text
   .. function:: right_after_definition_text(a)

| line block
.. function:: right_after_line_block(a)

Title of nothing
----------------
.. function:: right_after_title(a)

.. function:: a_directive(a)
.. function:: right_after_a_directive(a)

.. comment
.. function:: right_after_a_comment(a)

.. _target:
.. function:: right_after_a_target(a)

* item
.. function:: right_after_a_list_item(a)

.. function:: last(a)

Chains
------

Text
.. function:: chain_one(a)
.. function:: chain_two(a)

.. function:: real_after_chain(a)

Text
* .. function:: bullet_right_after_text(a)

Text
1. .. function:: number_right_after_text(a)

=====  =====
a      b
=====  =====
.. function:: right_after_simple_table(a)

+---+---+
| a | b |
+---+---+
.. function:: right_after_grid_table(a)

a. item text
   .. function:: right_after_lettered_item_text(a)

1. item text
   .. function:: right_after_numbered_item_text(a)

:field: text
.. function:: at_field_level_after_field(a)

| line of a line block
  .. function:: continuation_of_line_block_line(a)

-a  option text
    .. function:: under_option_text(a)

Text ending in colons::
.. function:: paragraph_then_literal::

   .. function:: in_literal_after_continued_paragraph(a)

.. function:: real_after_literal(a)

.. class:: K(a)

   Text in K.
   .. method:: right_after_text_in_class(a)

   .. method:: real_method(a)

Text
.. sigdrift: ignore

.. function:: comment_was_text_so_not_ignored(a)

>>> doctest
.. function:: right_after_doctest_line(a)

Text
    .. function:: indented_under_text(a)

.. function:: very_last(a)

1. first item
.. function:: under_the_number_of_an_item(a)

1. first item
2. .. function:: second_item_of_a_list(a)

* bullet item
.. function:: under_a_bullet_marker(a)

(a) lettered in parens
    .. function:: right_after_parens_item_text(a)

A. Einstein was here
.. function:: under_a_capital_letter(a)

.. function:: the_end(a)
"""


def test_markup_right_under_a_line_of_text_is_more_text():
    # A directive, a comment and a list need a blank line before them, or a
    # line above that ends with itself: another directive, a comment, a
    # target, a title's underline, a field, a table. Under a line of a
    # paragraph they are more of the paragraph, and so is the line after.
    assert names(UNDER_TEXT) == [
        "right_after_line_block", "right_after_title", "a_directive", "right_after_a_directive",
        "right_after_a_comment", "right_after_a_target", "right_after_a_list_item", "last", "real_after_chain",
        "right_after_simple_table", "right_after_grid_table", "at_field_level_after_field",
        "real_after_literal", "K", "K.real_method", "comment_was_text_so_not_ignored !*",
        "indented_under_text", "very_last", "second_item_of_a_list", "under_a_bullet_marker", "the_end",
    ]


QUOTED_LITERAL_BLOCKS = """\
Quoted literal blocks
=====================

Example::

.. function:: fake_quoted(a)

.. function:: real_after_blank(a)

Another::

> quoted
> .. function:: fake_in_angle_quotes(a)

Two lines with the same quote::

.. function:: fake_first(a)
.. function:: fake_second(a)

.. function:: real_after_two(a)

Text::
.. function:: paragraph_goes_on(a)

- Example in a list item::

  .. function:: fake_in_item(a)

  .. function:: real_in_item(a)

Indented one first::

   literal

.. function:: real_after_indented_literal(a)

::

.. function:: fake_after_lone_colons(a)

Mixed quotes::

> quoted
.. function:: after_another_quote(a)

Not a quote::

text first

.. function:: real_after_text(a)

.. note::

   In a note::

   .. function:: fake_in_note(a)

   .. function:: real_in_note(a)

Colons and a dedent
   Definition::

.. function:: real_after_dedent(a)

.. function:: last(a)
"""


def test_quoted_literal_blocks_are_not_read():
    # After "::" and a blank line, lines that are not indented and all start
    # with the same punctuation are literal text: `> text`, and a directive,
    # which is quoted with its own dots.
    assert names(QUOTED_LITERAL_BLOCKS) == [
        "real_after_blank", "real_after_two", "real_in_item", "real_after_indented_literal", "after_another_quote", "real_after_text",
        "real_in_note", "real_after_dedent", "last",
    ]


def test_signatures_of_one_name_in_one_directive_are_its_forms():
    text = dedent(
        """\
        .. module:: pkg

        .. function:: send(out, count)
                      send(out, count, headers=())
                      receive(source)
                      send

        .. function:: send(out, count, flags=0)
           :no-index:

        .. class:: Box(size)

           .. method:: Box.fill(item)
                       fill(item, times)
        """
    )
    sigs = parse_rst(Path("doc.rst"), text)
    assert [(s.line, s.qualname, s.forms) for s in sigs] == [
        (3, "send", ("out, count", "out, count, headers=()", None)),
        (4, "send", ("out, count", "out, count, headers=()", None)),
        (5, "receive", ()),
        (6, "send", ("out, count", "out, count, headers=()", None)),
        # Another directive is another description, not a form of the first.
        (8, "send", ()),
        (11, "Box", ()),
        # Written with and without the class: the same method.
        (13, "Box.fill", ("item", "item, times")),
        (14, "Box.fill", ("item", "item, times")),
    ]


def test_forms_are_kept_when_the_directive_has_fields():
    text = dedent(
        """\
        .. function:: send(out, count)
                      send(out, count, headers=())

           :param headers: Only on some platforms.
        """
    )
    first, second = parse_rst(Path("doc.rst"), text)
    assert first.forms == second.forms == ("out, count", "out, count, headers=()")
    assert [f.name for f in first.fields] == ["headers"] and first.overloads == first.forms


@pytest.mark.parametrize(
    ("target", "read"),
    [("_name:", True), ("_name: https://example.org", True), ("_`a b`:", True), ("__:", True),
     ("_name: https://example.org/\n   more", True),
     # Without a colon that ends the name, docutils makes it a comment, and
     # a comment goes on over blank lines.
     ("_name without a colon", False), ("_name:no space", False), (" a comment", False)],
)
def test_a_link_target_ends_at_a_blank_line(target, read):
    # PyMuPDF: ``.. _Functions_make_table:`` above an indented directive.
    page = f".. {target}\n\n   .. function:: f(a)\n\n.. function:: g(b)\n"
    assert [s.qualname for s in parse_rst(Path("d.rst"), page)] == (["f", "g"] if read else ["g"])


def test_lines_of_a_link_target_are_not_read():
    page = ".. _name: https://example.org/\n   .. function:: f(a)\n\n.. function:: g(b)\n"
    assert [s.qualname for s in parse_rst(Path("d.rst"), page)] == ["g"]


def test_a_field_right_under_text_is_more_of_the_text():
    # aiomysql: Sphinx shows ":param bool value: ..." as part of the sentence.
    page = (
        ".. function:: f(a)\n\n   Some text.\n   :param b: text\n   :param c: text\n\n"
        "   :param d: a field\n   :param e: a field\n\n   - item\n   :param f: a field\n"
    )
    assert [f.name for f in parse_rst(Path("d.rst"), page)[0].fields] == ["d", "e", "f"]


def test_a_field_name_may_hold_a_colon():
    # docutils ends a name at a colon with a space after it, so the line
    # under such a field is a field too, and no more of a text.
    page = (
        ".. function:: f(a)\n\n   :param a::b x: text\n   :param a\\: y: text\n   :param c: a field\n"
        "\n   :raises a:b: text\n   .. function:: g(a)\n"
    )
    first, second = parse_rst(Path("d.rst"), page)
    assert "c" in [f.name for f in first.fields] and second.qualname == "g"
