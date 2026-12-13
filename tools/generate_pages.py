"""Generate docs pages that put Python directives in every kind of place.

    python tools/generate_pages.py OUT_DIR [--rst 3000] [--md 2000] [--seed 1]
    python tools/compare_readers.py OUT_DIR

Each page nests ``.. function::``, ``.. class::`` and the other directives in
lists, tables, admonitions, block quotes, footnotes, comments, literal blocks,
doctest blocks and (in MyST) fences of every kind, next to example text that
only looks like a directive. Building the pages with Sphinx and comparing what
it read with what sigdrift's parsers read (``compare_readers.py``) shows every
construct the command line reads differently from Sphinx: the pages are valid,
so the two should agree on all of them.

``--quirks`` also writes the two constructs where Sphinx's own naming is
surprising and the parsers deliberately differ (docs/validation.md,
"Generated pages"); without it, every difference is a parser bug. One of the
two is a dotted name's prefix, which Sphinx drops once a directive nested
under it ends: without ``--quirks`` a directive with a dotted name gets one
nested Python directive at most, the last thing in it.

The same seed always writes the same pages.
"""

from __future__ import annotations

import argparse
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
# Directives whose content is literal text. (A `csv-table` is the exception:
# docutils parses each cell. The comma in the example signature written into
# it splits that across two cells, so Sphinx finds no signature there; a
# directive the parsers would have to read is never written into one.)
LITERAL = ["productionlist", "math", "raw:: html", "parsed-literal", "code-block:: python", "code:: python",
           "sourcecode:: python", "line-block", "csv-table:: T"]


