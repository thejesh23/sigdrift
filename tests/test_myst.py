import re
from pathlib import Path
from textwrap import dedent

from sigdrift.myst import parse_myst
from sigdrift.rst import IGNORE_ALL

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
        return _content_options(["---", *block.split("\n"), "---"])[0]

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
    # A key starts in the first column, once MyST has taken off the indent
    # that all the lines of a `---` block share.
    assert options("m: w\n k: v") == {"m": "w k: v"}
    assert options(" k: v") == {"k": "v"}
    assert options("  k: v\n  m: w") == {"k": "v", "m": "w"}
    assert _content_options([": k: v", "body"]) == ({}, ["body"], 1)
    assert options("k:v") == {}  # and its colon is followed by a space
    assert options("k:: v") == {"k:": "v"}
    assert options("k: v: w") == {"k": "v: w"}
    assert options("module: pkg\nbad:x") == {}  # one line MyST cannot read costs them all
    # The body starts after the options. Text after the closing dashes is its first line.
    assert _content_options(["---", "k: v", "--- rest", "body"]) == ({"k": "v"}, ["rest", "body"], 2)
    assert _content_options(["---", "k: v"]) == ({"k": "v"}, [], 2)
    assert _content_options(["  :k: v", "body"]) == ({"k": "v"}, ["body"], 1)
    assert _content_options(["", ":k: v"]) == ({}, ["", ":k: v"], 0)
    assert _content_options([]) == ({}, [], 0)



# ---------------------------------------------------------------------------
# Where a fence is one. Each page below was built with Sphinx first (9.2 with
# MyST 5.2, and 7.3 with MyST 4.0): what is expected here is what Sphinx read.
def read(text):
    """What is read from a page, one string per signature: its name with its
    module, its parameter fields after a colon, what a comment silences after "!"."""
    out = []
    for sig in parse_myst(Path("x.md"), text):
        name = f"{sig.module}.{sig.qualname}" if sig.module else sig.qualname
        if sig.fields:
            name += " :" + ",".join(f.name for f in sig.fields)
        if sig.ignored:
            name += " !" + ",".join(sorted(sig.ignored))
        out.append(name)
    return out


BLOCK_QUOTES = """\
# B1

```{py:module} pkgb
```

> ```{function} in_a_quote(a)
> Body.
> ```

> Text in a quote.
>
> ````{class} InQuote(b)
> ```{method} m(c)
> ```
> ````

>```{function} no_space_after_marker(a)
>```

> > ```{function} nested_quote(a)
> > ```

> - ```{function} list_in_quote(a)
>   ```

- > ```{function} quote_in_list(a)
  > ```

> ```{function} unterminated_in_quote(a)
> Body.

```{function} after_the_quote_ended(a)
```

> ```{function} lazy_line_follows(a)
lazy text that is not in the fence
> ```

> ```{eval-rst}
> .. function:: rst_in_quote(a)
> ```

   > ```{function} indented_quote(a)
   > ```

    > ```{function} four_spaces_is_code(a)
    > ```

> ````{class} Split(a)
> ```{method} first(b)
> ```

```{method} after_the_split_class(c)
```

```{function} after(x)
```
"""


def test_fences_in_block_quotes_are_read():
    # A fence in a block quote is one, in a quote in a quote or in a list item too. The
    # quote ends at the first line with no marker that can start something else.
    assert read(BLOCK_QUOTES) == [
        "pkgb.in_a_quote", "pkgb.InQuote", "pkgb.InQuote.m", "pkgb.no_space_after_marker", "pkgb.nested_quote",
        "pkgb.list_in_quote", "pkgb.quote_in_list", "pkgb.unterminated_in_quote", "pkgb.after_the_quote_ended",
        "pkgb.lazy_line_follows", "pkgb.rst_in_quote", "pkgb.indented_quote", "pkgb.Split", "pkgb.Split.first",
        "pkgb.after_the_split_class", "pkgb.after",
    ]


