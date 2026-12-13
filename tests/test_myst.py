from pathlib import Path
from textwrap import dedent

from sigdrift.myst import parse_myst

DOC = dedent(
    """\
    # Title

    ```{module} pkg
    ```

    % sigdrift: ignore
    ```{function} loads(data, *, fmt=None)
    :no-index:

    Body.
    ```

    ````{class} Widget(size)
    Text.

    ```{method} resize(width, height)
    ```

    ```{py:staticmethod} build(spec)
    ```
    ````

    ```{method} Other.go(x)
    ```

    :::{py:function} colon(a, b)
    :::

    ```{eval-rst}
    .. function:: from_rst(x)

    .. class:: Inner

       .. method:: go(y)
    ```

    ```{function} two(a)
    two(a, b) is body text in MyST, not a second signature.
    ```

    ```python
    ```{function} in_code_block(z)
    ```

    ```{code-block} markdown
    % sigdrift: ignore
    ```

    <!-- sigdrift: ignore parts -->
    ```{function} html_ignored(parts, other)
    ```

    ```{currentmodule} None
    ```

    ```{function} open(file)
    ```
    """
)


def sigs():
    return parse_myst(Path("doc.md"), DOC)


def test_finds_directives_with_module_classes_and_eval_rst():
    assert [(s.fullname, s.params) for s in sigs()] == [
        ("pkg.loads", "data, *, fmt=None"),
        ("pkg.Widget", "size"),
        ("pkg.Widget.resize", "width, height"),
        ("pkg.Widget.build", "spec"),
        ("pkg.Other.go", "x"),
        ("pkg.colon", "a, b"),
        ("pkg.from_rst", "x"),
        ("pkg.Inner", None),
        ("pkg.Inner.go", "y"),
        ("pkg.two", "a"),
        ("pkg.html_ignored", "parts, other"),
        ("open", "file"),
    ]


def test_line_numbers_include_eval_rst_offset():
    lines = {s.fullname: s.line for s in sigs()}
    text_lines = DOC.splitlines()
    assert text_lines[lines["pkg.loads"] - 1].startswith("```{function} loads")
    assert text_lines[lines["pkg.from_rst"] - 1] == ".. function:: from_rst(x)"
    assert text_lines[lines["pkg.Inner.go"] - 1].strip() == ".. method:: go(y)"


def test_ignore_comments():
    ignored = {s.fullname: s.ignored for s in sigs()}
    assert ignored["pkg.loads"] == frozenset({"*"})
    assert ignored["pkg.html_ignored"] == frozenset({"parts"})
    assert ignored["pkg.Widget"] == frozenset()


def test_unclosed_eval_rst_is_still_read():
    text = "```{eval-rst}\n.. function:: tail(a)\n"
    assert [s.fullname for s in parse_myst(Path("x.md"), text)] == ["tail"]


def test_module_option_overrides_the_current_module():
    text = dedent(
        """\
        ```{module} ctypes
        ```

        ````{class} Manager(address=None)
        :module: multiprocessing.managers

        ```{method} start()
        ```
        ````

        ```{function} multiprocessing.Pipe(duplex=True)
        ---
        module: ""
        ---
        ```

        ```{function} CDLL(name)
        ```
        """
    )
    assert [(s.fullname, s.module) for s in parse_myst(Path("x.md"), text)] == [
        ("multiprocessing.managers.Manager", "multiprocessing.managers"),
        ("multiprocessing.managers.Manager.start", "multiprocessing.managers"),
        ("multiprocessing.Pipe", ""),
        ("ctypes.CDLL", "ctypes"),
    ]


def test_param_fields_in_a_directive_body():
    text = """```{module} pkg
```

::::{class} Widget(size)
:module: pkg

:param size: How big.
:param colour: Not in the signature.

:::{method} resize(width)
Text.
:param width: Belongs to resize.
:::
::::
"""
    widget, resize = parse_myst(Path("x.md"), text)
    assert [(f.line, f.name) for f in widget.fields] == [(7, "size"), (8, "colour")]
    assert widget.overloads == ("size",)
    assert [(f.line, f.name) for f in resize.fields] == [(12, "width")]


