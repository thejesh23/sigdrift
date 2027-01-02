"""Generate docs pages that put Python directives in every kind of place.

    python tools/generate_pages.py OUT_DIR [--rst 3000] [--md 2000] [--seed 1] [--no-type] [--no-breaks]
    python tools/compare_readers.py OUT_DIR

Each page nests ``.. function::``, ``.. class::`` and the other directives in
lists, tables, admonitions, block quotes, footnotes, comments, literal blocks,
doctest blocks and (in MyST) fences of every kind, in every kind of Markdown
block, next to example text that only looks like a directive. Building the
pages with Sphinx and comparing what it read with what sigdrift's parsers
read (``compare_readers.py``) shows every construct the command line reads
differently from Sphinx: the pages are valid, so the two should agree on all
of them, and every difference is a parser bug.

``--no-type`` leaves out ``.. type::``, which Sphinx has only since 7.4: to
an older one it is an unknown directive, and nothing in it is read.
``--no-breaks`` leaves out the ``---`` option blocks of MyST directives.
Where a page keeps such a directive from being one (in indented code, say),
its dashes are a thematic break inside another block, and docutils before
0.22 stops at one with an AssertionError. Both are for Sphinx 7.3.

The same seed always writes the same pages.
"""

from __future__ import annotations

import argparse
import csv
import io
import random
from pathlib import Path

PARAMS = [
    "", "a", "a, b", "a, b=1", "a, *, key=None", "a, /, b", "*args, **kwargs", r"\*args, \*\*kwargs",
    "a[, b]", "a[, b[, c]]", "a: int, b: str = 'x'", "a, b=[1, 2]", "a, sep=', '", "a, f=lambda x, y: x",
    "a, b=(1, 2), c={'k': 1}", "x, *, loop=None", "self, a", "a, ...", 'a, b="q("', "a, b=')'",
    "path, mode=0o777, *, dir_fd=None", "obj, /, *args, key: str | None = None, **kw",
]
MODULES = ["os", "os.path", "json", "pkg.sub", "collections.abc"]
# The Python domain's directives for things that are not called. Nothing in
# them is checked, but a dotted name or a `:module:` option on one applies to
# the directives nested in it, as on a function.
OTHER = ["attribute", "data", "property", "decorator", "decoratormethod", "type"]
PREFIXES = ["Outer.", "pkg.mod.", "os."]
# Directives whose content is parsed as body elements. (Not `rst-class`,
# `epigraph`, `highlights` or `pull-quote`: with some content, docutils itself
# fails on them with "Losing classes attribute".)
CONTENT = ["note", "warning", "versionadded:: 1.2", "versionchanged:: 2.0", "deprecated:: 3.1",
           "versionremoved:: 4.0", "seealso", "admonition:: A title", "container:: box", "only:: html",
           "tip", "important", "attention", "caution", "danger", "error", "hint", "compound",
           "object:: thing", "describe:: thing", "option:: --flag", "envvar:: HOME", "c:function:: int f(int a)",
           "js:function:: f(a)", "rst:directive:: foo"]
# Top level only (docutils refuses them inside body elements).
TOP_ONLY = ["topic:: A topic", "sidebar:: Side"]
# Directives whose content is literal text.
LITERAL = ["productionlist", "math", "raw:: html", "parsed-literal", "code-block:: python", "code:: python",
           "sourcecode:: python", "line-block"]