HTML_BLOCKS = """\
# B2

```{py:module} pkgh
```

<!--
```{function} in_a_comment(a)
```
-->

<!-- one line --> text

```{function} after_one_line_comment(a)
```

<div>
```{function} in_a_div_no_blank(a)
```
</div>

<div>

```{function} in_a_div_after_blank(a)
```

</div>

<details>
<summary>Title</summary>

```{function} in_details_after_blank(a)
```

</details>

<span>
```{function} after_inline_tag_line(a)
```
</span>

Paragraph text
<span>
```{function} tag_cannot_interrupt_paragraph(a)
```

<pre>
```{function} in_pre(a)
```

still pre
</pre>

<script>
```{function} in_script(a)
```
</script>

Paragraph text
<!--
```{function} comment_interrupts_paragraph(a)
```
-->

  <div>
```{function} indented_div_no_blank(a)
```

    <div>
```{function} four_space_div_is_code(a)
```

```{function} after(x)
```
"""


def test_fences_in_html_blocks_are_not_read():
    # An HTML block is shown as it is: a comment up to its end, most tags up to a blank
    # line. A tag that only starts a line of text is no block after a line of text.
    assert read(HTML_BLOCKS) == [
        "pkgh.after_one_line_comment", "pkgh.in_a_div_after_blank", "pkgh.in_details_after_blank",
        "pkgh.tag_cannot_interrupt_paragraph", "pkgh.four_space_div_is_code", "pkgh.after",
    ]


LIST_ITEMS = """\
# B3

```{py:module} pkgl
```

1.  item text
lazy line
    ```{function} in_item_after_lazy_line(a)
    ```

Paragraph.

    ```{function} indented_code_after_blank(a)
    ```

- item

  ```{function} in_item(a)
  ```
not in the item, and the item is over
  ```{function} after_item_ended_indent_two(a)
  ```

- ```{note}
  text
outside: this ends the item and the note

```{function} after_unterminated_note_in_item(a)
```

* * *

- - -

* ```{function} after_thematic_breaks(a)
  ```

2. two
```{function} fence_after_ordered_item(a)
```

Text
2. not a list item after text
   ```{function} indent_three_after_paragraph(a)
   ```

-
  ```{function} in_empty_item(a)
  ```

10. ```{function} in_item_ten(a)
    ```

    ```{function} second_in_item_ten(b)
    ```

- ````{class} InItem(a)
  ```{method} m(b)
  ```
  ````

  ```{method} still_in_item_not_in_class(c)
  ```

-     ```{function} five_spaces_after_marker(a)
      ```

```{function} after(x)
```
"""


def test_fences_in_list_items_follow_the_items_own_indent():
    # What is in a list item starts in the column of the item's text. A line further
    # left ends the item, unless it only goes on with a paragraph.
    assert read(LIST_ITEMS) == [
        "pkgl.in_item_after_lazy_line", "pkgl.in_item", "pkgl.after_item_ended_indent_two",
        "pkgl.after_unterminated_note_in_item", "pkgl.after_thematic_breaks", "pkgl.fence_after_ordered_item",
        "pkgl.indent_three_after_paragraph", "pkgl.in_empty_item", "pkgl.in_item_ten",
        "pkgl.second_in_item_ten", "pkgl.InItem", "pkgl.InItem.m", "pkgl.still_in_item_not_in_class",
        "pkgl.after",
    ]


FOOTNOTES_AND_FIELDS = """\
# B4

```{py:module} pkgf
```

Text with a footnote[^one] and another[^two].

[^one]: Footnote text.

    ```{function} in_a_footnote(a)
    ```

[^two]: ```{function} on_the_footnote_line(a)
    ```

:field: ```{function} in_a_field_body(a)
        ```

Term
: ```{function} in_a_definition(a)
  ```

| a | b |
|---|---|
| ```{function} in_a_table_cell(a)``` | x |

# Heading
```{function} right_after_heading(a)
```

Setext
======
```{function} right_after_setext(a)
```

***
```{function} right_after_break(a)
```

% comment
```{function} right_after_comment(a)
```

(target)=
```{function} right_after_target(a)
```

+++
```{function} right_after_block_break(a)
```

```{function} after(x)
```
"""


