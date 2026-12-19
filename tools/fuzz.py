"""Feed the parsers and the checker damaged pages; report any that crash or crawl.

    python tools/fuzz.py [--seconds 60] [--jobs 4] [--seed 1] [--out fuzz-failures]
    python tools/fuzz.py --corpus path/to/docs        # also start from real pages
    python tools/fuzz.py --replay fuzz-failures/rst-IndexError-1a2b3c4d/input.rst

Each input is a page with a few random edits. The pages come from
generate_pages.py, which writes every construct the parsers know, from a
small .po generator, and from any --corpus folders of real docs. The edits
drop, repeat, indent and splice lines, stretch one character into a long
run, and insert text that has broken a parser before: a field with no name,
a fence on a list marker, a form feed.

An RST or MyST input goes through its parser, the parameter parser and the
checker (against a few standard-library callables). A .po input goes through
the .po reader and the translation check. An input fails if it

- raises anything but the errors the command line reports as bad input;
- takes longer than --slow seconds (a pattern that backtracks: such inputs
  take hundreds of times longer than the rest; a time near the limit is
  measured twice more, so that a busy machine doesn't count);
- runs past --hang seconds, when it is stopped.

Each failing input is saved under --out with its traceback, one per kind of
failure, and the exit status is 1. --replay runs one saved input again. The
same seed gives the same inputs.

Set SIGDRIFT_SRC=/path/to/sigdrift/src to test an unreleased checkout.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import zlib
from pathlib import Path

if os.environ.get("SIGDRIFT_SRC"):
    sys.path.insert(0, os.environ["SIGDRIFT_SRC"])
sys.path.insert(0, str(Path(__file__).parent))

from generate_pages import Gen  # noqa: E402

from sigdrift.check import ALL_CODES, Resolver, check_signatures  # noqa: E402
from sigdrift.params import ParseError, parse_params  # noqa: E402
from sigdrift.sources import parse_doc  # noqa: E402
from sigdrift.translations import (  # noqa: E402
    TranslationError,
    check_message,
    emphasized,
    kept,
    parse_po,
    read_po,
)

#: Real callables to check a damaged signature against: importing them has no
#: side effects, and between them they have every kind of parameter.
CALLABLES = [
    ("json", "dumps"), ("textwrap", "wrap"), ("os.path", "join"), ("collections", "OrderedDict"),
    ("functools", "partial"), ("re", "sub"), ("dataclasses", "field"), ("pathlib", "Path.glob"),
    ("builtins", "print"), ("builtins", "dict"), ("operator", "attrgetter"), ("itertools", "count"),
]
#: One resolver for the whole run: it imports each module once.
RESOLVER = Resolver()
#: Parameter names the .po seeds emphasize.
NAMES = {"a", "b", "key", "args", "path"}

#: Text to insert. The first rows are markup; the rest each broke a parser
#: once (see "Bugs this found" in docs/validation.md).
TOKENS = [
    "::", "..", " ", "\t", "(", ")", "[", "]", "{", "}", ",", "=", "*", "**", "/", "\\", "`", "'", '"', "|",
    ".. function:: ", ".. method:: ", ".. class:: ", ".. py:function:: ", ".. module:: ", ".. currentmodule:: ",
    ":param ", ":param x: ", ":type ", ":module:", ".. sigdrift: ignore", "*x*", "``", "->", "lambda x: (", "#", ":",
    "```{py:function} ", "```", "~~~", ":::", "````", "{eval-rst}", "```{eval-rst}", ":::{eval-rst}", "```{note}",
    "msgid ", "msgstr ", 'msgstr[0] ""', "#, fuzzy", "#~ ", "msgctxt ", "msgid_plural ",
    chr(0xFEFF), "\r", "\x00", "\xa0", "é", "λ",
    # A field with no name; long runs of spaces after a field or an ignore comment.
    ":param  :", ":type \t:", ":param" + " " * 2000 + "x", ":param x" + " " * 2000 + "y",
    "% sigdrift: ignore" + " " * 2000 + "x", "<!-- sigdrift: ignore", "-->", ".. sigdrift: ignore" + " " * 2000 + "x",
    # Characters str.splitlines() treats as line endings.
    "\x0c", "\x0b", "\x1c", "\x85", chr(0x2028), chr(0x2029),
    # Fences where CommonMark allows them and where it doesn't.
    "- ```", "1. ```", "10. ```{function} f(a)", "```x```", "    ```", "> ```", "> ",
    # Blocks whose content is text, and markup with a body.
    ">>> ", ".. [1] ", ".. [#f] ", ".. line-block::", ".. note:: Write::", ".. _target:", ".. |sub| replace:: x",
    # CSV tables, whose cells are read as pages of their own, and their options.
    ".. csv-table::", "```{csv-table}", ":delim: ;", ":delim: tab", ":delim: 0x3b", ":delim: ab", ":quote: '",
    ":escape: \\", ":keepspace:", ':header: "a", "b"', ":file: x.csv", '""', '", "', '"\n', "\n\n",
    # Tables, whose cells are read as pages of their own: borders, edges, corners.
    "+---+---+", "+===+===+", "+-", "-+", "| ", " |", "+", "|", "=====  =====", "-----  -----", "=====", "-----",
    "+" + "-+" * 40, "| .. function:: f(a) |", "* +---+", ".. table::", ".. list-table::",
    # The blocks of Markdown a fence can be in, and those that hide one: a block quote, list
    # items, a footnote, a definition, a field, HTML, a table, a link definition.
    "> ", ">", "> > ", "- ", "1. ", "2) ", "-     ", "[^a]: ", "[^a]:", "Term\n: ", "~ ", ":field: ", ":field:\n   ",
    "<!--", "-->", "<div>", "</div>", "<pre>", "</pre>", "<span>", "(target)=", "| a | b |\n|---|---|", "[x]: /url",
    "[x", "+++", "% comment", "    ", "\t", "> ```{function} f(a)", "[^a]: ```{function} f(a)", ": ```{function} f(a)",
    ":::{note} :::{function} f(a)", "```{Function} f(a)", "~~~{note} first line", "---\n k: v\n--- text",
    # A block quote directive, where an attribution is text and ends the quote.
    "````{epigraph}", ":::{pull-quote}", "~~~{highlights} text", "\n\n-- Someone\n", "\n\n\u2014 ", "--- x\n ",
    # MyST options: a `---` block, quoted values, a comment, no space after the colon.
    "---", ':module: "x" y', ":module: 'x'", ":module:x", ":module: x # y", "module: |",
    # .po headers.
    "charset=undefined", "charset=idna", "charset=utf-16", "charset=latin-1", "charset=CHARSET",
    # Deep nesting and unbalanced text.
    "``" * 40, "*" * 30, "[" * 50, "(" * 50, "=" * 20, " " * 400, "\t" * 60,
]


class Hang(Exception):
    """Raised by the alarm when one input runs past --hang seconds."""


def install_alarm() -> None:
    """Make the alarm that ``timed`` sets raise Hang (not on Windows, which
    has no alarms: an input that hangs there hangs the run)."""
    if hasattr(signal, "SIGALRM"):
        def on_alarm(signum, frame):
            raise Hang

        signal.signal(signal.SIGALRM, on_alarm)


def po_page(rng: random.Random) -> str:
    """A small .po file whose messages name parameters, kept or changed."""
    out = ['msgid ""\nmsgstr ""\n"Project-Id-Version: x\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n']
    for i in range(rng.randint(3, 12)):
        name = rng.choice(sorted(NAMES))
        english = rng.choice([
            f"Use *{name}* to do it.", f"If *{name}* is ``None``, the default applies.",
            f"The *{name}* argument and the *other* one.", "No parameter here.",
        ])
        translated = rng.choice([
            english, english.replace(f"*{name}*", "*nom*"), english.replace(f"*{name}*", f"``{name}``"),
            "", "Une traduction sans le nom.",
        ])
        if rng.random() < 0.15:
            out.append("#, fuzzy\n")
        if rng.random() < 0.2:
            out.append(f"#: ../../library/page.rst:{i}\n")
        if rng.random() < 0.1:
            out.append('msgctxt "context"\n')
        shape = rng.random()
        if shape < 0.15:
            out.append(f'msgid "{english}"\nmsgid_plural "{english}s"\nmsgstr[0] "{translated}"\nmsgstr[1] "{translated}"\n\n')
        elif shape < 0.35:
            out.append(f'msgid ""\n"{english[:10]}"\n"{english[10:]}"\nmsgstr ""\n"{translated}"\n\n')
        else:
            out.append(f'msgid "{english}"\nmsgstr "{translated}"\n\n')
    if rng.random() < 0.3:
        out.append('#~ msgid "Old *a*."\n#~ msgstr "Ancien *a*."\n')
    return "".join(out)


def seed_pages(rng: random.Random, corpus: list[Path]) -> list[tuple[str, str]]:
    """``(kind, text)`` for every page to start from; kind is rst, md or po."""
    pages = [("rst", Gen(rng, f"r{i}").rst_page()) for i in range(150)]
    pages += [("md", Gen(rng, f"m{i}").md_page()) for i in range(100)]
    pages += [("po", po_page(rng)) for _ in range(40)]
    kinds = {".rst": "rst", ".txt": "rst", ".md": "md", ".po": "po"}
    for folder in corpus:
        for path in sorted(folder.rglob("*")):
            if path.suffix in kinds and path.is_file():
                try:
                    pages.append((kinds[path.suffix], path.read_text(encoding="utf-8", errors="replace")))
                except OSError:
                    continue
    return pages


def mutate(rng: random.Random, text: str, pages: list[tuple[str, str]]) -> str:
    lines = text.split("\n")
    if len(lines) > 80:  # a window of a long page, so that every part gets its turn
        start = rng.randrange(len(lines) - 40)
        lines = lines[start : start + rng.randint(5, 80)]
    for _ in range(rng.randint(1, 8)):
        if not lines:
            lines = [rng.choice(TOKENS)]
        i = rng.randrange(len(lines))
        line = lines[i]
        op = rng.randrange(12)
        if op == 0:
            del lines[i]
        elif op == 1:
            lines.insert(i, lines[rng.randrange(len(lines))])
        elif op == 2:  # a token somewhere in the line
            j = rng.randrange(len(line) + 1)
            lines[i] = line[:j] + rng.choice(TOKENS) + line[j:]
        elif op == 3 and line:
            j = rng.randrange(len(line))
            lines[i] = line[:j] + line[j + rng.randint(1, 5) :]
        elif op == 4:
            lines[i] = " " * rng.choice([1, 2, 3, 4, 8]) + line
        elif op == 5:
            lines[i] = line.lstrip()
        elif op == 6:  # lines of another page
            other = rng.choice(pages)[1].split("\n")
            k = rng.randrange(len(other))
            lines[i:i] = other[k : k + rng.randint(1, 15)]
        elif op == 7:
            del lines[i:]
        elif op == 8:  # a token on a line of its own, indented like its neighbour
            indent = line[: len(line) - len(line.lstrip())]
            lines.insert(i, indent + rng.choice(TOKENS))
        elif op == 9 and line:  # one character becomes a long run
            j = rng.randrange(len(line))
            lines[i] = line[:j] + line[j] * rng.choice([50, 300, 1500, 3000]) + line[j:]
        elif op == 10 and i + 1 < len(lines):
            lines[i], lines[i + 1] = lines[i + 1], line
        elif op == 11 and i + 1 < len(lines):
            lines[i : i + 2] = [line + lines[i + 1]]
    return "\n".join(lines)


def run_input(kind: str, text: str, scratch: Path) -> None:
    """Everything sigdrift does with one page. Raises what sigdrift raises."""
    if kind == "po":
        try:
            messages = parse_po(text)
        except ValueError:  # reported as "PATH: expected a quoted string ...", exit status 2
            messages = []
        # The file reader also picks the charset the header names.
        scratch.write_bytes(text.encode("utf-8", errors="surrogatepass"))
        try:
            read_po(scratch)
        except TranslationError:  # an input error too
            pass
        for message in messages:
            for translation in message.msgstrs:
                emphasized(translation)
                kept(translation)
            list(check_message(message, NAMES))
        return
    for sig in parse_doc(Path(f"fuzz.{kind}"), text):
        if sig.params is not None:
            try:
                parse_params(sig.params)
            except ParseError:  # counted as "unparsable"
                pass
        # Which callable, and which options, depend only on the signature,
        # so that --replay does exactly what the run did.
        pick = zlib.crc32(f"{sig.qualname}({sig.params})".encode("utf-8", errors="surrogatepass"))
        module, qualname = CALLABLES[pick % len(CALLABLES)]
        check_signatures(
            [dataclasses.replace(sig, module=module, qualname=qualname)],
            select=ALL_CODES, include_brackets=bool(pick & 0x100), resolver=RESOLVER,
        )


def timed(kind: str, text: str, scratch: Path, hang: float) -> float:
    """Seconds one input takes; Hang if it runs past ``hang`` (where the
    platform has alarms: not on Windows)."""
    alarm = hasattr(signal, "setitimer")
    if alarm:
        signal.setitimer(signal.ITIMER_REAL, hang)
    start = time.perf_counter()
    try:
        run_input(kind, text, scratch)
    finally:
        if alarm:
            signal.setitimer(signal.ITIMER_REAL, 0)
    return time.perf_counter() - start


def judge(kind: str, text: str, scratch: Path, slow: float, hang: float) -> tuple[str, str] | None:
    """``(what failed, details)`` for a failing input, else None."""
    try:
        seconds = timed(kind, text, scratch, hang)
        # A busy machine is not a slow pattern: a time near the limit counts
        # only if two more runs are slow too. Ten times the limit is no blip.
        for _ in range(2):
            if not slow < seconds < 10 * slow:
                break
            seconds = min(seconds, timed(kind, text, scratch, hang))
    except Hang:
        return "hang", f"still running after {hang:g} seconds\n\n{traceback.format_exc()}"
    except Exception as exc:  # noqa: BLE001 - whatever sigdrift lets out is the finding
        return type(exc).__name__, traceback.format_exc()
    if seconds > slow:
        return "slow", f"took {seconds:.2f} seconds ({len(text)} characters; the limit is {slow:g})\n"
    return None


def where(details: str) -> str:
    """The line of sigdrift that failed, to tell one failure from another."""
    frames = [line.strip() for line in details.splitlines() if line.strip().startswith("File ")]
    ours = [f for f in frames if "sigdrift" in f and "tools" not in f]
    return (ours or frames or [""])[-1]


def fuzz(args: argparse.Namespace) -> int:
    rng = random.Random(args.seed)
    pages = seed_pages(rng, args.corpus)
    args.out.mkdir(parents=True, exist_ok=True)
    install_alarm()
    seen: set[tuple[str, str, str]] = set()
    count = 0
    deadline = time.monotonic() + args.seconds
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "fuzz.po"
        while time.monotonic() < deadline and len(seen) < args.max_failures:
            count += 1
            kind, text = rng.choice(pages)
            if rng.random() < 0.1:  # a page read as another kind of page
                kind = rng.choice(["rst", "md", "po"])
            data = mutate(rng, text, pages)
            failure = judge(kind, data, scratch, args.slow, args.hang)
            if failure is None:
                continue
            what, details = failure
            # One saved input per kind of failure: a slow or hanging input
            # has no traceback, so it is told apart by its page type only.
            identity = (kind, what, where(details) if what not in ("slow", "hang") else "")
            if identity in seen:
                continue
            seen.add(identity)
            digest = hashlib.sha1(data.encode("utf-8", errors="surrogatepass"), usedforsecurity=False).hexdigest()[:8]
            folder = args.out / f"{kind}-{what}-{digest}"
            folder.mkdir(exist_ok=True)
            (folder / f"input.{kind}").write_bytes(data.encode("utf-8", errors="surrogatepass"))
            (folder / "failure.txt").write_text(
                f"seed {args.seed}, input {count}\n{identity[2]}\n\n{details}", encoding="utf-8", errors="replace"
            )
            print(f"FAILED {what}: {folder / f'input.{kind}'}\n  {details.strip().splitlines()[-1][:200]}", flush=True)
    print(f"seed {args.seed}: {count} inputs in {args.seconds:g} seconds, {len(seen)} kind(s) of failure", flush=True)
    return 1 if seen else 0


def replay(path: Path, slow: float, hang: float) -> int:
    kind = path.suffix.lstrip(".")
    if kind not in ("rst", "md", "po"):
        sys.exit(f"{path}: expected an input.rst, input.md or input.po file")
    data = path.read_bytes().decode("utf-8", errors="surrogatepass")
    install_alarm()
    with tempfile.TemporaryDirectory() as tmp:
        failure = judge(kind, data, Path(tmp) / "fuzz.po", slow, hang)
    if failure is None:
        print(f"{path}: no failure")
        return 0
    print(f"{path}: {failure[0]}\n{failure[1]}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seconds", type=float, default=60, help="how long to run (default 60)")
    ap.add_argument("--jobs", type=int, default=1, help="processes to run, each with its own seed (default 1)")
    ap.add_argument("--seed", type=int, default=1, help="the first process's seed; the others count up from it")
    ap.add_argument("--out", type=Path, default=Path("fuzz-failures"), help="folder for failing inputs")
    ap.add_argument("--corpus", type=Path, action="append", default=[], metavar="DIR",
                    help="also start from the .rst, .md, .txt and .po files in DIR; repeatable")
    ap.add_argument("--slow", type=float, default=0.5, help="seconds after which an input is too slow (default 0.5)")
    ap.add_argument("--hang", type=float, default=20, help="seconds after which an input is stopped (default 20)")
    ap.add_argument("--max-failures", type=int, default=20, help="stop after this many kinds of failure (default 20)")
    ap.add_argument("--replay", type=Path, metavar="FILE", help="run one saved input again and stop")
    args = ap.parse_args()

    if args.replay:
        return replay(args.replay, args.slow, args.hang)
    if args.jobs <= 1:
        return fuzz(args)
    command = [
        sys.executable, __file__, "--seconds", str(args.seconds), "--out", str(args.out), "--slow", str(args.slow),
        "--hang", str(args.hang), "--max-failures", str(args.max_failures),
        *(part for folder in args.corpus for part in ("--corpus", str(folder))),
    ]
    workers = [subprocess.Popen([*command, "--seed", str(args.seed + i)]) for i in range(args.jobs)]
    return max(worker.wait() for worker in workers)


if __name__ == "__main__":
    sys.exit(main())
