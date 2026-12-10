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
:param width: Belongs to resize.
:::
::::
"""
    widget, resize = parse_myst(Path("x.md"), text)
    assert [(f.line, f.name) for f in widget.fields] == [(7, "size"), (8, "colour")]
    assert widget.overloads == ("size",)
    assert [(f.line, f.name) for f in resize.fields] == [(11, "width")]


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
    text = "﻿```{module} pkg\n```\n\n```{function} loads(data)\n```\n"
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