def test_fences_in_footnotes_fields_and_definitions_are_read():
    # A footnote, the body of a field and a definition each hold blocks. A fence can
    # also follow a heading, a break, a comment or a target with no blank line.
    assert read(FOOTNOTES_AND_FIELDS) == [
        "pkgf.in_a_footnote", "pkgf.on_the_footnote_line", "pkgf.in_a_field_body", "pkgf.in_a_definition",
        "pkgf.right_after_heading", "pkgf.right_after_setext", "pkgf.right_after_break",
        "pkgf.right_after_comment", "pkgf.right_after_target", "pkgf.right_after_block_break", "pkgf.after",
    ]


AFTER_TEXT = """\
Text.

\t```{function} after_a_tab(a)
\t```

-\t```{function} after_bullet_and_tab(a)
\t```

 1986. ```{function} in_numbered_item_1986(a)
       ```

Text
1986. ```{function} numbered_item_after_text(a)
      ```

Text
1. ```{function} item_one_after_text(a)
   ```

Text
1) ```{function} item_one_paren_after_text(a)
   ```

Text
- ```{function} bullet_after_text(a)
  ```

Text
* 
  ```{function} under_empty_star_after_text(a)
  ```

> Quote text
```{function} fence_ends_quote(a)
```

> Quote text
2. ```{function} numbered_two_after_quote_text(a)
   ```

- item
2. ```{function} numbered_two_after_bullet_item(a)
   ```

- item text
  2. ```{function} numbered_two_lazy_in_item(a)
     ```

1. one
1. ```{function} second_item(a)
   ```
1) ```{function} other_marker_new_list(a)
   ```

Term
~ ```{function} on_tilde_definition_marker(a)
  ```

Term

: ```{function} definition_after_blank_line(a)
  ```

Term


: ```{function} definition_after_two_blank_lines(a)
  ```

: ```{function} marker_without_term(a)
  ```

:field:
  ```{function} in_field_body_below(a)
  ```

:field: text
  ```{function} in_field_body_after_text(a)
  ```

:long field name: ```{function} first_line_of_field_then_less_indent(a)
  ```

:other: ```{function} first_line_of_field_aligned(a)
        ```

[^note]: text
  ```{function} indent_two_after_footnote_is_lazy_or_not(a)
  ```

```{function} last(a)
```
"""


def test_what_a_line_of_text_lets_start():
    # A fence, a bullet with text and a list numbered from 1 can interrupt a
    # paragraph. Another number cannot, and neither can an empty item. The first line
    # of a field's body is a fence only if the lines under it are indented as far.
    assert read(AFTER_TEXT) == [
        "after_bullet_and_tab", "in_numbered_item_1986", "item_one_after_text", "item_one_paren_after_text",
        "bullet_after_text", "under_empty_star_after_text", "fence_ends_quote",
        "numbered_two_after_quote_text", "numbered_two_after_bullet_item", "second_item",
        "other_marker_new_list", "on_tilde_definition_marker", "definition_after_blank_line",
        "in_field_body_below", "in_field_body_after_text", "first_line_of_field_aligned",
        "indent_two_after_footnote_is_lazy_or_not", "last",
    ]


FIRST_LINES = """\
:::{note} Some text
2. ```{function} after_text_numbered_two()
   ```
:::

:::{note}
2. ```{function} no_text_numbered_two()
   ```
:::

:::{note} :::{function} on_the_first_line(a)
:::

~~~{warning} text
<span>
```{function} after_text_and_span()
```
~~~

~~~{warning}
<span>
```{function} after_span_only()
```
~~~

~~~{admonition} A title
<span>
```{function} admonition_title_then_span()
```
~~~

~~~{seealso} text
<span>
```{function} seealso_text_then_span()
```
~~~

~~~{epigraph} text
<span>
```{function} epigraph_text_then_span()
```
~~~

~~~{compound} text
<span>
```{function} compound_text_then_span()
```
~~~

~~~{hlist} text
<span>
```{function} hlist_text_then_span()
```
~~~

~~~{versionadded} 1.0 text
<span>
```{function} versionadded_text_then_span()
```
~~~

~~~{topic} Title
<span>
```{function} topic_title_then_span()
```
~~~

~~~{container} cls
<span>
```{function} container_arg_then_span()
```
~~~

~~~{only} html
<span>
```{function} only_arg_then_span()
```
~~~

~~~{pull-quote} text
<span>
```{function} pullquote_text_then_span()
```
~~~

~~~{highlights} text
<span>
```{function} highlights_text_then_span()
```
~~~

~~~{sidebar} Title
<span>
```{function} sidebar_title_then_span()
```
~~~

~~~{rubric} Title
<span>
```{function} rubric_then_span()
```
~~~

~~~{deprecated} 2.0
<span>
```{function} deprecated_then_span()
```
~~~

~~~{tip} t
<span>
```{function} tip_text_then_span()
```
~~~
"""