class Gen:
    """One page's worth of blocks; ``tag`` keeps its names unique."""

    def __init__(self, rng: random.Random, tag: str, types: bool = True, breaks: bool = True):
        self.rng, self.tag, self.n = rng, tag, 0
        #: Whether to write `.. type::` directives (new in Sphinx 7.4).
        self.types = types
        self.breaks = breaks

    def name(self, kind: str = "f") -> str:
        self.n += 1
        return f"{kind}{self.tag}_{self.n}"

    def sig(self, name: str) -> str:
        rng = self.rng
        params = rng.choice(PARAMS)
        ret = rng.choice(["", "", "", "", " -> int", " -> list[str]"])
        if rng.random() < 0.06:
            return name  # no parentheses
        if rng.random() < 0.04:
            name += "[T]"
        return f"{name}({params}){ret}"

    # ---------------------------------------------------------------- RST
    def dotted(self, base: str, cls: str | None, chance: float) -> str:
        """``base``, sometimes behind a prefix: one from PREFIXES, or the
        name of the class it is written in (``Widget.resize`` in ``Widget``)."""
        if self.rng.random() >= chance:
            return base
        if cls and self.rng.random() < 0.4:
            return f"{self.rng.choice([cls, cls.rpartition('.')[2]])}.{base}"
        return self.rng.choice(PREFIXES) + base

    def other_sig(self, kind: str, name: str) -> str:
        """The signature of a directive for something that is not called."""
        if kind.startswith("decorator"):
            return self.sig(name) if self.rng.random() < 0.6 else name
        return name

    def py_directive(self, ind: str, depth: int, in_class: bool = False, cls: str | None = None) -> list[str]:
        """A Python directive; ``cls`` is the class it is written in."""
        rng = self.rng
        kinds = ["function"] * 6 + ["class"] * 3 + ["exception", "method", "classmethod", "staticmethod",
                                                    "py:function", "py:class", "py:method", "data", "attribute",
                                                    "decorator", "property", "type", "py:data", "py:decorator"]
        if in_class:
            kinds = ["method"] * 6 + ["classmethod", "staticmethod", "py:method", "function", "class", "attribute",
                                      "attribute", "property", "decoratormethod", "data", "py:attribute"]
        kind = rng.choice(kinds)
        if kind == "type" and not self.types:
            kind = "data"
        bare = kind.removeprefix("py:")
        is_class = bare in ("class", "exception")
        other = bare in OTHER
        # Real docs often give an attribute its class in the name.
        base = self.dotted(self.name("C" if is_class else "f"), cls, 0.3 if other else 0.12)
        names = [base]
        colons = rng.choice(["::"] * 12 + [" ::"])
        gap = rng.choice([" "] * 10 + ["  ", "\t"])
        first = self.other_sig(bare, base) if other else self.sig(base)
        # docutils looks a directive up by its name in lower case.
        written = kind if rng.random() > 0.03 else rng.choice([kind.capitalize(), kind.upper()])
        lines = [f"{ind}..{gap}{written}{colons} {first}"]
        body_ind = ind + rng.choice(["   "] * 8 + ["    ", "  ", "        ", " "])
        if rng.random() < 0.15:  # more signatures
            sigs = [first]
            for _ in range(rng.randint(1, 2)):
                names.append(self.dotted(self.name("C" if is_class else "f"), cls, 0.2))
                sigs.append(self.other_sig(bare, names[-1]) if other else self.sig(names[-1]))
            if rng.random() < 0.2:  # one of them again: Sphinx nests the content under the last new name
                sigs.append(rng.choice(sigs[:-1]))
            lines += [f"{body_ind}{sig}" for sig in sigs[1:]]
        elif rng.random() < 0.06 and first.endswith(")"):  # backslash continuation
            lines[-1] = lines[-1][:-1] + ", \\"
            lines.append(f"{body_ind}more=1)")
        opts = []
        if rng.random() < 0.2:
            opts.append(rng.choice([":module: " + rng.choice(MODULES), ":module:", ":no-index:", ":noindex:",
                                    ":canonical: x.y." + base.split(".")[-1], ":no-contents-entry:",
                                    ":no-typesetting:", ":single-line-parameter-list:", ":no-index-entry:",
                                    ":module: " + rng.choice(MODULES), ":module: None"]))
        if bare == "method" and rng.random() < 0.15:
            opts.append(rng.choice([":staticmethod:", ":classmethod:", ":abstractmethod:", ":async:", ":final:"]))
        if bare == "function" and rng.random() < 0.1:
            opts.append(":async:")
        if bare == "class" and rng.random() < 0.1:
            opts.append(":final:")
        if bare in ("attribute", "data") and rng.random() < 0.3:
            opts.append(rng.choice([":type: int", ":value: 3", ":type: list[str]"]))
        if bare == "property" and rng.random() < 0.3:
            opts.append(rng.choice([":abstractmethod:", ":classmethod:", ":type: int"]))
        lines += [f"{body_ind}{o}" for o in opts]
        if rng.random() < 0.85:
            lines.append("")
            lines.append(f"{body_ind}Description of {base}.")
            if rng.random() < 0.4:
                if rng.random() < 0.9:  # without a blank line, the fields are more of the text
                    lines.append("")
                for p in rng.sample(["a", "b", "key", "other", "args"], rng.randint(1, 3)):
                    lines.append(f"{body_ind}{rng.choice([':param', ':param int', ':type', ':keyword', ':arg', ':parameter'])} {p}: text")
                if rng.random() < 0.5:
                    lines.append(f"{body_ind}:returns: something")
                    lines.append(f"{body_ind}:rtype: int")
            # Under a dotted name too: Sphinx drops its prefix once a
            # directive nested there ends, and puts a class's name back
            # after each directive in the class. The parsers do the same.
            dotted = any("." in name for name in names)
            if depth > 0 and rng.random() < (0.7 if is_class else 0.5 if dotted else 0.25):
                lines.append("")
                for _ in range(rng.randint(1, 3)):
                    if is_class and rng.random() < 0.7:
                        lines += self.py_directive(body_ind, depth - 1, in_class=True, cls=names[-1])
                    else:
                        lines += self.block(body_ind, depth - 1)
                    lines.append("")
        lines.append("")
        return lines

    def csv_table(self, ind: str, depth: int) -> list[str]:
        """A ``csv-table`` with directives in its cells: docutils reads each
        cell as a small page of its own."""
        rng = self.rng
        body_ind = ind + rng.choice(["   ", "   ", "    "])
        fmt: dict = {"delimiter": ",", "quotechar": '"', "doublequote": True}
        options = []
        style = rng.random()
        if style < 0.12:
            fmt["delimiter"] = ";"
            options.append(":delim: ;")
        elif style < 0.2:
            fmt["delimiter"] = "|"
            options.append(rng.choice([":delim: U+007C", ":delim: 0x7c", ":delim: 124"]))  # by its code
        elif style < 0.3:
            fmt["quotechar"] = "'"
            options.append(":quote: '")
        elif style < 0.4:
            fmt.update(doublequote=False, escapechar="\\")
            options.append(":escape: \\")
        rows = []
        for _ in range(rng.randint(1, 3)):
            row = []
            for _ in range(rng.randint(1, 3)):
                kind = rng.random()
                if kind < 0.35:
                    row.append(rng.choice(["Cell text.", "text", ""]))
                elif kind < 0.75 or depth <= 0:  # a directive on one line
                    row.append(f".. {rng.choice(['function', 'method', 'class', 'py:function'])}:: "
                               f"{self.sig(self.dotted(self.name('f'), None, 0.15))}")
                else:  # a whole directive, on several lines of a quoted cell
                    row.append("\n".join(self.py_directive("", depth - 1)).rstrip("\n"))
            rows.append(row)
        if rng.random() < 0.25:
            header = [rng.choice(["Name", f".. function:: {self.sig(self.name('f'))}"]), "Text"]
            options.append(f":header: {self.csv_text([header], fmt)}")
        if len(rows) > 1 and rng.random() < 0.2:
            options.append(":header-rows: 1")
        if rng.random() < 0.15:
            options.append(":keepspace:")
        title = rng.choice([" A table", " A table", ""])
        lines = [f"{ind}.. csv-table::{title}", *(f"{body_ind}{option}" for option in options), ""]
        lines += [f"{body_ind}{line}" if line else "" for line in self.csv_text(rows, fmt).split("\n")]
        return [*lines, ""]

    def cell(self, depth: int, lines: bool = True) -> list[str]:
        """What goes into one cell of a table: text, a directive on one
        line, or (``lines``) a whole directive."""
        rng = self.rng
        kind = rng.random()
        if kind < 0.3:
            return [rng.choice(["Cell text.", "text", ""])]
        if kind < 0.7 or depth <= 0 or not lines:
            marker = rng.choice([""] * 6 + ["* ", "1. "])
            return [f"{marker}.. {rng.choice(['function', 'method', 'class', 'py:function'])}:: "
                    f"{self.sig(self.dotted(self.name('f'), None, 0.15))}"]
        # A table is cut by columns: no tab may move the text of a line.
        block = [line.replace("\t", " ") for line in self.py_directive("", depth - 1)]
        while block and not block[-1]:
            block.pop()
        return block

    def grid_table(self, ind: str, depth: int) -> list[str]:
        """A grid table with directives in its cells: docutils reads each
        cell as a small page of its own."""
        rng = self.rng
        columns = rng.randint(1, 3)
        rows = [[self.cell(depth) for _ in range(columns)] for _ in range(rng.randint(1, 3))]
        widths = [max(len(line) for row in rows for line in row[c]) + 2 for c in range(columns)]
        border = "+" + "+".join("-" * width for width in widths) + "+"
        out = [border]
        header = len(rows) > 1 and rng.random() < 0.3
        for number, row in enumerate(rows):
            for i in range(max(len(cell) for cell in row)):
                texts = [cell[i] if i < len(cell) else "" for cell in row]
                out.append("|" + "|".join(f" {text.ljust(width - 1)}" for text, width in zip(texts, widths)) + "|")
            out.append(border.replace("-", "=") if header and number == 0 else border)
        if columns > 1 and rng.random() < 0.3:  # a last row that is one cell, as wide as the table
            inside = len(border) - 2
            edges = [i for i, char in enumerate(border) if char == "+"][1:-1]
            for text in self.cell(0):
                line = f"| {text.ljust(inside - 1)}|"
                # A "|" of the text (`str | None`) under a corner of the
                # border would be the edge of a cell, and cut the signature.
                if len(text) < inside and all(line[i] not in "|+" for i in edges):
                    out += [line, border]
        return [f"{ind}{line}" for line in out] + [""]

    def simple_table(self, ind: str, depth: int) -> list[str]:
        """A simple table: columns of text between borders of ``=``. A row
        starts where the first column has text, so only the other columns
        hold more than one line."""
        rng = self.rng
        columns = rng.randint(2, 3)
        rows = []
        for _ in range(rng.randint(1, 3)):
            first = self.cell(depth, lines=False)
            rows.append([first if first[0] else ["text"]] + [self.cell(depth) for _ in range(columns - 1)])
        widths = [max(5, *(len(line) for row in rows for line in row[c])) for c in range(columns)]
        if rng.random() < 0.3:
            widths[-1] = 5  # text may run past the end of the last column
        border = "  ".join("=" * width for width in widths)
        out = [border]
        header = len(rows) > 1 and rng.random() < 0.3
        for number, row in enumerate(rows):
            for i in range(max(len(cell) for cell in row)):
                texts = [cell[i] if i < len(cell) else "" for cell in row]
                out.append("  ".join(text.ljust(width) for text, width in zip(texts, widths)).rstrip())
            if header and number == 0:
                out.append(border)
        return [f"{ind}{line}" if line else "" for line in [*out, border]] + [""]

    @staticmethod
    def csv_text(rows: list[list[str]], fmt: dict) -> str:
        """``rows`` as CSV, quoted where docutils' reader needs it."""
        text = io.StringIO()
        csv.writer(text, lineterminator="\n", **fmt).writerows(rows)
        written = text.getvalue().rstrip("\n")
        # What docutils will read must be what was written.
        read = list(csv.reader(io.StringIO(written + "\n"), skipinitialspace=True, strict=True, **fmt))
        assert read == rows, (rows, written)
        return written

    def literal_fake(self, ind: str) -> list[str]:
        """Example text that looks like a directive: must never be read."""
        return [f"{ind}.. function:: fake_{self.name('lit')}(a, b)", "", f"{ind}   :param a: x", ""]

    def block(self, ind: str, depth: int) -> list[str]:
        rng = self.rng
        choice = rng.choices(
            ["py", "para", "literal", "module", "admon", "bullet", "enum", "deflist", "quote", "comment",
             "target", "footnote", "subst", "fieldlist", "lineblock", "listtable", "doctest", "transition",
             "optionlist", "gridtable", "marker_dir", "quoted_literal", "empty_comment", "arg_dir", "csvtable",
             "simpletable", "marker_table", "under_text"],
            weights=[30, 10, 8, 6, 12, 8, 4, 4, 5, 5, 2, 2, 2, 2, 2, 3, 2, 1, 1, 4, 4, 2, 2, 3, 4, 3, 1, 6],
        )[0]
        if depth <= 0 and choice in ("admon", "bullet", "enum", "deflist", "quote", "listtable", "footnote"):
            choice = "py"
        if choice == "py":
            return self.py_directive(ind, depth)
        if choice == "csvtable":
            return self.csv_table(ind, depth)
        if choice == "para":
            return [f"{ind}Some *text* with ``code`` and a :func:`ref`.", ""]
        if choice == "literal":
            intro = rng.choice(["Example::", "Example: ::", "::", "Write this ::", "- item::", "1. step::"])
            more = ind + "   " + ("  " if intro[0] in "-1" else "")
            return [f"{ind}{intro}", "", *self.literal_fake(more), f"{ind}After the literal block.", ""]
        if choice == "module":
            kind = rng.choice(["module", "currentmodule", "py:module", "py:currentmodule", "module"])
            # "None" means no module after `currentmodule`, and is a name like any other after `module`.
            lines = [f"{ind}.. {kind}:: {rng.choice(MODULES + ['None'] if 'current' in kind else MODULES * 4 + ['None'])}"]
            if "current" not in kind and rng.random() < 0.3:
                lines.append(f"{ind}   :synopsis: Things.")
                if rng.random() < 0.3:
                    lines.append(f"{ind}   :no-index:")
            return [*lines, ""]
        if choice == "admon":
            literal = rng.random() < 0.15
            pool = LITERAL if literal else (CONTENT + TOP_ONLY * 3 if not ind else CONTENT)
            name = rng.choice(pool)
            body_ind = ind + rng.choice(["   ", "   ", "    "])
            lines = [f"{ind}.. {name}"] if "::" in name else [f"{ind}.. {name}::"]
            if literal:
                return [*lines, "", *self.literal_fake(body_ind), ""]
            style = rng.random()
            plain = "::" not in name and name != "compound"
            if style < 0.12 and plain:
                lines[-1] += " Text on the first line."
            elif style < 0.2 and plain:
                lines[-1] += " To document it, write::"
                return [*lines, "", *self.literal_fake(body_ind + "   "), ""]
            elif style < 0.3 and plain:
                lines.append(f"{body_ind}Text right below.")
            lines.append("")
            for _ in range(rng.randint(1, 2)):
                lines += self.block(body_ind, depth - 1)
            return [*lines, ""]
        if choice in ("bullet", "enum"):
            marker = rng.choice(["* ", "- ", "+ "]) if choice == "bullet" else rng.choice(["1. ", "#. ", "a) ", "(1) "])
            lines = []
            for _ in range(rng.randint(1, 3)):
                lines.append(f"{ind}{marker}Item text.")
                lines.append("")
                if rng.random() < 0.6:
                    lines += self.block(ind + " " * len(marker), depth - 1)
            return [*lines, ""]
        if choice == "marker_dir":
            marker = rng.choice(["* ", "- ", "#. ", "1. ", "* - ", "- * "])
            name = self.name("f")
            return [f"{ind}{marker}.. function:: {self.sig(name)}", "",
                    f"{ind}{' ' * len(marker)}   Text of {name}.", ""]
        if choice == "deflist":
            lines = [f"{ind}term", f"{ind}   Definition text.", ""]
            lines += self.block(ind + "   ", depth - 1)
            return [*lines, ""]
        if choice == "quote":
            return [f"{ind}Paragraph before a block quote.", "", *self.block(ind + "    ", depth - 1), ""]
        if choice == "comment":
            return [f"{ind}.. This is a comment", *self.literal_fake(ind + "   ")]
        if choice == "empty_comment":
            return [f"{ind}..", "", *self.block(ind + "   ", depth - 1), ""]
        if choice == "target":
            name = self.name("target")
            target = rng.choice([f"_{name}:"] * 6 + [
                f"_{name}: https://example.org/{name}", f"_`{name} b`:", f"_{name} b:", f"_{name}\\: b:", f"_{name} :",
                "__:", f"__: https://example.org/{name}", f"_{name}: https://example.org/\n{ind}   {name}",
                # Without the colon after the name, these are comments.
                f"_{name} no colon", f"_{name}:no space", f"_`{name}:", f"_ {name}:",
            ])
            # A target ends at a blank line: indented text after it is a quote.
            deeper = ind + rng.choice(["", "", "   "])
            return [f"{ind}.. {target}", "", *self.block(deeper, depth - 1), f"{ind}After the target.", ""]
        if choice == "footnote":
            return [f"{ind}.. [#{self.name('fn')}] Footnote text.", "", *self.block(ind + "   ", depth - 1), ""]
        if choice == "subst":
            return [f"{ind}.. |{self.name('sub')}| replace:: replacement text", ""]
        if choice == "fieldlist":
            return [f"{ind}:Author: Someone", f"{ind}:param notaparam: Not in a directive.", ""]
        if choice == "lineblock":
            return [f"{ind}| A line block", f"{ind}| .. function:: fake_{self.name('lb')}(a)", ""]
        if choice == "listtable":
            name1, name2 = self.name("f"), self.name("f")
            return [f"{ind}.. list-table::", "",
                    f"{ind}   * - .. function:: {self.sig(name1)}", f"{ind}     - Cell text.",
                    f"{ind}   * - .. function:: {self.sig(name2)}", "",
                    f"{ind}          More text.", f"{ind}     - Cell text.", ""]
        if choice == "doctest":
            return [f"{ind}>>> print('.. function:: fake(a)')", f"{ind}.. function:: fake(a)", "",
                    f"{ind}After the doctest block.", ""]
        if choice == "transition":
            return [f"{ind}Text before.", "", f"{ind}----------", "", f"{ind}Text after.", ""]
        if choice == "optionlist":
            return [f"{ind}-a         Option a.", f"{ind}--long     Long option.", ""]
        if choice == "gridtable":
            return self.grid_table(ind, depth)
        if choice == "simpletable":
            return self.simple_table(ind, depth)
        if choice == "marker_table":  # a table that starts a list item, as in a `list-table`
            marker = rng.choice(["* ", "- ", "1. ", "* - "])
            table = (self.grid_table if rng.random() < 0.6 else self.simple_table)("", 0)
            pad = " " * len(marker)
            return [f"{ind}{marker}{table[0]}", *(f"{ind}{pad}{line}" if line else "" for line in table[1:])]
        if choice == "quoted_literal":
            # After "::" and a blank line, lines that start with the same
            # punctuation are literal text though they are not indented:
            # a directive is such a line, quoted with its own dots.
            if rng.random() < 0.5:
                return [f"{ind}Quoted::", "", f"{ind}> .. function:: fake_{self.name('q')}(a)", f"{ind}> more", "",
                        f"{ind}After.", ""]
            intro = rng.choice(["Quoted::", "::", "- item::"])
            pad = ind + ("  " if intro[0] == "-" else "")
            lines = [f"{ind}{intro}", "", f"{pad}.. function:: fake_{self.name('q')}(a)"]
            if rng.random() < 0.5:
                lines.append(f"{pad}.. function:: fake_{self.name('q')}(b)")
            return [*lines, "", f"{pad}.. function:: {self.sig(self.name('f'))}", "", f"{ind}After.", ""]
        if choice == "under_text":
            # In RST a directive, a comment and a list need a blank line
            # before them: right under a line of text they are more text.
            name, sig = self.name("f"), self.sig(self.name("f"))
            form = rng.randrange(10)
            if form == 0:
                return [f"{ind}Text right above.", f"{ind}.. function:: {sig}", ""]
            if form == 1:  # and so is the line under that one
                return [f"{ind}Text right above.", f"{ind}.. function:: {sig}", f"{ind}.. function:: {name}(a)", ""]
            if form == 2:
                return [f"{ind}Text right above.", f"{ind}{rng.choice(['* ', '1. ', '#. '])}.. function:: {sig}", ""]
            if form == 3:  # what is indented under such text is a block quote, and real
                return [f"{ind}Text right above.", f"{ind}.. not a comment here", f"{ind}   .. function:: {sig}", ""]
            if form == 4:  # the text of a list item
                marker = rng.choice(["* ", "- ", "1. ", "#. ", "a. ", "(i) "])
                return [f"{ind}{marker}Item text.", f"{ind}{' ' * len(marker)}.. function:: {sig}", ""]
            if form == 5:  # a number with nothing of a list after it is text
                return [f"{ind}{rng.choice(['1. ', 'A. ', '(1) '])}Not an item.", f"{ind}.. function:: {sig}", ""]
            if form == 6:  # the text of a field, and of a line of a line block
                first = rng.choice([":field: text", "| a line", ":field:"])
                return [f"{ind}{first}", f"{ind}   .. function:: {sig}", ""]
            if form == 7:  # markup ends with its line: a block can start under it
                above = rng.choice([f".. function:: {name}(a)", ".. a comment", f".. _{self.name('target')}:",
                                    ":field: text", "| a line", "* item"])
                return [f"{ind}{above}", f"{ind}.. function:: {sig}", ""]
            if form == 8:
                # Under a table, with no blank line. A grid table: a simple
                # one with no blank line under it goes on to the next line
                # of "=" on the page, whatever stands between.
                return [*self.grid_table(ind, 0)[:-1], f"{ind}.. function:: {sig}", ""]
            return [f"{ind}Text that ends in colons::", f"{ind}.. function:: {name}(a)::", "",
                    *self.literal_fake(ind + "   "), f"{ind}.. function:: {sig}", ""]
        if choice == "arg_dir":  # a directive name used as another directive's argument
            return [f"{ind}.. rst:directive:: .. py:function:: fake_{self.name('arg')}(a)", "",
                    f"{ind}   Describes the directive.", ""]
        raise AssertionError(choice)

    def rst_page(self) -> str:
        rng = self.rng
        lines = [f"Page {self.tag}", "=" * (5 + len(self.tag)), ""]
        if rng.random() < 0.7:
            lines += [f".. module:: {rng.choice(MODULES)}", ""]
        for _ in range(rng.randint(2, 6)):
            lines += self.block("", rng.randint(0, 3))
            if rng.random() < 0.15:
                lines += ["Section", "-------", ""]
        return "\n".join(lines) + "\n"

    # --------------------------------------------------------------- MyST
    def md_directive(self, depth: int, length: int, in_class: bool = False, cls: str | None = None) -> list[str]:
        rng = self.rng
        kinds = ["function"] * 6 + ["class"] * 3 + ["exception", "py:function", "py:class", "method", "staticmethod",
                                                    "data", "attribute", "decorator", "property", "py:data"]
        if in_class:
            kinds = ["method"] * 6 + ["classmethod", "staticmethod", "py:method", "function", "class", "attribute",
                                      "attribute", "property", "decoratormethod", "py:attribute"]
        kind = rng.choice(kinds)
        bare = kind.removeprefix("py:")
        is_class = bare in ("class", "exception")
        other = bare in OTHER
        base = self.dotted(self.name("C" if is_class else "f"), cls, 0.3 if other else 0.12)
        char = rng.choice(["`"] * 3 + [":"] * 2 + ["~"])
        fence = char * length
        written = kind if rng.random() > 0.03 else rng.choice([kind.capitalize(), kind.upper()])
        gap = rng.choice([" "] * 12 + ["  ", "\t"])
        lines = [f"{fence}{{{written}}}{gap}{self.other_sig(bare, base) if other else self.sig(base)}"]
        yaml_block = False
        if rng.random() < 0.25:
            module = rng.choice(MODULES)
            # MyST reads the values as a restricted YAML: quotes around one
            # and a comment after it are not part of it.
            opt = rng.choice(["module: " + module, "no-index:", "no-index:" if other else "async:", "module:",
                              "module: None", f'module: "{module}"', f"module: '{module}'",
                              f"module: {module} # why"])
            if rng.random() < 0.3 and self.breaks:
                yaml_block = True
                key, _, value = opt.partition(":")
                lines += ["---", f"{key}: {value.strip() or 'true'}" if key != "module" or value.strip() else "module: ''", "---"]
            else:
                lines.append(":" + opt)
        if rng.random() < 0.1:
            # Right under the fence or a `:key:` option, a line that starts
            # with a colon is one more option (an unknown one), not a
            # field. After a `---` block it is a field.
            lines.append(f":param {rng.choice(['a', 'b', 'key'])}: {'a field' if yaml_block else 'an option'}")
        lines.append(f"Description of {base}.")
        if rng.random() < 0.06:
            # A heading in an object directive: MyST starts a section of the
            # document there, and shows the rest of the content in it. The
            # fields under it are then not the directive's.
            title = f"Heading {self.name('h')}"
            lines += ["", *rng.choice([[f"## {title}"], [f"# {title}"], [title, "---"], [title, "==="]]), ""]
        if rng.random() < 0.35:
            lines.append("")
            for p in rng.sample(["a", "b", "key", "other"], rng.randint(1, 2)):
                lines.append(f":param {p}: text")
        if depth > 0 and length > 3 and rng.random() < (0.7 if is_class else 0.5 if "." in base else 0.2):
            lines.append("")
            for _ in range(rng.randint(1, 2)):
                if is_class and rng.random() < 0.7:
                    lines += self.md_directive(depth - 1, length - 1, in_class=True, cls=base)
                else:
                    lines += self.md_block(depth - 1, length - 1)
        lines += [fence, ""]
        return lines

    def md_csv_table(self, depth: int, length: int) -> list[str]:
        """A ``{csv-table}`` with fences in its cells: MyST reads each cell
        as a small page of its own."""
        rng = self.rng
        fence = rng.choice(["`", "`", ":", "~"]) * length
        fmt: dict = {"delimiter": ",", "quotechar": '"', "doublequote": True}
        options = []
        if rng.random() < 0.2:
            fmt["delimiter"] = ";"
            options.append(rng.choice(['delim: ";"', "delim: ';'", "delim: ;"]))
        rows = []
        for _ in range(rng.randint(1, 3)):
            row = []
            for _ in range(rng.randint(1, 3)):
                kind = rng.random()
                if kind < 0.35:
                    row.append(rng.choice(["Cell text.", "text", ".. function:: fake_" + self.name("cell") + "(a)"]))
                elif kind < 0.75:  # a fence left open: the cell ends it
                    row.append(f"```{{{rng.choice(['function', 'method', 'class'])}}} "
                               f"{self.sig(self.dotted(self.name('f'), None, 0.15))}")
                else:  # a whole directive, on several lines of a quoted cell
                    row.append("\n".join(self.md_directive(0, 3)).rstrip("\n"))
            rows.append(row)
        if rng.random() < 0.25:
            header = self.csv_text([[rng.choice(["Name", "```{function} " + self.sig(self.name("f"))]), "Text"]], fmt)
            # The CSV text is one YAML value: in single quotes, with its own doubled.
            options.append("header: '" + header.replace("'", "''") + "'")
        lines = [f"{fence}{{csv-table}}{rng.choice([' A table', ''])}"]
        if options and rng.random() < 0.3 and self.breaks:
            lines += ["---", *options, "---"]
        else:
            lines += [":" + option for option in options]
            if options or rng.random() < 0.5:
                lines.append("")  # a row that starts with a colon would be an option
        lines += self.csv_text(rows, fmt).split("\n")
        return [*lines, fence, ""]

    def md_wrapped(self, depth: int, length: int, top: bool = True) -> list[str]:
        """A block inside a block of Markdown. MyST reads a fence in a block
        quote, in a list item, in a footnote, in a definition and in the
        body of a field, each of which has its own rule for which lines
        belong to it; it reads nothing in an HTML block or in indented code.
        Some of what is written here is a fence only if the lines before it
        allow one, which is what the readers have to agree on."""
        rng = self.rng
        roll = rng.random()
        if roll < 0.2 and depth > 0:
            inner = self.md_wrapped(depth - 1, length, top=False)
        elif roll < 0.85:
            inner = self.md_directive(min(depth, 1), max(length, 4))
        else:
            inner = self.md_block(0, 3)
            if any("{csv-table}" in line for line in inner):
                # Not a table: where the block keeps its fence from being
                # one, a row is text, and `{method} f(a);Cell text.` in it
                # is a signature that Sphinx rejects and sigdrift reads.
                inner = self.md_directive(0, max(length, 4))
        while inner and not inner[-1]:
            inner.pop()
        kinds = ["quote"] * 4 + ["item"] * 4 + ["item_text"] * 2 + ["footnote"] * 3 + ["definition"] * 3 + [
            "field"] * 3 + ["indent"] * 2 + ["after_text", "numbered_after_text", "after_quote", "after_table",
                            "after_link", "five_spaces", "tab"]
        if top:  # an older markdown-it ends these at a blank line when they are in a list item
            kinds += ["comment"] * 3 + ["html"] * 3
        kind = rng.choice(kinds)

        def indented(pad: str, lines: list[str]) -> list[str]:
            return [pad + line if line else "" for line in lines]

        if kind == "quote":
            mark = rng.choice(["> ", "> ", "> ", ">", ">  ", " > "])
            lines = [(mark + line).rstrip(" ") if line else mark.strip() for line in inner]
        elif kind in ("item", "item_text"):
            marker = rng.choice(["- ", "* ", "+ ", "1. ", "7) ", "10. ", "-   ", "2.  "])
            pad = " " * len(marker)
            if kind == "item":
                lines = [marker + inner[0], *indented(pad, inner[1:])]
            else:
                lines = [marker + "Item text.", "", *indented(pad, inner)]
        elif kind == "footnote":
            # MyST shows the first footnote of a name: nothing of a second one.
            label = rng.choice([self.name("fn")] * 4 + ["twice", "again"])
            lines = [f"[^{label}]: " + inner[0], *indented("    ", inner[1:])]
            if rng.random() < 0.3:
                lines = [f"[^{label}]: Footnote text.", "", *indented("    ", inner)]
        elif kind == "definition":
            marker = rng.choice([": ", ":   ", "~ "])
            lines = [f"Term {self.name('t')}", *([""] if rng.random() < 0.3 else []),
                     marker + inner[0], *indented(" " * len(marker), inner[1:])]
        elif kind == "field":
            name = rng.choice(["note", "meta data", "x"])
            if rng.random() < 0.5:  # the body is under the marker
                lines = [f":{name}:", *indented(" " * rng.choice([1, 2, 3]), inner)]
            else:
                # The body starts on the marker's line. If its other lines
                # start further left, the first line is not what it looks like.
                marker = f":{name}: "
                lines = [marker + inner[0], *indented(" " * rng.choice([len(marker), len(marker), 2]), inner[1:])]
        elif kind == "indent":  # four columns in, it is code
            lines = ["Text.", "", *indented(" " * rng.choice([1, 2, 3, 4, 4]), inner)]
        elif kind == "tab":
            lines = ["Text.", "", *indented("\t", inner)]
        elif kind == "five_spaces":  # the item's text starts one column after the marker: this is code in it
            lines = ["-     " + inner[0], *indented("  ", inner[1:])]
        elif kind == "after_text":  # a fence can interrupt a paragraph
            lines = ["Text right before.", *inner]
        elif kind == "numbered_after_text":  # a numbered list can, if it starts at 1
            marker = rng.choice(["1. ", "2. ", "7. ", "1) "])
            lines = ["Text right before.", marker + inner[0], *indented(" " * len(marker), inner[1:])]
        elif kind == "after_quote":  # and a fence ends a block quote
            lines = ["> Quoted text.", *inner]
        elif kind == "after_table":
            lines = ["| a | b |", "|---|---|", "| 1 | 2 |", *inner]
        elif kind == "after_link":  # after a link definition, a list can start at any number
            marker = rng.choice(["2. ", "7. "])
            lines = [rng.choice(["[link]: https://example.org", "[not a link", "[link]: <https://example.org> 'Title'"]),
                     marker + inner[0], *indented(" " * len(marker), inner[1:])]
        elif kind == "comment":  # an HTML comment ends where it says, blank lines or not
            lines = ["<!--", *inner, "-->"]
            if rng.random() < 0.3:
                lines = ["<!-- " + inner[0], *inner[1:], "-->"]
        else:  # an HTML block: up to a blank line for most tags, to the closing tag for some
            tag = rng.choice(["div", "div", "details", "span", "pre", "script", "table", "p"])
            lines = [f"<{tag}>", *inner, f"</{tag}>"]
        return [*lines, ""]

    def md_block(self, depth: int, length: int) -> list[str]:
        rng = self.rng
        choice = rng.choices(
            ["py", "para", "code", "module", "admon", "evalrst", "indented", "list", "comment", "target",
             "html", "quote", "div", "marker_fence", "inline_ticks", "unclosed", "literal_dir", "csvtable",
             "wrapped"],
            weights=[30, 10, 8, 6, 8, 8, 3, 5, 3, 2, 2, 2, 4, 4, 3, 3, 3, 4, 18],
        )[0]
        if (depth <= 0 or length <= 3) and choice == "admon":
            choice = "py"
        if choice == "wrapped":
            return self.md_wrapped(depth, length)
        if choice == "csvtable":
            return self.md_csv_table(depth, max(length, 3))
        if choice == "div":  # a colon fence with no directive: a container, its content is rendered
            fence = ":" * max(length, 4)
            return [fence + rng.choice(["", "box", " box"]), *self.md_directive(0, 3), fence, ""]
        if choice == "marker_fence":  # a fence that starts a list item
            marker = rng.choice(["- ", "* ", "1. ", "10. "])
            pad = " " * len(marker)
            if rng.random() < 0.5:
                return [f"{marker}```python", f"{pad}x = 1", f"{pad}```", "", *self.md_directive(0, 3)]
            name = self.name("f")
            return [f"{marker}```{{function}} {name}(a, b)", f"{pad}Text.", f"{pad}```", "", *self.md_directive(0, 3)]
        if choice == "inline_ticks":
            return ["```inline``` code at the start of a line, then text.", "", *self.md_directive(0, 3)]
        if choice == "unclosed":  # an inner code fence left open: the outer closing fence ends both
            outer = "`" * max(length, 4)
            inner = rng.choice(["```python", "~~~", "```"])
            return [f"{outer}{{note}}", "Text.", inner, "code", outer, "", *self.md_directive(0, 3)]
        if choice == "literal_dir":
            outer = "`" * max(length, 4)
            name = rng.choice(["parsed-literal", "code-block} python", "math", "line-block"])
            head = f"{outer}{{{name}" if "}" in name else f"{outer}{{{name}}}"
            return [head, f"```{{function}} fake_{self.name('pl')}(a)", "```", outer, "", *self.md_directive(0, 3)]
        if choice == "py":
            return self.md_directive(depth, max(length, 3))
        if choice == "para":
            return ["Some *text* with `code`.", ""]
        if choice == "code":
            fence = rng.choice(["```", "~~~"]) if length <= 4 else rng.choice(["```", "~~~", "````"])
            lang = rng.choice(["", "python", "rst", "{code-block} python", "{code} python", "{doctest}"])
            return [f"{fence}{lang}", f"```{{function}} fake_{self.name('code')}(a)" if len(fence) > 3 else
                    f".. function:: fake_{self.name('code')}(a)", "```" if len(fence) > 3 else "text", fence, ""]
        if choice == "module":
            kind = rng.choice(["py:module", "py:currentmodule", "module", "currentmodule"])
            return [f"```{{{kind}}} {rng.choice(MODULES * 3 + ['None'])}", "```", ""]
        if choice == "admon":
            fence = rng.choice(["`", ":"]) * length
            name = rng.choice(["note", "warning", "versionadded} 1.2", "admonition} Title", "seealso", "tip"])
            head = f"{fence}{{{name}" if "}" in name else f"{fence}{{{name}}}"
            if "}" not in name and rng.random() < 0.3:
                # A directive that takes no argument: text after its name
                # is the first line of its content, whatever it is.
                head += " First line."
                if fence[0] == ":" and rng.random() < 0.3:
                    head = f"{fence}{{{name}}} ```{{function}} {self.name('f')}(a, b)"
            lines = [head, "Text.", ""]
            for _ in range(rng.randint(1, 2)):
                lines += self.md_block(depth - 1, length - 1)
            return [*lines, fence, ""]
        if choice == "evalrst":
            fence = rng.choice(["```", "````", "~~~"])
            inner = Gen(self.rng, self.tag + "r", self.types, self.breaks)
            inner.n = self.n
            body = []
            for _ in range(rng.randint(1, 2)):
                body += inner.block("", 1)
            self.n = inner.n  # two blocks with the same target name stop docutils
            return [f"{fence}{{eval-rst}}", *body, fence, ""]
        if choice == "indented":
            return ["Paragraph.", "", f"    ```{{function}} fake_{self.name('ind')}(a)", "    ```", ""]
        if choice == "list":
            lines = ["- Item text.", ""]
            if rng.random() < 0.7:
                lines += ["  " + line if line else line for line in self.md_directive(0, 3)]
            return lines
        if choice == "comment":
            return [f"% a comment ```{{function}} fake_{self.name('c')}(a)", ""]
        if choice == "target":
            return [f"({self.name('label')})=", ""]
        if choice == "html":
            return ["<div>", "", "Text in a div.", "", "</div>", ""]
        if choice == "quote":
            return ["> A block quote.", ""]
        raise AssertionError(choice)

    def md_page(self) -> str:
        rng = self.rng
        lines = [f"# Page {self.tag}", ""]
        if rng.random() < 0.7:
            lines += [f"```{{py:module}} {rng.choice(MODULES)}", "```", ""]
        for _ in range(rng.randint(2, 6)):
            lines += self.md_block(rng.randint(0, 3), rng.choice([3, 4, 5, 6]))
        return "\n".join(lines) + "\n"