class Gen:
    """One page's worth of blocks; ``tag`` keeps its names unique."""

    def __init__(self, rng: random.Random, tag: str, quirks: bool = False):
        self.rng, self.tag, self.n, self.quirks = rng, tag, 0, quirks
        #: How many Python directives the block being written is inside.
        self.in_py = 0
        #: Above zero while writing what comes before the one Python directive
        #: nested under a dotted name: no block may hold a Python directive.
        self.no_py = 0
        #: The fence character of the MyST directive being filled, if no
        #: block in it may close it early (see md_directive).
        self.keep_open: str | None = None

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

    def py_directive(self, ind: str, depth: int, in_class: bool = False, cls: str | None = None,
                     chain: bool = False) -> list[str]:
        """A Python directive. ``cls`` is the class it is written in, and
        ``chain`` says it is the one directive nested under a dotted name."""
        rng = self.rng
        kinds = ["function"] * 6 + ["class"] * 3 + ["exception", "method", "classmethod", "staticmethod",
                                                    "py:function", "py:class", "py:method", "data", "attribute",
                                                    "decorator", "property", "type", "py:data", "py:decorator"]
        if in_class:
            kinds = ["method"] * 6 + ["classmethod", "staticmethod", "py:method", "function", "class", "attribute",
                                      "attribute", "property", "decoratormethod", "data", "py:attribute"]
        kind = rng.choice(kinds)
        bare = kind.removeprefix("py:")
        is_class = bare in ("class", "exception")
        other = bare in OTHER
        # Real docs often give an attribute its class in the name.
        base = self.dotted(self.name("C" if is_class else "f"), cls, 0.3 if other else 0.12)
        names = [base]
        colons = rng.choice(["::"] * 12 + [" ::"])
        gap = rng.choice([" "] * 10 + ["  ", "\t"])
        first = self.other_sig(bare, base) if other else self.sig(base)
        lines = [f"{ind}..{gap}{kind}{colons} {first}"]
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
                lines.append("")
                for p in rng.sample(["a", "b", "key", "other", "args"], rng.randint(1, 3)):
                    lines.append(f"{body_ind}{rng.choice([':param', ':param int', ':type', ':keyword', ':arg', ':parameter'])} {p}: text")
                if rng.random() < 0.5:
                    lines.append(f"{body_ind}:returns: something")
                    lines.append(f"{body_ind}:rtype: int")
            # Sphinx drops a dotted name's prefix once a directive nested in
            # a method, a function or an attribute ends (more than one is
            # only written with --quirks). So under a dotted name comes one
            # Python directive at most, as the last thing there, and the same
            # holds for every directive on the way down to it. A class starts
            # afresh: Sphinx puts its own name back after each directive in it.
            one = not is_class and not self.quirks and (chain or any("." in name for name in names))
            if depth > 0 and rng.random() < (0.7 if is_class else 0.5 if one else 0.25):
                lines.append("")
                self.in_py += 1
                if one:
                    self.no_py += 1
                    for _ in range(rng.randint(0, 2)):
                        lines += self.block(body_ind, depth - 1)
                        lines.append("")
                    self.no_py -= 1
                    lines += self.last_py(body_ind, depth - 1)
                    lines.append("")
                else:
                    for _ in range(rng.randint(1, 3)):
                        if is_class and rng.random() < 0.7:
                            lines += self.py_directive(body_ind, depth - 1, in_class=True, cls=names[-1])
                        else:
                            lines += self.block(body_ind, depth - 1)
                        lines.append("")
                self.in_py -= 1
        lines.append("")
        return lines

    def last_py(self, ind: str, depth: int) -> list[str]:
        """The one Python directive under a dotted name, alone or inside
        something else that has content."""
        wrap = self.rng.choice(["none"] * 5 + ["note", "bullet", "quote", "deflist"])
        if wrap == "note":
            return [f"{ind}.. note::", "", *self.py_directive(ind + "   ", depth, chain=True)]
        if wrap == "bullet":
            return [f"{ind}* Item text.", "", *self.py_directive(ind + "  ", depth, chain=True)]
        if wrap == "quote":
            return [f"{ind}Paragraph before a block quote.", "", *self.py_directive(ind + "    ", depth, chain=True)]
        if wrap == "deflist":
            return [f"{ind}term", f"{ind}   Definition text.", "", *self.py_directive(ind + "   ", depth, chain=True)]
        return self.py_directive(ind, depth, chain=True)

    def literal_fake(self, ind: str) -> list[str]:
        """Example text that looks like a directive: must never be read."""
        return [f"{ind}.. function:: fake_{self.name('lit')}(a, b)", "", f"{ind}   :param a: x", ""]

    def block(self, ind: str, depth: int) -> list[str]:
        rng = self.rng
        choice = rng.choices(
            ["py", "para", "literal", "module", "admon", "bullet", "enum", "deflist", "quote", "comment",
             "target", "footnote", "subst", "fieldlist", "lineblock", "listtable", "doctest", "transition",
             "optionlist", "gridtable", "marker_dir", "quoted_literal", "empty_comment", "arg_dir"],
            weights=[30, 10, 8, 6, 12, 8, 4, 4, 5, 5, 2, 2, 2, 2, 2, 3, 2, 1, 1, 1, 4, 1, 2, 3],
        )[0]
        if depth <= 0 and choice in ("admon", "bullet", "enum", "deflist", "quote", "listtable", "footnote"):
            choice = "py"
        if self.no_py and choice in ("py", "marker_dir", "listtable"):
            choice = "para"
        if choice == "module" and self.in_py and not self.quirks:
            # Sphinx undoes a module set inside a directive with a `:module:`
            # option when that directive ends: only written with --quirks.
            choice = "para"
        if choice == "py":
            return self.py_directive(ind, depth)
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
            if self.no_py and name.startswith("csv-table"):
                # Even a directive Sphinx cannot read ends a dotted name's
                # prefix, and the one in a cell of this table is run.
                name = "parsed-literal"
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
            return [f"{ind}.. _{self.name('target')}:", "", *self.block(ind, depth - 1)]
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
            return [f"{ind}+------+------+", f"{ind}| a    | b    |", f"{ind}+------+------+", ""]
        if choice == "quoted_literal":
            return [f"{ind}Quoted::", "", f"{ind}> .. function:: fake_{self.name('q')}(a)", f"{ind}> more", "",
                    f"{ind}After.", ""]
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
    def md_directive(self, depth: int, length: int, in_class: bool = False, cls: str | None = None,
                     chain: bool = False) -> list[str]:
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
        lines = [f"{fence}{{{kind}}} {self.other_sig(bare, base) if other else self.sig(base)}"]
        if rng.random() < 0.2:
            opt = rng.choice(["module: " + rng.choice(MODULES), "no-index:", "no-index:" if other else "async:",
                              "module:", "module: None"])
            if rng.random() < 0.3:
                key, _, value = opt.partition(":")
                lines += ["---", f"{key}: {value.strip() or 'true'}" if key != "module" or value.strip() else "module: ''", "---"]
            else:
                lines.append(f":{opt}" if opt.endswith(":") else ":" + opt.replace(": ", ": ", 1))
        lines.append(f"Description of {base}.")
        if rng.random() < 0.35:
            lines.append("")
            for p in rng.sample(["a", "b", "key", "other"], rng.randint(1, 2)):
                lines.append(f":param {p}: text")
        # As in py_directive: one Python directive at most under a dotted name.
        one = not is_class and not self.quirks and (chain or "." in base)
        if depth > 0 and length > 3 and rng.random() < (0.7 if is_class else 0.5 if one else 0.2):
            lines.append("")
            self.in_py += 1
            # Some blocks end with a fence four characters long, which also
            # closes a directive of that length around them: what follows
            # then lands outside it. Under a dotted name that would be a
            # second Python directive, so there this directive stays open.
            outer_keep_open, self.keep_open = self.keep_open, char if chain and length == 4 else None
            if one:
                self.no_py += 1
                for _ in range(rng.randint(0, 1)):
                    lines += self.md_block(depth - 1, length - 1)
                self.no_py -= 1
                lines += self.last_md(depth - 1, length - 1)
            else:
                for _ in range(rng.randint(1, 2)):
                    if is_class and rng.random() < 0.7:
                        lines += self.md_directive(depth - 1, length - 1, in_class=True, cls=base)
                    else:
                        lines += self.md_block(depth - 1, length - 1)
            self.keep_open = outer_keep_open
            self.in_py -= 1
        lines += [fence, ""]
        return lines

    def last_md(self, depth: int, length: int) -> list[str]:
        """The one Python directive under a dotted name: a fence, alone or in
        an admonition, or an RST directive in an ``{eval-rst}`` block."""
        wrap = self.rng.choice(["none"] * 4 + ["note", "evalrst", "evalrst"])
        if wrap == "note" and length > 3:
            fence = self.rng.choice(["`", ":"]) * length
            return [f"{fence}{{note}}", "Text.", "", *self.md_directive(depth, length - 1, chain=True), fence, ""]
        if wrap == "evalrst":
            inner = Gen(self.rng, self.tag + "r", self.quirks)
            inner.n, inner.in_py = self.n, self.in_py
            body = inner.py_directive("", min(depth, 1), chain=True)
            self.n = inner.n
            return ["```{eval-rst}", *body, "```", ""]
        return self.md_directive(depth, length, chain=True)

    def md_block(self, depth: int, length: int) -> list[str]:
        rng = self.rng
        choice = rng.choices(
            ["py", "para", "code", "module", "admon", "evalrst", "indented", "list", "comment", "target",
             "html", "quote", "div", "marker_fence", "inline_ticks", "unclosed", "literal_dir"],
            weights=[30, 10, 8, 6, 8, 8, 3, 5, 3, 2, 2, 2, 4, 4, 3, 3, 3],
        )[0]
        if (depth <= 0 or length <= 3) and choice == "admon":
            choice = "py"
        if self.no_py and choice in ("py", "div", "marker_fence", "inline_ticks", "unclosed", "literal_dir", "list"):
            choice = "para"
        if (self.keep_open == "`" and choice in ("unclosed", "literal_dir")) or (self.keep_open == ":" and choice == "div"):
            choice = "para"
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
        if choice == "module" and self.in_py and not self.quirks:
            choice = "para"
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
            lines = [head, "Text.", ""]
            for _ in range(rng.randint(1, 2)):
                lines += self.md_block(depth - 1, length - 1)
            return [*lines, fence, ""]
        if choice == "evalrst":
            fence = rng.choice(["```", "````", "~~~"])
            if self.keep_open == "`":
                fence = "```"
            inner = Gen(self.rng, self.tag + "r", self.quirks)
            inner.n, inner.in_py, inner.no_py = self.n, self.in_py, self.no_py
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
    "myst_enable_extensions = ['fieldlist', 'colon_fence']\n"
    "source_suffix = {'.rst': 'restructuredtext', '.md': 'markdown'}\n"
    "exclude_patterns = ['_build']\n"
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path, help="folder to write the pages, an index and a conf.py into")
    ap.add_argument("--rst", type=int, default=3000, help="RST pages to write (default 3000)")
    ap.add_argument("--md", type=int, default=2000, help="MyST pages to write (default 2000)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--quirks", action="store_true", help="also write the constructs Sphinx names surprisingly")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    names = []
    for i in range(args.rst):
        tag = f"r{args.seed}x{i}"
        (args.out / f"{tag}.rst").write_text(Gen(rng, tag, args.quirks).rst_page(), encoding="utf-8")
        names.append(tag)
    for i in range(args.md):
        tag = f"m{args.seed}x{i}"
        (args.out / f"{tag}.md").write_text(Gen(rng, tag, args.quirks).md_page(), encoding="utf-8")
        names.append(tag)
    toctree = "".join(f"   {name}\n" for name in names)
    (args.out / "index.rst").write_text(f"Index\n=====\n\n.. toctree::\n\n{toctree}", encoding="utf-8")
    (args.out / "conf.py").write_text(CONF, encoding="utf-8")
    print(f"wrote {args.rst} RST and {args.md} MyST pages to {args.out}")


if __name__ == "__main__":
    main()