def test_text_after_the_name_of_a_directive_with_no_argument_is_content():
    # MyST gives a directive that takes no argument the text after its name as the
    # first line of its content. A numbered item or an inline tag under it is then no
    # start of a block: it goes on with that line.
    assert read(FIRST_LINES) == [
        "no_text_numbered_two", "on_the_first_line", "after_text_and_span", "seealso_text_then_span",
        "epigraph_text_then_span", "compound_text_then_span", "hlist_text_then_span",
        "pullquote_text_then_span", "highlights_text_then_span", "tip_text_then_span",
    ]


ATTRIBUTIONS = """\
::::{epigraph}
A quote.

-- Someone
:::{function} under_attribution()
:::

:::{function} after_attribution()
:::

Another quote.

\u2014 An em dash
   :::{function} indented_under_em_dash()
   :::

:::{function} in_the_third_quote()
:::
::::

::::{pull-quote} A first line.

--- Three dashes
:::{function} under_three_dashes()
:::
::::

::::{highlights}
:class: x

A quote.

-- Lines indented differently
 one
  two
:::{function} under_ragged_lines()
:::

---- Four dashes
:::{function} under_four_dashes()
:::

--
:::{function} under_dashes_alone()
:::
::::

:::::{epigraph}
::::{class} InAFence
Text.

-- Dashes in a fence
:::{method} under_dashes_in_a_fence()
:::
::::

- An item

  ::::{note}
  Text.

-- Dashes after a fence left open in an item
:::{function} under_dashes_after_item()
:::

  ::::

> A quote
>
> -- Dashes in a quote
> :::{function} under_dashes_in_quote()
> :::

  -- Dashes indented
:::{function} under_indented_dashes()
:::
:::::

::::{epigraph}

-- Dashes with nothing above
:::{function} under_first_line()
:::
::::

::::{epigraph}
A quote.
-- Dashes with no blank line above
:::{function} under_dashes_with_no_blank_line()
:::
::::

::::{note}
Text.

-- Dashes in a note
:::{function} under_dashes_in_a_note()
:::
::::
"""


def test_an_attribution_in_a_block_quote_directive_is_text():
    # What Sphinx reads of this page with MyST 5.2.1. In an {epigraph}, a
    # {highlights} and a {pull-quote}, a line that starts with dashes, after a blank
    # line and with text above it in the quote, starts an attribution, unless it is in
    # a fence. That line and the lines right under it are text, also a directive
    # there, and what follows is the next quote. (MyST up to 5.2.0 showed nothing of
    # what follows it, and took dashes in a fence for one too.)
    found = parse_myst(Path("x.md"), ATTRIBUTIONS)
    assert [sig.qualname for sig in found] == [
        "after_attribution", "in_the_third_quote", "under_ragged_lines", "under_four_dashes",
        "under_dashes_alone", "InAFence", "InAFence.under_dashes_in_a_fence", "under_dashes_in_quote",
        "under_indented_dashes", "under_first_line", "under_dashes_with_no_blank_line",
        "under_dashes_in_a_note",
    ]
    # Each is on the line where it is written, in whichever part of its quote.
    lines = ATTRIBUTIONS.split("\n")
    for sig in found:
        assert "} " + sig.qualname.split(".")[-1] in lines[sig.line - 1], sig