CONF = (
    "extensions = ['myst_parser']\n"
    "myst_enable_extensions = ['fieldlist', 'colon_fence', 'deflist']\n"
    "source_suffix = {'.rst': 'restructuredtext', '.md': 'markdown'}\n"
    "exclude_patterns = ['_build']\n"
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path, help="folder to write the pages, an index and a conf.py into")
    ap.add_argument("--rst", type=int, default=3000, help="RST pages to write (default 3000)")
    ap.add_argument("--md", type=int, default=2000, help="MyST pages to write (default 2000)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-type", action="store_true", help="leave out `.. type::`, new in Sphinx 7.4")
    ap.add_argument("--no-breaks", action="store_true",
                    help="leave out `---` option blocks, which can end up as a thematic break in a block: "
                         "docutils before 0.22 stops there")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    names = []
    for i in range(args.rst):
        tag = f"r{args.seed}x{i}"
        (args.out / f"{tag}.rst").write_text(
            Gen(rng, tag, not args.no_type, not args.no_breaks).rst_page(), encoding="utf-8"
        )
        names.append(tag)
    for i in range(args.md):
        tag = f"m{args.seed}x{i}"
        (args.out / f"{tag}.md").write_text(
            Gen(rng, tag, not args.no_type, not args.no_breaks).md_page(), encoding="utf-8"
        )
        names.append(tag)
    toctree = "".join(f"   {name}\n" for name in names)
    (args.out / "index.rst").write_text(f"Index\n=====\n\n.. toctree::\n\n{toctree}", encoding="utf-8")
    (args.out / "conf.py").write_text(CONF, encoding="utf-8")
    print(f"wrote {args.rst} RST and {args.md} MyST pages to {args.out}")


if __name__ == "__main__":
    main()