def test_a_field_where_the_options_go_is_an_option():
    # Lines that start with a colon right under the fence are the
    # directive's options to MyST. `:param width:` there is an unknown one
    # (MyST warns), not a field; after a `---` block, a blank line or text
    # it is a field. Checked against Sphinx.
    text = dedent(
        """\
        ```{function} under_the_fence(width)
        :param width: An option, and not a known one.
        ```

        ```{function} after_an_option(width)
        :no-index:
        :param width: Still among the options.
        ```

        ```{function} after_a_blank_line(width)
        :no-index:

        :param width: A field.
        ```

        ```{function} after_a_yaml_block(width)
        ---
        no-index: true
        ---
        :param width: A field.
        ```
        """
    )
    fields = {s.qualname: [f.name for f in s.fields] for s in parse_myst(Path("x.md"), text)}
    assert fields == {
        "under_the_fence": [], "after_an_option": [],
        "after_a_blank_line": ["width"], "after_a_yaml_block": ["width"],
    }


def test_option_values_are_read_as_myst_reads_them():
    # A restricted YAML: quotes around a value and a comment after it are
    # not part of it, and if one option cannot be read (no space after the
    # colon, text after a closing quote), MyST takes none of them.
    text = dedent(
        """\
        ```{module} pkg
        ```

        ```{function} quoted(a)
        :module: "quoted.mod"
        ```

        ```{function} single_quoted(a)
        :module: 'it''s'
        ```

        ```{function} commented(a)
        :module: commented.mod # why
        ```

        ```{function} no_space(a)
        :module:nospace
        ```

        ```{function} text_after_the_quote(a)
        :module: "x" y
        :no-index:
        ```

        ```{function} in_a_yaml_block(a)
        ---
        # a comment
        module: yaml.mod
        ---
        ```

        ```{function} one_bad_line_in_a_yaml_block(a)
        ---
        module: other
        no-index: "x" y
        ---
        ```
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        ("quoted.mod", "quoted"), ("it's", "single_quoted"), ("commented.mod", "commented"),
        ("pkg", "no_space"), ("pkg", "text_after_the_quote"),
        ("yaml.mod", "in_a_yaml_block"), ("pkg", "one_bad_line_in_a_yaml_block"),
    ]


def test_decorator_option_is_skipped():
    text = "```{function} hookimpl()\n:decorator:\n```\n\n```{function} plain(x)\n```\n"
    assert [s.qualname for s in parse_myst(Path("x.md"), text)] == ["plain"]


def test_tilde_fences_hold_directives():
    text = "```{module} pkg\n```\n\n~~~{function} loads(data)\n~~~\n"
    assert [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)] == [("pkg", "loads")]


def test_indented_code_is_not_read_but_list_items_are():
    text = dedent(
        """\
        Example:

            ```{function} in_code(x)
            ```

        - Item:

            ```{function} in_item(y)
            ```
        """
    )
    assert [s.qualname for s in parse_myst(Path("x.md"), text)] == ["in_item"]


def test_eval_rst_passes_module_and_class_through():
    text = dedent(
        """\
        ```{eval-rst}
        .. currentmodule:: pkg
        ```

        ````{class} D()
        ```{eval-rst}
        .. method:: bar(y)
        ```
        ````

        ```{function} after(z)
        ```
        """
    )
    sigs = parse_myst(Path("x.md"), text)
    assert [(s.module, s.qualname) for s in sigs] == [("pkg", "D"), ("pkg", "D.bar"), ("pkg", "after")]


def test_automodule_sets_the_module_and_fields_in_list_items_are_read():
    text = dedent(
        """\
        ```{automodule} pkg
        ```

        - Item:

          ```{function} loads(value)

          :param data: The input.
          ```
        """
    )
    (sig,) = parse_myst(Path("x.md"), text)
    assert (sig.module, sig.qualname) == ("pkg", "loads")
    assert [f.name for f in sig.fields] == ["data"]


def test_byte_order_mark_before_a_fence():
    text = "\ufeff```{module} pkg\n```\n\n```{function} loads(data)\n```\n"
    assert [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)] == [("pkg", "loads")]


def test_nested_names_follow_sphinx(tmp_path):
    path = tmp_path / "a.md"
    path.write_text(dedent(
        """\
        ```{module} mm
        ```

        ````{method} C.cm(kk)
        ```{method} meth(val)
        ```
        ````

        ````{class} Widget(width)
        ```{method} Inner.go(velocity)
        ```
        ````
        """
    ))
    assert [s.fullname for s in parse_myst(path)] == ["mm.C.cm", "mm.C.meth", "mm.Widget", "mm.Widget.Inner.go"]


def names(text):
    return [s.qualname for s in parse_myst(Path("x.md"), dedent(text))]


def test_a_code_fence_that_starts_a_list_item():
    # The opening fence was not seen, so the closing one opened a code block
    # that hid every directive up to the next fence.
    assert names(
        """\
        1. ```python
           x = 1
           ```

        ```{function} after_the_list(a)
        ```

        - ```{function} on_the_marker_line(b)
          Text.
          ```

        ```{function} last(c)
        ```
        """
    ) == ["after_the_list", "on_the_marker_line", "last"]


def test_inline_code_at_the_start_of_a_line_is_not_a_fence():
    assert names(
        """\
        ```inline``` code, then text.

        ```{function} real(a)
        ```
        """
    ) == ["real"]


def test_a_colon_fence_without_a_directive_is_a_container():
    assert names(
        """\
        ::::
        ```{function} in_a_div(a)
        ```
        ::::

        ::::warning-box
        ```{function} in_a_named_div(b)
        ```
        ::::
        """
    ) == ["in_a_div", "in_a_named_div"]


def test_eval_rst_needs_a_backtick_or_tilde_fence():
    # MyST does not know {eval-rst} on a colon fence: nothing in it is rendered.
    assert names(
        """\
        :::{eval-rst}
        .. function:: not_rendered(a)
        :::

        ~~~{eval-rst}
        .. function:: rendered(a)
        ~~~
        """
    ) == ["rendered"]


def test_a_closing_fence_ends_the_outermost_block_it_can_close():
    assert names(
        """\
        ````{note}
        ```python
        code that is never closed
        ````

        ```{function} after_an_unclosed_inner_fence(a)
        ```

        `````{note}
        ~~~
        tilde code, never closed
        `````

        ```{function} after_an_unclosed_tilde_fence(b)
        ```

        ```{note}
        ```{function} same_length_inside(c)
        ```
        ```

        ```{function} in_the_code_block_that_follows(d)
        ```

        ```{function} last(e)
        ```
        """
    ) == ["after_an_unclosed_inner_fence", "after_an_unclosed_tilde_fence", "same_length_inside", "last"]


def test_indented_code_inside_a_directive_is_not_read():
    assert names(
        """\
        ````{function} outer(a)
        Paragraph.

            ```{function} in_indented_code(b)
            ```

        ````
        """
    ) == ["outer"]


def test_literal_directives_hold_text():
    assert names(
        """\
        ````{parsed-literal}
        ```{function} shown(a)
        ```
        ````

        ````{line-block}
        ```{function} shown_too(b)
        ```
        ````

        ```{function} real(c)
        ```
        """
    ) == ["real"]


def test_fields_in_an_eval_rst_block_belong_to_the_directive_around_it():
    text = dedent(
        """\
        ````{function} loads(data)
        Text.

        ```{eval-rst}
        :param data: The input.
        :param fmt: The format.

        .. note::

           :param nested: Not a field of loads.
        ```
        ````

        ```{eval-rst}
        :param stray: Not in a directive.
        ```
        """
    )
    (sig,) = parse_myst(Path("x.md"), text)
    assert [(f.name, f.line) for f in sig.fields] == [("data", 5), ("fmt", 6)]


def test_only_line_endings_count_as_lines():
    text = "# Title\n\x0c\nA separator\u2028here.\n\n```{function} f(a)\n```\n"
    (sig,) = parse_myst(Path("x.md"), text)
    assert sig.line == 5


def test_module_option_applies_to_an_eval_rst_block_inside():
    text = dedent(
        """\
        ```{py:module} pkg
        ```

        `````{class} Widget(size)
        :module: other

        ````{method} resize(w)
        ```{eval-rst}
        .. method:: inner(a)
        ```
        ````
        `````

        ````{function} bare(a)
        :module:

        ```{eval-rst}
        .. function:: no_module(b)
        ```
        ````

        ```{eval-rst}
        .. function:: after(c)
        ```
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        ("other", "Widget"), ("other", "Widget.resize"), ("other", "Widget.inner"),
        ("", "bare"), ("", "no_module"),
        ("pkg", "after"),  # the option ends with its directive
    ]


def test_module_option_of_an_attribute_applies_to_its_content():
    text = dedent(
        """\
        ```{py:module} pkg
        ```

        `````{class} Widget(size)

        ````{attribute} colour
        :module: other

        ```{method} paint(shade)
        ```
        ````

        ````{attribute} LIMIT
        ---
        module: ''
        ---
        ```{function} bare(a)
        ```
        ````

        ```{method} resize(w)
        ```
        `````
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [("pkg", "Widget"), ("other", "Widget.paint"), ("", "Widget.bare"), ("pkg", "Widget.resize")]


def test_dotted_name_of_an_attribute_applies_to_its_content():
    # As in RST: what is nested in `{attribute} Widget.colour` is put under
    # Widget, an `{eval-rst}` block included. Checked against Sphinx.
    text = dedent(
        """\
        ```{py:module} pkg
        ```

        `````{attribute} Widget.colour

        ````{eval-rst}
        .. method:: paint(shade)
        ````
        `````

        ``````{class} Gadget(size)

        `````{attribute} Inner.colour
        :module: third

        ````{note}
        ```{method} tint(shade)
        ```
        ````
        `````

        ````{py:attribute} Gadget.size

        ```{method} grow(by)
        ```
        ````

        ```{method} resize(w)
        ```
        ``````

        ````{decorator} Registry.register(name)

        ```{function} under_a_decorator(b)
        ```
        ````
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        ("pkg", "Widget.paint"),
        ("pkg", "Gadget"), ("third", "Inner.tint"), ("pkg", "Gadget.grow"), ("pkg", "Gadget.resize"),
        ("pkg", "Registry.under_a_decorator"),
    ]


def test_none_is_no_module_only_after_currentmodule():
    text = dedent(
        """\
        ```{module} None
        ```

        ```{function} a(x)
        ```

        ```{currentmodule} None
        ```

        ```{function} b(x)
        ```

        ````{function} c(x)
        ---
        module: None
        ---
        ```{function} d(x)
        ```
        ````
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [("None", "a"), (None, "b"), ("None", "c"), ("None", "d")]


def test_options_apply_to_the_content_of_a_directive_that_is_not_checked():
    # A `:module:` option applies to what is nested in the directive even
    # when its own signature cannot be read, or is a decorator's.
    text = dedent(
        """\
        ```{module} pkg
        ```

        ````{function} 3bad(x)
        :module: other

        ```{function} under_an_unreadable_name(x)
        ```
        ````

        ````{function} Registry.deco(arg)
        :decorator:
        :module: other

        ```{function} under_a_decorator(b)
        ```
        ````

        ```{function} after(x)
        ```
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        ("other", "under_an_unreadable_name"), ("other", "Registry.under_a_decorator"), ("pkg", "after"),
    ]


def test_names_follow_sphinx_after_a_nested_directive_and_a_module_option():
    # As in RST: a dotted name's prefix lasts until the first directive
    # nested under it ends, in an `{eval-rst}` block too, and a module set
    # under a `:module:` option is undone when that directive ends.
    text = dedent(
        """\
        ```{py:module} pkg
        ```

        `````{method} Pre.fix(a)

        ```{function} first(b)
        ```

        ```{function} second(c)
        ```
        `````

        `````{method} Pre.two(a)

        ````{eval-rst}
        .. function:: rst_first(b)

        .. function:: rst_second(c)
        ````

        ```{function} after_the_block(d)
        ```
        `````

        ``````{class} K(a)
        :module: kmod

        ```{method} m1(b)
        ```

        ```{py:currentmodule} inside_k
        ```

        ```{method} m2(c)
        ```

        ````{eval-rst}
        .. currentmodule:: from_rst

        .. method:: m3(d)
        ````

        ```{method} m4(e)
        ```
        ``````

        ```{function} after_k(f)
        ```
        """
    )
    found = [(s.module, s.qualname) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        ("pkg", "Pre.fix"), ("pkg", "Pre.first"), ("pkg", "second"),
        ("pkg", "Pre.two"), ("pkg", "Pre.rst_first"), ("pkg", "rst_second"), ("pkg", "after_the_block"),
        ("kmod", "K"), ("kmod", "K.m1"), ("inside_k", "K.m2"), ("from_rst", "K.m3"), ("from_rst", "K.m4"),
        ("pkg", "after_k"),
    ]


def test_fences_in_csv_table_cells_are_read():
    # MyST reads every cell of a `{csv-table}` as a small page of its own,
    # in Markdown: a fence in a cell is a directive (the cell's end closes
    # it), RST text is not. Checked against Sphinx.
    text = dedent(
        """\
        ```{py:module} pkg
        ```

        ````{csv-table} Plain
        ```{function} first_row(a)
        "```{function} quoted(a, b)", text
        ````

        ````{csv-table} On several lines
        :header: '"```{function} in_the_header(a, b)", Text'

        "```{function} several_lines(a, b)
        Body.
        ```", other
        ````

        ````{csv-table} RST in a MyST cell
        .. function:: not_a_directive_here(a)
        ````

        `````{class} Holder(a)

        ````{csv-table} In a class
        ```{method} in_a_cell(a)
        ````

        ```{method} after_the_table(b)
        ```
        `````

        ````{eval-rst}
        .. csv-table:: In eval-rst

           .. function:: rst_cell(a), text
        ````

        ````{csv-table} Its own delimiter
        ---
        delim: ";"
        ---
        ```{function} semicolons(a, b); text
        ````

        - Item:

          ````{csv-table} In a list item
          ---
          delim: ";"
          ---
          ```{function} in_a_list_item(a, b); text
          ````

        ```{function} after_the_tables(x)
        ```
        """
    )
    found = [(s.line, s.qualname, s.params) for s in parse_myst(Path("x.md"), text)]
    assert found == [
        (5, "first_row", "a"),
        (6, "quoted", "a, b"),
        (9, "in_the_header", "a, b"),
        (12, "several_lines", "a, b"),
        (21, "Holder", "a"),
        (24, "Holder.in_a_cell", "a"),
        (27, "Holder.after_the_table", "b"),
        (34, "rst_cell", "a"),
        (41, "semicolons", "a, b"),
        (50, "in_a_list_item", "a, b"),
        (53, "after_the_tables", "x"),
    ]


def test_options_follow_the_rules_of_mysts_restricted_yaml():
    # Each line checked against myst-parser's own tokenizer (5.2 and 4.0):
    # what it reads as options, and what makes it give up on all of them.
    from sigdrift.myst import _content_options

    def options(block):
        return _content_options(["---", *block.split("\n"), "---"], 0)[0]

    assert options("k: v # c") == {"k": "v"}
    assert options("k: v#c") == {"k": "v#c"}  # a comment needs a space before it
    assert options("k: #c") == {"k": ""}
    assert options("k: 'a'#c") == {"k": "a"}
    assert options("k: 'a' 'b'") == {}  # text after a closing quote
    assert options("k: \"a\\tb\"") == {"k": "a\tb"}  # an escape in double quotes
    assert options("k: a\tb") == {}  # a tab outside quotes
    assert options("k:\tv") == {}
    assert options("k: v # a\ttab in a comment") == {"k": "v"}
    assert options("k: |") == {"k": ""}  # a block of text on the lines below
    assert options("k: >- # c") == {"k": ""}
    assert options("k: |x") == {}
    assert options("k: v\n  w") == {"k": "v w"}  # a value that goes on
    assert options("a: 1\na: 2") == {"a": "2"}
    assert options("k: v\n\n# c\nm: w") == {"k": "v", "m": "w"}
    assert options(" k: v") == {}  # a key starts in the first column
    assert options("k:v") == {}  # and its colon is followed by a space
    assert options("k:: v") == {"k:": "v"}
    assert options("k: v: w") == {"k": "v: w"}
    assert options("module: pkg\nbad:x") == {}  # one line MyST cannot read costs them all