FOOTNOTE_NAMES = """\
Text[^a] and[^b] and[^c] and[^t].

[^a]: ```{function} first_a(a)
    ```

[^a]: ```{function} second_a(a)
    ```

[^b]: Text.

    ```{function} in_b_indented(a)
    ```

  ```{function} after_b_indent_two(a)
  ```

(t)=

[^t]: ```{function} footnote_named_like_target(a)
    ```

[^c]: Outer.

    [^a]: ```{function} third_a_nested(a)
        ```

    [^d]: ```{function} d_nested_in_c(a)
        ```

[^d]: ```{function} second_d(a)
    ```

[^T]: ```{function} capital_t(a)
    ```

:::{note}
[^b]: ```{function} b_again_in_note(a)
    ```

[^n]: ```{function} n_in_note(a)
    ```
:::

[^n]: ```{function} n_again_after_note(a)
    ```
"""


def test_only_the_first_footnote_of_a_name_is_shown():
    # MyST shows nothing of a footnote whose label is taken, by a footnote or by a
    # target, on the page or in a directive before it.
    assert read(FOOTNOTE_NAMES) == [
        "first_a", "in_b_indented", "after_b_indent_two", "d_nested_in_c", "capital_t", "n_in_note",
    ]


IGNORE_COMMENTS = """\
% sigdrift: ignore
```{function} ignored_plain(a)
```

> % sigdrift: ignore
> ```{function} quote_comment(a)
> ```

- % sigdrift: ignore

  ```{function} list_comment(a)
  ```

  % sigdrift: ignore
  ```{function} indented_comment(a)
  ```

<!-- sigdrift: ignore a -->

```{function} html_comment(a)
```

:::{note}
% sigdrift: ignore
```{function} in_note(a)
```
:::

```python
% sigdrift: ignore
```
```{function} after_code_block(a)
```

.. sigdrift: ignore
```{function} rst_style_comment(a)
```
"""


def test_an_ignore_comment_is_the_line_above_the_directive():
    # As in the Sphinx extension: the nearest line above that is not blank, as it is
    # written in the file. A comment in a block quote or a list item is not one.
    assert read(IGNORE_COMMENTS) == [
        "ignored_plain !*", "quote_comment", "list_comment", "indented_comment !*", "html_comment !a",
        "in_note !*", "after_code_block", "rst_style_comment !*",
    ]


OTHER_BLOCKS = """\
:::name
```{function} in_named_container(a)
```
:::

:::
:::{function} in_plain_container_same_length(a)
:::

```{function} options_yaml_rest(a)
---
module: ym
--- :::{function} after_closing_dashes(b)
```

```{function} indented_dashes_are_text(a)
  ---
  module: not_an_option
  ---
```

```{function} options_in_an_indented_block(a)
---
  module: im
  no-index: true
---
```

| a | b |
|---|---|
```{function} right_after_table(a)
```

~~~{function} header | of_a_table(a)
---|---
~~~

~~~{function} in_the_code_block_the_table_left_open(a)
~~~

```{function} last(a)
```
"""


def test_containers_option_blocks_and_tables():
    # A colon fence with no directive holds blocks. Text after the dashes that close
    # an option block is the first line of the content. A table ends at a fence, and
    # a fence over a line of dashes and pipes is the head of a table.
    assert read(OTHER_BLOCKS) == [
        "in_named_container", "in_plain_container_same_length", "ym.options_yaml_rest",
        "ym.after_closing_dashes", "indented_dashes_are_text", "im.options_in_an_indented_block",
        "right_after_table", "last",
    ]


LINE_ENDS = """\
:::{note}
text\x0c~~~{function} a_form_feed_in_note(a)
~~~
:::

text\x0c~~~{function} b_form_feed_at_top(a)

:::{note}
text\u2028~~~{function} c_line_separator_in_note(a)
~~~
:::

:::
text\x0c~~~{function} d_form_feed_in_container(a)
~~~
:::

:::{note}
text\x0b~~~{function} e_vertical_tab_in_note(a)
~~~
:::

:::{note}
text\x1c~~~{function} f_file_separator_in_note(a)
~~~
:::

:::{note}
text\x85~~~{function} g_next_line_in_note(a)
~~~
:::

:::{note}
text\u2029~~~{function} h_paragraph_separator_in_note(a)
~~~
:::

::::{class} K
text\x0c:::{method} i_method_after_form_feed(a)
:::

:::{method} j_method_later(a)
:param a: x
:::
::::

% sigdrift: ignore
~~~{function} k_ignored_after_all_that(a)
~~~
"""


