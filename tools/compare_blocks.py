"""Compare sigdrift's Markdown block reader with markdown-it itself.

    python tools/compare_blocks.py [--count 20000] [--seed 1] [--lines 12] [--show 5]
    python tools/compare_blocks.py --file page.md

sigdrift.mdblocks finds the fences of a MyST page by following
markdown-it-py's block rules, the parser MyST uses. This writes random pages
out of everything those rules look at (markers of every kind, indents, tabs,
HTML, tables, link definitions) and checks that both find the same fences,
footnote definitions, targets and top-level fields and headings on each: half of the
pages are lines of random pieces, half keep to the blocks they open, as
real pages do.

The reference is the parser MyST builds, with the ``colon_fence``,
``fieldlist`` and ``deflist`` extensions, which is what the command line
assumes. Two kinds of page are left out, and counted: one markdown-it itself
fails on (up to 4.3, an IndexError on some pages that end without a
newline), and one it reads wrongly: where a field's text follows a tab in
the first line of a page, it takes characters from the end of the page for
the start of that line.

Any difference is a bug in the port, or a markdown-it-py or mdit-py-plugins
that is not the one the port follows (4.4 and 0.8; docs/reference.md lists
what older ones read differently, and a newer one may change a rule again):
the exit status is then 1. ``--file`` prints what each finds in one page.
The same seed gives the same pages.

Run it with a Python that has myst-parser. Set SIGDRIFT_SRC=/path/to/sigdrift/src
to test an unreleased checkout.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
import traceback
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])

from markdown_it.renderer import RendererHTML  # noqa: E402
from myst_parser.config.main import MdParserConfig  # noqa: E402
from myst_parser.parsers.mdit import create_md_parser  # noqa: E402

from sigdrift import mdblocks  # noqa: E402
from sigdrift.mdblocks import Block, Fence, Field, Footnote, Heading, Target, blocks  # noqa: E402

MD = create_md_parser(MdParserConfig(enable_extensions=["colon_fence", "fieldlist", "deflist"]), RendererHTML)

PREFIXES = [
    "", "", "", "", "> ", ">", ">  ", "> > ", "- ", "* ", "+ ", "1. ", "2. ", "10) ", "1) ", "  ", "    ", "\t", "   ",
    "     ", "[^a]: ", "[^b]:", "[^a]:     ", ": ", "~ ", ":a: ", ":b:", ":a:    ", "-     ", ">\t", " > ", "-\t", " - ",
    "  - ", "   1. ", ":   ", "~   ", "> - ", "- > ", " ", "      ", ":param x: ", "  : ", ">    ",
]
CONTENTS = [
    "```", "```{function} f()", "````", "```python", "~~~", "~~~{note}", "~~~~", ":::", ":::{class} A", "::::",
    ":::{note} text", "text", "text", "more text", "", "", "", "-->", "</div>", "<div>", "<span>", "<pre>", "</pre>",
    "<!-- c", "<!-- c -->", "---", "===", "***", "+++", "(t)=", "| a | b |", "|---|---|", "a | b", "-|-", ":-:|:-:",
    "[x]: /url", "[x]: /url 'title'", "[x]:", "/url", "\"title\"", "'title", "title'", "# h", "####### h", "#", "Term",
    "...", "a--", "----", "<?php", "?>", "<!X", "<![CDATA[", "]]>", "\\", "[", "]", "[x", "y]: /u", "<a href='x'>",
    "</a>", "1.", "-", "*", "+", "_ _ _", "- - -", "* * *", "+ + +", "%", "% c", "`x`", "``` x ` y", ":", "~", "::",
    ":a:", ":a: b", "[^c]: d", "[^c]", "\x0c(t)=", "<script>", "</script>", "<DIV", "</p>", "<p", "3. x", "1986. y",
    "- [ ] t", "[!NOTE]", "$$", "{#id}", "+++ x", "(a)= b", "<b>x</b>", "<br/>", "<x-y z='1'>", "javascript:x",
    "[j]: javascript:x", "[e]: <>", "[e]: <a b> \"t\" x", "[p]: (a(b)c)", "[m]: /u \"t", "t\"", "  ", "\t",
    # Link definitions: escapes, entities, titles of each kind, a label over two lines.
    "[k]: JavaScript:x", "[k]: &#106;avascript:x", "[k]: java\\script:x", "[k]: data:image/png;base64,x",
    "[k]: data:text/html,x", "[k]: file:///x", "[k]: <javascript:x>", "[k]: /u (t)", "[k]: /u (t", "[k]: /u 't' x",
    "[k]: /u\\ x", "[k]: /u\\", "[ ]: /u", "[k\\]]: /u", "[k]: /u \"\"", "[k]: /u \"\" x", "[k]:\t/u", "[k]: (", "[k]: )",
    "[k]: a(b", "[k]: \x7f", "[k] : /u", "[k]:/u", "[k", "l]: /u", "[k]: <a\\>b>", "(t", "t)", "'", "\"",
    # Lists: long numbers, zero, other markers, an item with no text.
    "123456789. x", "1234567890. x", "0. x", "1.x", "1 . x", "-x", "+ x", "* [x]", "1)", "2)", "-\tx", "1.\tx",
    # Fences: long ones, a closing one with text or spaces, colons with a name.
    "`````", "~~~~~", ":::::", "``` ", "~~~ x", ":::x", ":::{x} y", "``", "~~", "::: ", "~~~{function} g()", "```{eval-rst}",
    # HTML: every kind of block, tags in capitals, a tag that is closed at once.
    "<style>", "</style>", "<textarea>", "</textarea>", "<?", "<!DOCTYPE html>", "<!doctype html>", "<![CDATA[x]]>", "<h1>",
    "<table>", "<li>", "<DIV>", "<div/>", "</div >", "<div class=x>", "<div class='x'", "<pre>x</pre>", "<pre", "<PRE>",
    "<!--x-->", "<!---->", "<!--->", "-->x", "<source>", "<search>", "<a>", "<a b>", "<a b=c d>", "</a>", "<1>", "< a>",
    # Tables and headings: escaped pipes, a delimiter row of each kind, a closing sequence.
    "a \\| b | c", "\\| a", "a \\|", "| a", "a |", ":--|--:", "|:-:|", "- | -", "--|", "|", "||", "| - |", "# h #", "## h ##",
    "#\th", "#h", "====", "= =", "- -", "--", "=", "___", "_ _", "***x", "+ + + +", "++", "(a)=", "()=", "( )=", "(a)= ",
    # White space that is no space to markdown-it.
    "\xa0", "\xa0(t)=", "\x0b", "\u2028", "a\xa0| b", "\u3000```", "\xa0- x",
]
SUFFIXES = ["", "", "", "", "", " ", "  ", "\t", " x"]


CONTAINERS = ["> ", ">", "- ", "* ", "1. ", "2) ", "-   ", "[^a]: ", ": ", "~ ", ":f: ", ":long name: ", "  ", "    "]


def nested_page(rng: random.Random, max_lines: int) -> str:
    """Lines that keep to the blocks they are in, most of the time: a stack
    of open containers, each with the prefix its later lines need."""
    lines = []
    stack = []  # (first-line prefix, later-line prefix)
    for _ in range(rng.randint(1, max_lines)):
        roll = rng.random()
        opened = ""
        if roll < 0.25 and len(stack) < 6:
            marker = rng.choice(CONTAINERS)
            if marker.startswith(">"):
                later = marker
            elif marker.startswith("[^"):
                later = "    "
            elif marker.startswith(":") and len(marker) > 2:
                later = " " * rng.choice((1, 2, 3, len(marker)))
            else:
                later = " " * len(marker)
            opened = marker
            stack.append(later)
        elif roll < 0.40 and stack:
            del stack[rng.randrange(len(stack)) :]
        prefix = "".join(stack[:-1] if opened else stack)
        if rng.random() < 0.08:
            prefix = prefix[: rng.randrange(len(prefix) + 1)]  # a lazy or outdented line
        if rng.random() < 0.05:
            prefix += rng.choice((" ", "  ", "    "))
        content = rng.choice(CONTENTS) if rng.random() < 0.8 else ""
        lines.append((prefix + opened + content + rng.choice(SUFFIXES)) if (content or opened or rng.random() < 0.5) else "")
    text = "\n".join(lines)
    return text + rng.choice(("\n", "\n", "", "\n\n"))


def page(rng: random.Random, max_lines: int) -> str:
    """A random page: half of them keep to the blocks they open."""
    if rng.random() < 0.5:
        return nested_page(rng, max_lines)
    lines = []
    for _ in range(rng.randint(1, max_lines)):
        line = "".join(rng.choice(PREFIXES) for _ in range(rng.choice((0, 0, 1, 1, 1, 2, 2, 3))))
        line += rng.choice(CONTENTS) + rng.choice(SUFFIXES)
        lines.append(line)
    text = "\n".join(lines)
    return text + rng.choice(("\n", "\n", "", "\n\n"))


def reference(text: str) -> list[Block]:
    """What markdown-it finds in ``text``, as sigdrift.mdblocks would say it."""
    out: list[Block] = []
    footnotes = [0]
    count = 0
    in_fields = False
    tokens = MD.parse(text)
    for i, token in enumerate(tokens):
        kind = token.type
        if kind == "footnote_reference_open":
            count += 1
            out.append(Footnote(count, footnotes[-1], token.meta["label"]))
            footnotes.append(count)
        elif kind == "footnote_reference_close":
            footnotes.pop()
        elif kind in ("fence", "colon_fence"):
            content = token.content
            lines = content.split("\n")
            if content.endswith("\n") or not content:
                lines.pop()
            out.append(
                Fence(token.map[0], token.map[1], token.markup[0], token.info, lines, footnotes[-1], token.level)
            )
        elif kind == "myst_target":
            out.append(Target(token.content, footnotes[-1]))
        elif kind == "heading_open" and token.level == 0:
            out.append(Heading(token.map[0]))
        elif kind == "field_list_open" and token.level == 0:
            in_fields = True
        elif kind == "field_list_close" and token.level == 0:
            in_fields = False
        elif kind == "fieldlist_name_open" and token.level == 1 and in_fields:
            out.append(Field(token.map[0], tokens[i + 1].content))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--count", type=int, default=20000, help="how many pages to compare (default 20000)")
    ap.add_argument("--lines", type=int, default=12, help="the most lines a page has (default 12)")
    ap.add_argument("--show", type=int, default=5, help="how many differing pages to print (default 5)")
    ap.add_argument("--file", type=Path, help="print what each finds in this one page, and stop")
    args = ap.parse_args()
    if args.file:
        text = args.file.read_bytes().decode("utf-8")
        print("markdown-it:", *reference(text), sep="\n  ")
        print("sigdrift:", *blocks(text), sep="\n  ")
        return
    rng = random.Random(args.seed)
    differ = failed = unparsed = shown = 0
    started = time.monotonic()
    for _ in range(args.count):
        text = page(rng, args.lines)
        try:
            want = reference(text)
        except Exception:  # markdown-it itself fails on this page
            unparsed += 1
            want = None
        try:
            state = mdblocks._State(text)
            state.tokenize(0, state.line_max)
            got = state.out
            if state.misread_by_markdown_it:
                unparsed += 1
                want = None
        except Exception:
            failed += 1
            if shown < args.show:
                shown += 1
                print("sigdrift fails on", repr(text))
                traceback.print_exc()
            continue
        if want is not None and got != want:
            differ += 1
            if shown < args.show:
                shown += 1
                print("=" * 70)
                print(repr(text))
                print("markdown-it:", *want, sep="\n  ")
                print("sigdrift:", *got, sep="\n  ")
    print(
        f"{args.count} pages: {differ} read differently, {failed} that sigdrift fails on "
        f"({unparsed} left out, that markdown-it fails on or reads wrongly), {time.monotonic() - started:.0f}s"
    )
    if differ or failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