def test_a_directives_content_is_cut_into_lines_as_python_cuts_them():
    # MyST splits a directive's content with splitlines(): a form feed or a line
    # separator starts a new line there, and nowhere else.
    assert read(LINE_ENDS) == [
        "a_form_feed_in_note", "c_line_separator_in_note", "e_vertical_tab_in_note",
        "f_file_separator_in_note", "g_next_line_in_note", "h_paragraph_separator_in_note", "K",
        "K.i_method_after_form_feed", "K.j_method_later", "k_ignored_after_all_that !*",
    ]


# Directives in directives. A name says whether the comment above it silences it.
NESTED_LINES = """\
# Lines

::::{py:class} Widget
:::{py:method} resize(width)
:::

% sigdrift: ignore
:::{py:method} ignored_move(dx)
:::
::::

:::::{note}
::::{py:class} Gadget
:::{py:method} first(a)
:::

% sigdrift: ignore
:::{py:method} ignored_second(a)
:::

:::{py:method} first(a)
:::
::::

% sigdrift: ignore
::::{py:function} ignored_one_level_down(a)
::::
:::::

::::::{note}
:::::{note}
::::{py:function} three_levels_down(a, b)
:::{note}
A note.
:::

:param a: first
:param zz: none
::::
:::::
::::::

- An item

  ::::{py:class} InAnItem
  :::{py:method} first(a)
  :::

  % sigdrift: ignore
  :::{py:method} ignored_in_an_item(a)
  :::
  ::::

> ::::{note}
> :::{py:function} last_in_a_quote(a)
:::{py:function} right_after_the_quote(a)
:::

::::{note} Text after the name.
:::{py:function} under_text_after_the_name(a)
:::

% sigdrift: ignore
:::{py:function} ignored_under_text_after_the_name(a)
:::
::::

:::::{note}
::::{note}
```{eval-rst}
.. py:function:: in_rst(a)

   :param a: first

.. sigdrift: ignore
.. py:function:: ignored_in_rst(a)
```
::::
:::::

````{py:class} WithBackticks
```{py:method} first(a)
```

% sigdrift: ignore
```{py:method} ignored_with_backticks(a)
```
````

% sigdrift: ignore
:::{py:function} ignored_at_the_top(a)
:::
"""

# Form feeds and other characters that end a line for Python, inside directives.
LINES_AFTER_LINE_ENDS = """\
# Line ends inside directives

::::{py:class} H1
text\x0cmore

% sigdrift: ignore
:::{py:method} h1_ignored_after_form_feed(a)
:::

text\u2028more\x85and more

:::{py:method} h1_after_three(a, b)
Text.

:param a: first
:param zz: none
:::
::::

::::{note}
text\x0c:::{py:function} h_on_the_line_of_a_form_feed(a)
:::

% sigdrift: ignore
text\x0c:::{py:function} h_ignored_on_the_line_of_a_form_feed(a)
:::

```{eval-rst}
.. sigdrift: ignore
.. py:function:: h_rst_ignored_after_form_feeds(a)

.. py:function:: h_rst_after_form_feeds(a)

   :param a: first
```

:::{note}
deeper\x1cstill

% sigdrift: ignore
```{py:function} h_ignored_two_levels_down(a)
```
:::
::::

% sigdrift: ignore
:::{py:function} h_ignored_at_the_top(a)
:::
"""


def written_where_they_say(sigs, page):
    """Check signatures against the page itself: each is on the line that
    holds its name, each of its fields on the line that holds the field, and
    it is silenced exactly if its name says that it is."""
    lines = page.split("\n")
    for sig in sigs:
        name = sig.qualname.rsplit(".", 1)[-1]
        assert re.search(r"(?:\}|::) " + re.escape(name) + r"(?:\(|$)", lines[sig.line - 1]), sig
        assert (sig.ignored == frozenset({IGNORE_ALL})) == ("ignored" in name), sig
        for field in sig.fields:
            assert f":param {field.name}:" in lines[field.line - 1], (sig, field)


def test_a_nested_directive_is_on_the_line_the_file_has_it_on():
    # MyST itself counts one line too many for each directive with colons that
    # starts with another one: `resize` below is on line 5 for Sphinx, and on line 4.
    found = parse_myst(Path("x.md"), NESTED_LINES)
    assert [sig.qualname for sig in found] == [
        "Widget", "Widget.resize", "Widget.ignored_move", "Gadget", "Gadget.first", "Gadget.ignored_second",
        "Gadget.first", "ignored_one_level_down", "three_levels_down", "InAnItem", "InAnItem.first",
        "InAnItem.ignored_in_an_item", "last_in_a_quote", "right_after_the_quote", "under_text_after_the_name",
        "ignored_under_text_after_the_name", "in_rst", "ignored_in_rst", "WithBackticks", "WithBackticks.first",
        "WithBackticks.ignored_with_backticks", "ignored_at_the_top",
    ]
    written_where_they_say(found, NESTED_LINES)
    assert [field.name for sig in found for field in sig.fields] == ["a", "zz", "a"]


def test_lines_are_the_files_after_a_form_feed_in_a_directive():
    # MyST cuts the content of a directive into lines as Python does, at a form feed
    # too: for it the lines after one are one further down than the file has them.
    # The comment above a directive is still the line above it in the file.
    found = parse_myst(Path("x.md"), LINES_AFTER_LINE_ENDS)
    assert [sig.qualname for sig in found] == [
        "H1", "H1.h1_ignored_after_form_feed", "H1.h1_after_three", "h_on_the_line_of_a_form_feed",
        "h_ignored_on_the_line_of_a_form_feed", "h_rst_ignored_after_form_feeds", "h_rst_after_form_feeds",
        "h_ignored_two_levels_down", "h_ignored_at_the_top",
    ]
    written_where_they_say(found, LINES_AFTER_LINE_ENDS)
    assert [field.name for sig in found for field in sig.fields] == ["a", "zz", "a"]


NAMES = """\
```{function}no_space(a)
```

```{Function} capital_name(a)
```

```{PY:function} capital_domain(a)
```

```{py:Function}  two_spaces(a)
```

```{function}\tafter_a_tab(a)
```

``` {function} space_before_brace(a)
```

```{function } space_in_braces(a)
```

```{} empty_name(a)
```

~~~{c:function} int c_function(int a)
```{function} in_a_c_function(a)
```
~~~

~~~{js:function} jsf(a)
```{function} in_a_js_function(a)
```
~~~

~~~{module} mm
```{function} in_module_content(a)
```
~~~

~~~{Note}
```{function} in_capital_note(a)
```
~~~

~~~{eval-rst}
.. function:: eval_rst_lower(a)
~~~

~~~{Eval-RST}
.. function:: eval_rst_capital(a)
~~~

:::{eval-rst}
.. function:: eval_rst_on_a_colon_fence(a)
:::
"""


def test_directive_names_are_read_as_myst_reads_them():
    # The name is the first word after the fence, in braces, in any case. Another
    # domain's directive shows its content too. {eval-rst} is one on ``` and ~~~ only.
    assert read(NAMES) == [
        "capital_name", "capital_domain", "two_spaces", "after_a_tab", "space_before_brace", "in_a_c_function",
        "in_a_js_function", "mm.in_module_content", "mm.in_capital_note", "mm.eval_rst_lower",
    ]


FIELDS = """\
```{function} direct(a, b)
:param a: one
:param b: two
```

```{function} after_text(a, b)
Text.

:param a: one
:param b: two
```

```{function} in_quote(a, b)
> :param a: one
> :param b: two
```

```{function} in_list(a, b)
- :param a: one
- :param b: two
```

```{function} in_container(a, b)
:::
:param a: one
:::

:::{note}
:param b: two
:::
```

```{function} two_lists(a, b)
Text.

:param a: one

Text.

:param b: two
```

```{function} field_with_body(a, b)
Text.

:param a: one
   more

   :param nested: in the body of a
:param b: two
```

```{function} indented_fields(a, b)
Text.

   :param a: one
   :param b: two
```

```{function} options_then_fields(a, b)
:noindex:
:param a: one

:param b: two
```

```{function} field_after_paragraph_line(a, b)
Text.
:param a: one
```

```{function} in_definition(a, b)
Term
: :param a: one
```

```{function} eval_rst_fields(a, b)
~~~{eval-rst}
:param a: one
~~~

> ~~~{eval-rst}
> :param b: two
> ~~~
```
"""


def test_fields_at_the_top_of_a_directives_content_are_its_own():
    # Sphinx takes a directive's parameter fields from the field lists directly in
    # its content: not from one in a block quote, a list, a container or a definition.
    assert read(FIELDS) == [
        "direct", "after_text :a,b", "in_quote", "in_list", "in_container", "two_lists :a,b",
        "field_with_body :a,b", "indented_fields :a", "options_then_fields :b",
        "field_after_paragraph_line :a", "in_definition", "eval_rst_fields :a",
    ]


REJECTED = """\
~~~{function}
```{function} in_a_function_with_no_name(a)
```
~~~

~~~{class}
```{method} in_a_class_with_no_name(a)
```
~~~

~~~{currentmodule} cm
```{function} in_the_content_of_currentmodule(a)
```
~~~

~~~{unknown-directive} x
```{function} in_an_unknown_directive(a)
```
~~~

```{function} after(a)
```
"""


def test_what_sphinx_rejects_is_still_read():
    # Sphinx shows an error, and nothing of the content, for a directive with no
    # name, for content where none is allowed and for a directive it does not know.
    # The command line cannot know every directive, and reads on.
    assert read(REJECTED) == [
        "in_a_function_with_no_name", "in_a_class_with_no_name", "cm.in_the_content_of_currentmodule",
        "cm.in_an_unknown_directive", "cm.after",
    ]


HEADINGS = """\
````{function} g(a, b)
Text.

:param a: one

## Heading in g

:param b: two

:::{function} nested_after_heading(c)
:param c: three
:::
````

````{class} K(a)
Text.

Setext heading in K
-------------------

:param a: not a field of K any more

```{method} still_a_method_of_k(b)
```
````

:::{note}
## Heading in a note

```{function} in_note_after_heading(a)
Text.

:param a: one
```
:::

```{function} last(a)
> ## Heading in a quote
>
> text

:param a: one
```
"""


def test_what_follows_a_heading_in_an_object_directive_is_not_in_it():
    # MyST starts a section of the document at a heading in the content of an
    # object directive, and shows the rest of the content there: a field after
    # the heading is not the directive's, though what is nested is named as before.
    # In a note the heading is a rubric, and in a block quote it changes nothing.
    assert read(HEADINGS) == [
        "g :a", "nested_after_heading", "K", "K.still_a_method_of_k", "in_note_after_heading :a", "last :a",
    ]


def test_a_field_name_with_markup_is_not_read():
    # Sphinx reads `:param *a*:` as the parameter a. The command line takes
    # the name as it is written, which is no name, and does not check it.
    text = "```{function} f(a, b)\nText.\n\n:param *a*: one\n:param b: two\n```\n"
    assert read(text) == ["f :b"]


def test_directives_nested_deeper_than_sphinx_can_build():
    def nested(depth):
        lines = []
        for level in range(depth):
            lines += [":" * (depth + 3 - level) + "{note}", f"```{{function}} level{level}()", "```"]
        lines += [":" * (depth + 3 - level) for level in reversed(range(depth))]
        return "\n".join(lines) + "\n"

    # Sphinx reads 120 levels, and stops with a RecursionError before 150.
    assert read(nested(120)) == [f"level{level}" for level in range(120)]
    # Past the limit (150 directives around one) nothing more is read, and nothing fails.
    assert read(nested(400)) == [f"level{level}" for level in range(149)]
    unclosed = "".join(("~~~" if n % 2 else "```") + "{note}\n" for n in range(3000))
    assert read(unclosed + "```{function} f()\n") == []
